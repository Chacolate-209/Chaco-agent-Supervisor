from __future__ import annotations

"""Manually enrolled, incremental knowledge base for warehouse files.

This store is deliberately separate from the warehouse file index.  A file is
searchable here only after the user explicitly enrolls it from the warehouse
UI.  Stored chunks contain extracted source text, never an LLM summary.
"""

import hashlib
import json
import math
import re
import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List

from server.app.core_tool.core.chat_llm import Chat_llm_json
from server.app.core_tool.file.chaco_file_manager import chaco_manager
from server.app.core_tool.file.file_agent.tools.file_text_reader import read_file_text


_ALLOWED_ROOTS = {"library", "notes", "source_hub", "weekly_reports"}
_WORD_RE = re.compile(r"[a-zA-Z0-9_\-.]{2,}|[\u3400-\u9fff]")
_VECTOR_NAMESPACE = "manual_knowledge_chunks"
_EMBEDDING_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="manual-kb-embedding")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _atomic_write(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _chunk_text(text: str, *, size: int = 1400, overlap: int = 180) -> List[str]:
    clean = str(text or "").replace("\r\n", "\n").strip()
    if not clean:
        return []
    paragraphs = [part.strip() for part in re.split(r"\n{2,}", clean) if part.strip()]
    chunks: List[str] = []
    current = ""
    for paragraph in paragraphs:
        pieces = [paragraph]
        if len(paragraph) > size:
            step = max(1, size - overlap)
            pieces = [paragraph[index:index + size] for index in range(0, len(paragraph), step)]
        for piece in pieces:
            candidate = f"{current}\n\n{piece}".strip() if current else piece
            if current and len(candidate) > size:
                chunks.append(current)
                prefix = current[-overlap:] if overlap else ""
                current = f"{prefix}\n{piece}".strip()
            else:
                current = candidate
    if current:
        chunks.append(current)
    return [item for item in chunks if item.strip()]


def _tokens(value: str) -> set[str]:
    raw = str(value or "").lower()
    tokens = {match.group(0) for match in _WORD_RE.finditer(raw)}
    chinese = "".join(char for char in raw if "\u3400" <= char <= "\u9fff")
    tokens.update(chinese[index:index + 2] for index in range(max(0, len(chinese) - 1)))
    return {item for item in tokens if item}


def _normalize_query_plan(raw: Any, fallback: str) -> Dict[str, Any]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            raw = {}
    payload = raw if isinstance(raw, dict) else {}
    question = str(payload.get("question") or fallback).strip()
    queries = payload.get("queries") if isinstance(payload.get("queries"), list) else []
    keywords = payload.get("keywords") if isinstance(payload.get("keywords"), list) else []
    normalized_queries = [str(item).strip() for item in queries if str(item).strip()][:4]
    normalized_keywords = [str(item).strip() for item in keywords if str(item).strip()][:12]
    if question and question not in normalized_queries:
        normalized_queries.insert(0, question)
    return {
        "question": question or str(fallback or "").strip(),
        "queries": normalized_queries or [str(fallback or "").strip()],
        "keywords": normalized_keywords,
    }


class ManualKnowledgeBase:
    def __init__(self) -> None:
        root = Path(chaco_manager.chaco_folder).resolve() / "_internal" / "manual_knowledge"
        self._registry_path = root / "registry.json"
        self._index_path = root / "chunks.json"
        self._lock = threading.RLock()
        self._enrolled_cache: set[str] = set()
        self._registry_mtime_ns = -1
        self._embedding_jobs_lock = threading.Lock()
        self._embedding_jobs: set[tuple[str, str]] = set()
        self._query_vectors: OrderedDict[str, List[float]] = OrderedDict()

    @staticmethod
    def _vector_id(rel_path: str, chunk_id: str) -> str:
        return f"{rel_path}::{chunk_id}"

    @staticmethod
    def _normalize_query_cache_key(query: str) -> str:
        return " ".join(str(query or "").lower().split())[:1000]

    def _queue_query_embedding(self, query: str) -> None:
        key = self._normalize_query_cache_key(query)
        if not key:
            return
        with self._embedding_jobs_lock:
            if key in self._query_vectors or ("query", key) in self._embedding_jobs:
                return
            self._embedding_jobs.add(("query", key))

        def build() -> None:
            try:
                from server.app.core_tool.core.main_manager.resource_manager import resource_manager

                vector = resource_manager.get_encoder().encode(str(query)).tolist()
                with self._embedding_jobs_lock:
                    self._query_vectors[key] = [float(value) for value in vector]
                    self._query_vectors.move_to_end(key)
                    while len(self._query_vectors) > 256:
                        self._query_vectors.popitem(last=False)
            except Exception:
                # Lexical retrieval remains available when the optional local
                # embedding model is missing or cannot be loaded.
                return
            finally:
                with self._embedding_jobs_lock:
                    self._embedding_jobs.discard(("query", key))

        _EMBEDDING_EXECUTOR.submit(build)

    def _cached_query_vector(self, query: str) -> List[float] | None:
        key = self._normalize_query_cache_key(query)
        with self._embedding_jobs_lock:
            vector = self._query_vectors.get(key)
            if vector is not None:
                self._query_vectors.move_to_end(key)
                return list(vector)
        self._queue_query_embedding(query)
        return None

    def _queue_file_embedding(self, rel_path: str) -> None:
        key = ("file", rel_path)
        with self._embedding_jobs_lock:
            if key in self._embedding_jobs:
                return
            self._embedding_jobs.add(key)

        def build() -> None:
            try:
                with self._lock:
                    registry = self._load_registry().get("files") or {}
                    registered = registry.get(rel_path)
                    doc = (self._load_index().get("documents") or {}).get(rel_path)
                    if not isinstance(registered, dict) or registered.get("enabled") is not True or not isinstance(doc, dict):
                        return
                    digest = str(doc.get("sha256") or "")
                    chunks = [dict(chunk) for chunk in doc.get("chunks") or [] if isinstance(chunk, dict)]

                from server.app.core_tool.core.main_manager.resource_manager import resource_manager
                from server.app.core_tool.core.main_manager.vector_store import local_search_index

                encoder = resource_manager.get_encoder()
                desired_ids = {self._vector_id(rel_path, str(chunk.get("chunk_id") or "")) for chunk in chunks}
                existing_ids = [
                    item for item in local_search_index.ids(_VECTOR_NAMESPACE)
                    if item.startswith(f"{rel_path}::")
                ]
                stale_ids = [item for item in existing_ids if item not in desired_ids]
                if stale_ids:
                    local_search_index.delete(_VECTOR_NAMESPACE, stale_ids)
                indexed_ids = set(existing_ids) - set(stale_ids)
                missing_chunks = [
                    chunk for chunk in chunks
                    if self._vector_id(rel_path, str(chunk.get("chunk_id") or "")) not in indexed_ids
                ]

                for offset in range(0, len(missing_chunks), 32):
                    batch = missing_chunks[offset:offset + 32]
                    texts = [str(chunk.get("text") or "") for chunk in batch]
                    vectors = encoder.encode(texts).tolist()
                    with self._lock:
                        latest_registry = self._load_registry().get("files") or {}
                        latest_doc = (self._load_index().get("documents") or {}).get(rel_path)
                        if (
                            not isinstance(latest_registry.get(rel_path), dict)
                            or latest_registry[rel_path].get("enabled") is not True
                            or not isinstance(latest_doc, dict)
                            or str(latest_doc.get("sha256") or "") != digest
                        ):
                            return
                    for chunk, text, vector in zip(batch, texts, vectors):
                        chunk_id = str(chunk.get("chunk_id") or "")
                        if not text.strip() or not chunk_id:
                            continue
                        local_search_index.upsert(
                            _VECTOR_NAMESPACE,
                            self._vector_id(rel_path, chunk_id),
                            text,
                            {"path": rel_path, "chunk_id": chunk_id},
                            [float(value) for value in vector],
                        )
            except Exception:
                # Vector indexing is best-effort; the persisted text chunks
                # remain searchable through lexical retrieval.
                return
            finally:
                with self._embedding_jobs_lock:
                    self._embedding_jobs.discard(key)

        _EMBEDDING_EXECUTOR.submit(build)

    @staticmethod
    def _resolve_file(path_text: str, *, must_exist: bool = True) -> tuple[Path, str]:
        abs_path, rel_path = chaco_manager.normalize_path(str(path_text or "").strip())
        abs_path = abs_path.resolve()
        rel_path = str(rel_path or "").replace("\\", "/").strip("/")
        first = rel_path.split("/", 1)[0].lower() if rel_path else ""
        if first not in _ALLOWED_ROOTS:
            raise ValueError("only archived warehouse files can join the knowledge base")
        if must_exist and not abs_path.is_file():
            raise ValueError("file not found")
        return abs_path, rel_path

    @staticmethod
    def _load(path: Path, default: Dict[str, Any]) -> Dict[str, Any]:
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            return value if isinstance(value, dict) else dict(default)
        except Exception:
            return dict(default)

    def _load_registry(self) -> Dict[str, Any]:
        payload = self._load(self._registry_path, {"schema_version": 1, "files": {}})
        if not isinstance(payload.get("files"), dict):
            payload["files"] = {}
        return payload

    def _load_index(self) -> Dict[str, Any]:
        payload = self._load(self._index_path, {"schema_version": 1, "documents": {}})
        if not isinstance(payload.get("documents"), dict):
            payload["documents"] = {}
        return payload

    def status(self, path_text: str) -> Dict[str, Any]:
        _, rel_path = self._resolve_file(path_text, must_exist=False)
        with self._lock:
            item = self._load_registry()["files"].get(rel_path)
        return dict(item) if isinstance(item, dict) else {"path": rel_path, "enabled": False}

    def enrolled_paths(self) -> set[str]:
        with self._lock:
            try:
                mtime_ns = self._registry_path.stat().st_mtime_ns
            except OSError:
                mtime_ns = 0
            if mtime_ns != self._registry_mtime_ns:
                files = self._load_registry().get("files") or {}
                self._enrolled_cache = {
                    str(path)
                    for path, item in files.items()
                    if isinstance(item, dict) and item.get("enabled") is True
                }
                self._registry_mtime_ns = mtime_ns
            return set(self._enrolled_cache)

    def enroll(self, path_text: str) -> Dict[str, Any]:
        abs_path, rel_path = self._resolve_file(path_text)
        digest = _sha256(abs_path)
        with self._lock:
            registry = self._load_registry()
            index = self._load_index()
            existing = index["documents"].get(rel_path)
            changed_existing = isinstance(existing, dict) and existing.get("sha256") != digest
            if isinstance(existing, dict) and existing.get("sha256") == digest:
                chunks = list(existing.get("chunks") or [])
                source = str(existing.get("extraction_source") or "cached")
            else:
                text, source = read_file_text(abs_path, max_chars=2_000_000, max_bytes=50_000_000)
                if not str(text or "").strip():
                    raise ValueError(f"file has no extractable text ({source})")
                chunks = [
                    {"chunk_id": f"{rel_path}#{index}", "text": chunk}
                    for index, chunk in enumerate(_chunk_text(text))
                ]
                index["documents"][rel_path] = {
                    "path": rel_path,
                    "name": abs_path.name,
                    "sha256": digest,
                    "extraction_source": source,
                    "indexed_at": _now(),
                    "chunks": chunks,
                }
                _atomic_write(self._index_path, index)
            item = {
                "path": rel_path,
                "name": abs_path.name,
                "enabled": True,
                "sha256": digest,
                "file_size": int(abs_path.stat().st_size),
                "mtime_ns": int(abs_path.stat().st_mtime_ns),
                "chunk_count": len(chunks),
                "extraction_source": source,
                "enrolled_at": str((registry["files"].get(rel_path) or {}).get("enrolled_at") or _now()),
                "updated_at": _now(),
            }
            registry["files"][rel_path] = item
            _atomic_write(self._registry_path, registry)
            self._registry_mtime_ns = -1
        if changed_existing:
            try:
                from server.app.core_tool.core.main_manager.vector_store import local_search_index

                local_search_index.delete(
                    _VECTOR_NAMESPACE,
                    [item for item in local_search_index.ids(_VECTOR_NAMESPACE) if item.startswith(f"{rel_path}::")],
                )
            except Exception:
                pass
        self._queue_file_embedding(rel_path)
        return dict(item)

    def remove(self, path_text: str) -> Dict[str, Any]:
        _, rel_path = self._resolve_file(path_text, must_exist=False)
        with self._lock:
            registry = self._load_registry()
            index = self._load_index()
            registry["files"].pop(rel_path, None)
            index["documents"].pop(rel_path, None)
            _atomic_write(self._registry_path, registry)
            _atomic_write(self._index_path, index)
            self._registry_mtime_ns = -1
        try:
            from server.app.core_tool.core.main_manager.vector_store import local_search_index

            local_search_index.delete(
                _VECTOR_NAMESPACE,
                [item for item in local_search_index.ids(_VECTOR_NAMESPACE) if item.startswith(f"{rel_path}::")],
            )
        except Exception:
            pass
        return {"path": rel_path, "enabled": False}

    def refresh_enrolled_files(self) -> Dict[str, Any]:
        """Refresh changed enrolled files and remove entries whose source disappeared.

        The registry keeps a cheap stat signature so normal retrieval does not
        re-hash every selected document.  A changed file is re-enrolled, which
        performs the SHA-256 comparison before rebuilding its chunks.
        """
        with self._lock:
            registry = self._load_registry().get("files") or {}
            enabled_items = [
                (str(path), dict(item))
                for path, item in registry.items()
                if isinstance(item, dict) and item.get("enabled") is True
            ]

        refreshed: List[str] = []
        removed: List[str] = []
        failed: List[Dict[str, str]] = []
        for rel_path, item in enabled_items:
            try:
                abs_path, _ = self._resolve_file(rel_path, must_exist=False)
                if not abs_path.is_file():
                    self.remove(rel_path)
                    removed.append(rel_path)
                    continue
                stat = abs_path.stat()
                if (
                    int(item.get("file_size") or -1) == int(stat.st_size)
                    and int(item.get("mtime_ns") or -1) == int(stat.st_mtime_ns)
                ):
                    continue
                self.enroll(rel_path)
                refreshed.append(rel_path)
            except Exception as exc:
                failed.append({"path": rel_path, "error": str(exc)[:300]})
        return {
            "refreshed": refreshed,
            "removed": removed,
            "failed": failed,
        }

    def relocate(self, old_path: str, new_path: str) -> Dict[str, Any]:
        """Keep explicit enrollment coherent when a warehouse file is moved."""
        try:
            _, old_rel = chaco_manager.normalize_path(str(old_path or "").strip())
            old_rel = str(old_rel or "").replace("\\", "/").strip("/")
        except Exception:
            return {"enabled": False}
        if old_rel not in self.enrolled_paths():
            return {"path": str(new_path or ""), "enabled": False}
        self.remove(old_rel)
        try:
            return self.enroll(new_path)
        except ValueError:
            return {"path": str(new_path or ""), "enabled": False}

    @staticmethod
    def build_query_plan(query: str) -> Dict[str, Any]:
        prompt = """你负责把知识库问题拆成检索计划。只返回 JSON：
{"question":"保留完整问题","queries":["最多4个语义查询"],"keywords":["最多12个关键术语"]}
不要回答问题，不要推测文件名，不要输出 JSON 之外的文本。"""
        try:
            raw = Chat_llm_json(message=str(query or ""), prompt=prompt, flag=0)
        except Exception:
            raw = {}
        return _normalize_query_plan(raw, str(query or ""))

    def search(self, query: str, *, limit: int = 8, use_query_model: bool = True) -> Dict[str, Any]:
        refresh = self.refresh_enrolled_files()
        with self._lock:
            registry = self._load_registry().get("files") or {}
            documents = self._load_index().get("documents") or {}
        enrolled_count = sum(
            1 for item in registry.values() if isinstance(item, dict) and item.get("enabled") is True
        )
        if not enrolled_count:
            return {
                "query": str(query or "").strip(),
                "query_plan": _normalize_query_plan({}, str(query or "")),
                "hits": [],
                "enrolled_file_count": 0,
                "refresh": refresh,
            }
        plan = (
            self.build_query_plan(query)
            if use_query_model
            else _normalize_query_plan({}, str(query or ""))
        )
        query_parts = list(plan.get("queries") or []) + list(plan.get("keywords") or [])
        query_tokens = _tokens(" ".join(str(item) for item in query_parts))
        phrase_parts = [str(item).lower() for item in query_parts if len(str(item).strip()) >= 2]
        ranked: List[Dict[str, Any]] = []
        for rel_path, doc in documents.items():
            registered = registry.get(rel_path) if isinstance(registry, dict) else None
            if not isinstance(registered, dict) or registered.get("enabled") is not True:
                continue
            for chunk in list((doc or {}).get("chunks") or []):
                if not isinstance(chunk, dict):
                    continue
                text = str(chunk.get("text") or "").strip()
                if not text:
                    continue
                haystack = text.lower()
                chunk_tokens = _tokens(haystack)
                overlap = query_tokens.intersection(chunk_tokens)
                phrase_hits = sum(1 for phrase in phrase_parts if phrase in haystack)
                if not overlap and not phrase_hits:
                    continue
                score = len(overlap) / math.sqrt(max(1, len(chunk_tokens))) + phrase_hits * 1.5
                ranked.append(
                    {
                        "path": rel_path,
                        "name": str((doc or {}).get("name") or Path(rel_path).name),
                        "chunk_id": str(chunk.get("chunk_id") or ""),
                        "text": text,
                        "score": round(score, 6),
                        "matched_terms": sorted(overlap)[:16],
                    }
                )
        query_vector = self._cached_query_vector(str(query or ""))
        if query_vector is not None:
            try:
                from server.app.core_tool.core.main_manager.vector_store import local_search_index

                vector_hits = local_search_index.search(
                    _VECTOR_NAMESPACE,
                    str(query or ""),
                    query_vector,
                    max(24, min(int(limit or 8) * 4, 80)),
                )
                by_chunk = {(item["path"], item["chunk_id"]): item for item in ranked}
                for item in vector_hits:
                    metadata = item.get("metadata") or {}
                    rel_path = str(metadata.get("path") or "")
                    chunk_id = str(metadata.get("chunk_id") or "")
                    registered = registry.get(rel_path) if isinstance(registry, dict) else None
                    if not isinstance(registered, dict) or registered.get("enabled") is not True:
                        continue
                    key = (rel_path, chunk_id)
                    vector_score = float(item.get("confidence") or 0.0)
                    existing = by_chunk.get(key)
                    if existing is None:
                        doc = documents.get(rel_path) or {}
                        chunk = next(
                            (row for row in doc.get("chunks") or [] if isinstance(row, dict) and str(row.get("chunk_id") or "") == chunk_id),
                            None,
                        )
                        if not isinstance(chunk, dict):
                            continue
                        existing = {
                            "path": rel_path,
                            "name": str(doc.get("name") or Path(rel_path).name),
                            "chunk_id": chunk_id,
                            "text": str(chunk.get("text") or ""),
                            "score": 0.0,
                            "matched_terms": [],
                        }
                        ranked.append(existing)
                        by_chunk[key] = existing
                    lexical_score = 1.0 - math.exp(-float(existing.get("score") or 0.0))
                    existing["score"] = round(0.55 * lexical_score + 0.45 * vector_score, 6)
                    existing["vector_score"] = round(vector_score, 6)
            except Exception:
                pass
        else:
            # Warm the query vector in the background; this request still
            # returns the lexical result without waiting for model startup.
            self._queue_query_embedding(str(query or ""))

        for rel_path in registry:
            registered = registry.get(rel_path)
            if isinstance(registered, dict) and registered.get("enabled") is True:
                self._queue_file_embedding(str(rel_path))
        ranked.sort(key=lambda item: (-float(item["score"]), item["path"], item["chunk_id"]))
        hits = ranked[: max(1, min(int(limit or 8), 20))]
        return {
            "query": str(query or "").strip(),
            "query_plan": plan,
            "hits": hits,
            "enrolled_file_count": enrolled_count,
            "refresh": refresh,
        }


manual_knowledge_base = ManualKnowledgeBase()


__all__ = ["ManualKnowledgeBase", "manual_knowledge_base"]
