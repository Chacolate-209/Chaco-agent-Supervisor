"""Embedded search indexes for entities, memory facts and file summaries.

Canonical records stay in TinyDB/files. This module maintains a disposable
SQLite FTS5 + sqlite-vec index, so local memory never requires Docker. The
sqlite-vec extension is optional: if it cannot be loaded, stored float vectors
are scanned locally and FTS5 remains available.
"""

from __future__ import annotations

from array import array
import hashlib
import json
import logging
import math
import re
import sqlite3
import threading
from functools import wraps
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple, TypeVar, cast

from server.app.core_tool.core.main_manager.resource_manager import resource_manager
from server.app.runtime import get_data_path

logger = logging.getLogger(__name__)
_T = TypeVar("_T")
_TOKEN_RE = re.compile(r"[a-z0-9_]+|[\u3400-\u9fff]+", re.IGNORECASE)


def _normalized_terms(text: str) -> List[str]:
    """Produce stable Latin tokens and Chinese bigrams for FTS5."""
    result: List[str] = []
    seen: set[str] = set()
    for token in _TOKEN_RE.findall(str(text or "").lower()):
        parts = [token]
        if any("\u3400" <= char <= "\u9fff" for char in token):
            parts = [token] if len(token) == 1 else [token[i : i + 2] for i in range(len(token) - 1)]
        for part in parts:
            if part and part not in seen:
                seen.add(part)
                result.append(part)
    return result


def _normalize_vector(values: List[float]) -> List[float]:
    vector = [float(value) for value in values]
    norm = math.sqrt(sum(value * value for value in vector))
    if norm <= 0:
        return vector
    return [value / norm for value in vector]


def _vector_blob(values: List[float]) -> bytes:
    return array("f", values).tobytes()


def _blob_vector(value: bytes) -> array:
    result = array("f")
    result.frombytes(value)
    return result


def _index_operation(method):
    """Keep each operation on the shared connection inside one critical section."""
    @wraps(method)
    def locked(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return locked


class LocalSearchIndex:
    """Thread-safe embedded derived index shared by all active namespaces."""

    def __init__(self, dim: Optional[int] = None, db_path: Optional[Path] = None):
        self.dim = int(dim if dim is not None else resource_manager.EMBEDDING_DIM)
        self.db_path = db_path or (get_data_path() / "search" / "chaco_search.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._connection: Optional[sqlite3.Connection] = None
        self._vec_enabled = False

    def _connect(self) -> sqlite3.Connection:
        with self._lock:
            if self._connection is not None:
                return self._connection
            connection = sqlite3.connect(str(self.db_path), check_same_thread=False, timeout=20)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("PRAGMA synchronous=NORMAL")
            connection.execute("PRAGMA foreign_keys=ON")
            self._load_vec(connection)
            self._create_schema(connection)
            self._connection = connection
            return connection

    def _load_vec(self, connection: sqlite3.Connection) -> None:
        try:
            import sqlite_vec

            connection.enable_load_extension(True)
            sqlite_vec.load(connection)
            connection.enable_load_extension(False)
            self._vec_enabled = True
        except Exception as exc:
            self._vec_enabled = False
            logger.info("sqlite-vec unavailable; using local exact vector scan: %s", exc)

    def _create_schema(self, connection: sqlite3.Connection) -> None:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS search_metadata (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS search_documents (
                rowid INTEGER PRIMARY KEY AUTOINCREMENT,
                namespace TEXT NOT NULL,
                source_id TEXT NOT NULL,
                text TEXT NOT NULL,
                normalized_text TEXT NOT NULL,
                metadata_json TEXT NOT NULL DEFAULT '{}',
                content_hash TEXT NOT NULL,
                embedding BLOB,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(namespace, source_id)
            );
            CREATE INDEX IF NOT EXISTS idx_search_documents_namespace
                ON search_documents(namespace);
            CREATE VIRTUAL TABLE IF NOT EXISTS search_documents_fts USING fts5(
                text,
                normalized_text,
                namespace UNINDEXED,
                source_id UNINDEXED
            );
            """
        )
        self._migrate_embedding_profile(connection)
        if self._vec_enabled:
            try:
                connection.execute(
                    f"CREATE VIRTUAL TABLE IF NOT EXISTS search_vectors USING vec0(embedding float[{self.dim}])"
                )
            except Exception as exc:
                self._vec_enabled = False
                logger.warning("sqlite-vec table initialization failed; using exact scan: %s", exc)
        connection.commit()

    def _stored_vector_dimension(self, connection: sqlite3.Connection) -> Optional[int]:
        """Return the dimension of an existing vec0 table, or None/unknown."""
        row = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='search_vectors'"
        ).fetchone()
        if not row or not row["sql"]:
            return None
        match = re.search(r"float\s*\[\s*(\d+)\s*\]", str(row["sql"]))
        return int(match.group(1)) if match else -1

    def _migrate_embedding_profile(self, connection: sqlite3.Connection) -> None:
        """Discard only derived search data when the embedding space changes.

        Stored vectors from a different model cannot be compared safely.  The
        source records live in TinyDB and are rebuilt by the normal warm-up
        jobs, so this SQLite index is intentionally disposable.
        """
        profile = str(resource_manager.EMBEDDING_PROFILE)
        row = connection.execute(
            "SELECT value FROM search_metadata WHERE key='embedding_profile'"
        ).fetchone()
        previous = str(row["value"]) if row else ""
        has_documents = bool(
            connection.execute("SELECT 1 FROM search_documents LIMIT 1").fetchone()
        )
        stored_dim = self._stored_vector_dimension(connection) if self._vec_enabled else None
        dimension_mismatch = stored_dim is not None and stored_dim != self.dim
        profile_changed = previous != profile and (previous or has_documents)
        if profile_changed or dimension_mismatch:
            if dimension_mismatch:
                logger.warning(
                    "Local search vector dimension mismatch: db=%s expected=%s; rebuilding derived index",
                    stored_dim if stored_dim not in {None, -1} else "unknown",
                    self.dim,
                )
            if profile_changed:
                logger.info(
                    "Embedding profile changed from %s to %s; rebuilding local search index",
                    previous or "legacy-unknown",
                    profile,
                )
            if self._vec_enabled:
                connection.execute("DROP TABLE IF EXISTS search_vectors")
            connection.execute("DELETE FROM search_documents_fts")
            connection.execute("DELETE FROM search_documents")
        connection.execute(
            "INSERT INTO search_metadata(key,value) VALUES('embedding_profile',?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (profile,),
        )

    @property
    def vector_backend(self) -> str:
        self._connect()
        return "sqlite-vec" if self._vec_enabled else "sqlite-exact"

    @_index_operation
    def has_vector(self, rowid: int) -> bool:
        connection = self._connect()
        if self._vec_enabled:
            return bool(connection.execute("SELECT 1 FROM search_vectors WHERE rowid=?", (rowid,)).fetchone())
        return bool(connection.execute("SELECT 1 FROM search_documents WHERE rowid=? AND embedding IS NOT NULL", (rowid,)).fetchone())

    @_index_operation
    def upsert(self, namespace: str, source_id: str, text: str, metadata: Dict[str, Any], embedding: Optional[List[float]]) -> None:
        normalized = " ".join(_normalized_terms(text))
        payload = json.dumps(metadata or {}, ensure_ascii=False, separators=(",", ":"), default=str)
        content_hash = hashlib.sha256(f"{text}\0{payload}".encode("utf-8")).hexdigest()
        vector = _normalize_vector(embedding) if embedding else None
        blob = _vector_blob(vector) if vector else None
        connection = self._connect()
        with connection:
            old = connection.execute(
                "SELECT rowid,content_hash FROM search_documents WHERE namespace=? AND source_id=?",
                (namespace, source_id),
            ).fetchone()
            if old and old["content_hash"] == content_hash and (blob is None or self.has_vector(int(old["rowid"]))):
                return
            if old:
                rowid = int(old["rowid"])
                connection.execute("DELETE FROM search_documents_fts WHERE rowid=?", (rowid,))
                if self._vec_enabled:
                    connection.execute("DELETE FROM search_vectors WHERE rowid=?", (rowid,))
                connection.execute(
                    """UPDATE search_documents SET text=?,normalized_text=?,metadata_json=?,content_hash=?,
                       embedding=?,updated_at=CURRENT_TIMESTAMP WHERE rowid=?""",
                    (text, normalized, payload, content_hash, blob, rowid),
                )
            else:
                cursor = connection.execute(
                    """INSERT INTO search_documents
                       (namespace,source_id,text,normalized_text,metadata_json,content_hash,embedding)
                       VALUES (?,?,?,?,?,?,?)""",
                    (namespace, source_id, text, normalized, payload, content_hash, blob),
                )
                rowid = int(cursor.lastrowid)
            connection.execute(
                "INSERT INTO search_documents_fts(rowid,text,normalized_text,namespace,source_id) VALUES (?,?,?,?,?)",
                (rowid, text, normalized, namespace, source_id),
            )
            if self._vec_enabled and blob is not None:
                connection.execute("INSERT INTO search_vectors(rowid,embedding) VALUES (?,?)", (rowid, blob))

    @_index_operation
    def delete(self, namespace: str, source_ids: List[str]) -> int:
        ids = [str(value).strip() for value in source_ids if str(value).strip()]
        if not ids:
            return 0
        connection = self._connect()
        deleted = 0
        with connection:
            for source_id in ids:
                row = connection.execute(
                    "SELECT rowid FROM search_documents WHERE namespace=? AND source_id=?", (namespace, source_id)
                ).fetchone()
                if not row:
                    continue
                rowid = int(row["rowid"])
                connection.execute("DELETE FROM search_documents_fts WHERE rowid=?", (rowid,))
                if self._vec_enabled:
                    connection.execute("DELETE FROM search_vectors WHERE rowid=?", (rowid,))
                connection.execute("DELETE FROM search_documents WHERE rowid=?", (rowid,))
                deleted += 1
        return deleted

    @_index_operation
    def clear(self, namespace: str) -> None:
        connection = self._connect()
        rows = connection.execute("SELECT source_id FROM search_documents WHERE namespace=?", (namespace,)).fetchall()
        self.delete(namespace, [str(row["source_id"]) for row in rows])

    @_index_operation
    def ids(self, namespace: str, limit: int = 100000) -> List[str]:
        connection = self._connect()
        rows = connection.execute(
            "SELECT source_id FROM search_documents WHERE namespace=? ORDER BY rowid LIMIT ?",
            (namespace, max(1, int(limit))),
        ).fetchall()
        return [str(row["source_id"]) for row in rows]

    @_index_operation
    def exists(self, namespace: str, source_id: str) -> bool:
        connection = self._connect()
        return bool(connection.execute(
            "SELECT 1 FROM search_documents WHERE namespace=? AND source_id=? LIMIT 1", (namespace, source_id)
        ).fetchone())

    def _lexical_hits(self, namespace: str, query: str, limit: int) -> Dict[int, float]:
        terms = _normalized_terms(query)
        if not terms:
            return {}
        match = " OR ".join(f'"{term.replace(chr(34), chr(34) * 2)}"' for term in terms[:24])
        try:
            rows = self._connect().execute(
                """SELECT rowid,normalized_text FROM search_documents_fts
                   WHERE search_documents_fts MATCH ? AND namespace=? ORDER BY rank LIMIT ?""",
                (match, namespace, max(1, int(limit))),
            ).fetchall()
        except sqlite3.OperationalError:
            return {}
        query_terms = set(terms)
        scores: Dict[int, float] = {}
        for row in rows:
            document_terms = set(str(row["normalized_text"] or "").split())
            coverage = len(query_terms & document_terms) / max(1, len(query_terms))
            scores[int(row["rowid"])] = min(0.96, 0.55 + 0.41 * coverage)
        return scores

    def _vector_hits(self, namespace: str, query_vector: List[float], limit: int) -> Dict[int, float]:
        vector = _normalize_vector(query_vector)
        blob = _vector_blob(vector)
        connection = self._connect()
        scores: Dict[int, float] = {}
        if self._vec_enabled:
            try:
                rows = connection.execute(
                    """SELECT rowid,distance FROM search_vectors
                       WHERE embedding MATCH ? AND k=?
                         AND rowid IN (SELECT rowid FROM search_documents WHERE namespace=?)""",
                    (blob, max(8, int(limit)), namespace),
                ).fetchall()
                for row in rows:
                    rowid = int(row["rowid"])
                    distance = float(row["distance"])
                    scores[rowid] = max(0.0, 1.0 - (distance * distance) / 2.0)
                    if len(scores) >= limit:
                        break
                return scores
            except Exception as exc:
                logger.warning("sqlite-vec query failed; falling back to exact scan: %s", exc)
        rows = connection.execute(
            "SELECT rowid,embedding FROM search_documents WHERE namespace=? AND embedding IS NOT NULL", (namespace,)
        ).fetchall()
        for row in rows:
            candidate = _blob_vector(row["embedding"])
            if len(candidate) == len(vector):
                similarity = sum(float(a) * float(b) for a, b in zip(candidate, vector))
                scores[int(row["rowid"])] = max(0.0, min(1.0, similarity))
        return dict(sorted(scores.items(), key=lambda item: item[1], reverse=True)[:limit])

    @_index_operation
    def search(self, namespace: str, query: str, query_vector: Optional[List[float]], limit: int) -> List[Dict[str, Any]]:
        candidate_limit = max(8, int(limit) * 4)
        lexical = self._lexical_hits(namespace, query, candidate_limit)
        semantic = self._vector_hits(namespace, query_vector, candidate_limit) if query_vector else {}
        rowids = set(lexical) | set(semantic)
        if not rowids:
            return []
        placeholders = ",".join("?" for _ in rowids)
        rows = self._connect().execute(
            f"SELECT rowid,source_id,text,metadata_json FROM search_documents WHERE rowid IN ({placeholders})",
            tuple(rowids),
        ).fetchall()
        results: List[Dict[str, Any]] = []
        for row in rows:
            rowid = int(row["rowid"])
            score = max(lexical.get(rowid, 0.0), semantic.get(rowid, 0.0))
            if rowid in lexical and rowid in semantic:
                score = min(1.0, score + 0.03)
            try:
                metadata = json.loads(row["metadata_json"] or "{}")
            except Exception:
                metadata = {}
            results.append({"id": str(row["source_id"]), "text": str(row["text"]), "metadata": metadata, "confidence": round(score, 6)})
        results.sort(key=lambda item: float(item["confidence"]), reverse=True)
        return results[: max(1, int(limit))]

    def close(self) -> None:
        with self._lock:
            if self._connection is not None:
                self._connection.close()
                self._connection = None


local_search_index = LocalSearchIndex(dim=resource_manager.EMBEDDING_DIM)


class BaseVectorStore:
    """Compatibility surface for existing callers, backed by local SQLite."""

    def __init__(self, namespace: str, dim: Optional[int] = None):
        self.collection_name = namespace
        self.namespace = namespace
        self.dim = int(dim or resource_manager.EMBEDDING_DIM)
        self.encoder = None

    def _get_collection(self, force: bool = False):
        local_search_index._connect()
        return self

    def _get_encoder(self):
        if self.encoder is None:
            self.encoder = resource_manager.get_encoder()
        return self.encoder

    def embedding_available(self) -> bool:
        try:
            return self._get_encoder() is not None
        except Exception:
            return False

    def _encode_text(self, text: str) -> List[float]:
        values = self._get_encoder().encode(text).tolist()
        if len(values) != self.dim:
            raise ValueError(f"Embedding dim mismatch: expected {self.dim}, got {len(values)}")
        return [float(value) for value in values]

    def _encode_texts(self, texts: List[str]) -> List[List[float]]:
        if not texts:
            return []
        result = [[float(item) for item in vector] for vector in self._get_encoder().encode(texts).tolist()]
        if any(len(vector) != self.dim for vector in result):
            raise ValueError(f"Embedding dim mismatch: expected {self.dim}")
        return result

    def create_index(self) -> bool:
        local_search_index._connect()
        return True

    def warmup(self) -> bool:
        try:
            local_search_index._connect()
            self._encode_text("本地记忆索引预热")
            return True
        except Exception as exc:
            logger.warning("Local search warmup failed for %s: %s", self.namespace, exc)
            return False

    def recreate_collection(self) -> bool:
        local_search_index.clear(self.namespace)
        return True


class EntityVectorStore(BaseVectorStore):
    def __init__(self, collection_name: str = "entity_names"):
        super().__init__(collection_name)

    @staticmethod
    def _content(name: str, attributes: Optional[Dict[str, Any]]) -> str:
        parts = [str(name or "").strip()]
        parts.extend(f"{key}:{value}" for key, value in (attributes or {}).items() if value)
        return " ".join(part for part in parts if part)

    def get_all_entity_ids(self, *, limit: int = 100000) -> List[str]:
        return local_search_index.ids(self.namespace, limit)

    def has_entity_id(self, entity_id: str) -> bool:
        return local_search_index.exists(self.namespace, str(entity_id or "").strip())

    def add_entities(self, entities: List[Tuple[str, str, Dict[str, Any]]]) -> None:
        prepared = []
        for item in entities or []:
            entity_id, name = item[0], item[1]
            attributes = item[2] if len(item) > 2 else {}
            content = self._content(name, attributes)
            if entity_id and content:
                prepared.append((str(entity_id), str(name), attributes or {}, content))
        embeddings = self._encode_texts([item[3] for item in prepared]) if prepared else []
        for item, embedding in zip(prepared, embeddings):
            entity_id, name, attributes, content = item
            local_search_index.upsert(self.namespace, entity_id, content, {"entity_name": name, "attributes": attributes}, embedding)

    def update_entity_embedding(self, entity_id: str, entity_name: str, attributes: Dict[str, Any]) -> None:
        self.add_entities([(entity_id, entity_name, attributes)])

    def delete_entity(self, entity_id: str) -> None:
        local_search_index.delete(self.namespace, [entity_id])

    def search_similar_entities(self, text: str, top_k: int = 10, confidence_threshold: float = 0.7) -> List[Tuple[str, str, float]]:
        vector = self._encode_text(text) if self.embedding_available() else None
        rows = local_search_index.search(self.namespace, text, vector, top_k * 2)
        return [(row["id"], str(row["metadata"].get("entity_name") or row["text"]), row["confidence"])
                for row in rows if row["confidence"] >= confidence_threshold][:top_k]


class MemoryFactVectorStore(BaseVectorStore):
    def __init__(self, collection_name: str = "memory_facts"):
        super().__init__(collection_name)

    @staticmethod
    def _refs(value: Any) -> str:
        if isinstance(value, (list, tuple, set)):
            return " ".join(str(item).strip() for item in value if str(item).strip())
        return str(value or "").strip()

    def _content(self, fact: Dict[str, Any]) -> str:
        fields = ("text", "fact_text", "subject", "predicate", "value", "memory_role", "role", "fact_type")
        parts = [str(fact.get(key) or "").strip() for key in fields]
        parts.append(self._refs(fact.get("entity_refs")))
        return " ".join(part for part in parts if part)[:4000]

    def upsert_facts(self, facts: List[Dict[str, Any]]) -> None:
        prepared = []
        for fact in facts or []:
            fact_id = str(fact.get("id") or fact.get("doc_id") or "").strip()
            content = self._content(fact)
            if fact_id and content:
                prepared.append((fact_id, fact, content))
        embeddings = self._encode_texts([item[2] for item in prepared]) if prepared else []
        for item, embedding in zip(prepared, embeddings):
            fact_id, fact, content = item
            metadata = {
                "text": str(fact.get("text") or fact.get("fact_text") or "")[:2000],
                "subject": str(fact.get("subject") or "")[:200],
                "predicate": str(fact.get("predicate") or "")[:200],
                "value": str(fact.get("value") or "")[:1000],
                "memory_role": str(fact.get("memory_role") or fact.get("role") or "")[:100],
                "status": str(fact.get("status") or fact.get("state") or "")[:100],
                "entity_refs": self._refs(fact.get("entity_refs"))[:1000],
            }
            local_search_index.upsert(self.namespace, fact_id, content, metadata, embedding)

    def delete_fact(self, fact_id: str) -> None:
        self.delete_facts([fact_id])

    def delete_facts(self, fact_ids: List[str]) -> None:
        local_search_index.delete(self.namespace, fact_ids)

    def search_similar_facts(self, query: str, top_k: int = 10, confidence_threshold: float = 0.35) -> List[Dict[str, Any]]:
        vector = self._encode_text(query) if self.embedding_available() else None
        rows = local_search_index.search(self.namespace, query, vector, top_k * 2)
        result = []
        for row in rows:
            if row["confidence"] < confidence_threshold:
                continue
            metadata = row["metadata"]
            result.append({
                "id": row["id"], "text": metadata.get("text"), "subject": metadata.get("subject"),
                "predicate": metadata.get("predicate"), "value": metadata.get("value"),
                "memory_role": metadata.get("memory_role"), "status": metadata.get("status"),
                "entity_refs": metadata.get("entity_refs"), "full_content": row["text"],
                "confidence": row["confidence"],
            })
        return result[:top_k]


class FileVectorStore(BaseVectorStore):
    def __init__(self, collection_name: str = "file_summaries"):
        super().__init__(collection_name)

    def add_file_summary(self, file_path: str, file_name: str, file_type: str, summary: str) -> None:
        source_id = hashlib.md5(file_path.encode("utf-8")).hexdigest()
        content = f"{file_name} {file_type} {summary}".strip()
        embedding = self._encode_text(content) if self.embedding_available() else None
        local_search_index.upsert(self.namespace, source_id, content, {
            "file_path": file_path, "file_name": file_name, "file_type": file_type, "summary": summary,
        }, embedding)

    def delete_file_summary(self, file_path: str) -> bool:
        local_search_index.delete(self.namespace, [hashlib.md5(file_path.encode("utf-8")).hexdigest()])
        return True

    def search_similar_files(self, query: str, file_types: Optional[List[str]] = None, top_k: int = 5, confidence_threshold: float = 0.6) -> List[Dict[str, Any]]:
        vector = self._encode_text(query) if self.embedding_available() else None
        rows = local_search_index.search(self.namespace, query, vector, top_k * 4)
        allowed = {str(value).lower() for value in (file_types or []) if str(value).strip()}
        result = []
        for row in rows:
            metadata = row["metadata"]
            if allowed and str(metadata.get("file_type") or "").lower() not in allowed:
                continue
            if row["confidence"] >= confidence_threshold:
                result.append({**metadata, "confidence": row["confidence"]})
        return result[:top_k]


class DisabledKnowledgeBaseStore:
    """Compatibility boundary for the retired generic knowledge-base API."""

    def warmup(self) -> bool: return False
    def list_categories(self) -> List[str]: return []
    def list_knowledge_bases(self) -> List[Dict[str, Any]]: return []
    def get_enabled_knowledge_bases(self) -> List[str]: return []
    def get_vector_task_status(self, task_id: str): return None
    def create_knowledge_base(self, *args, **kwargs) -> bool: return False
    def delete_knowledge_base(self, *args, **kwargs) -> bool: return False
    def update_knowledge_base_weight(self, *args, **kwargs) -> bool: return False
    def update_knowledge_base(self, *args, **kwargs) -> bool: return False
    def add_documents(self, *args, **kwargs) -> bool: return False
    def clear_knowledge_base_documents(self, *args, **kwargs) -> bool: return False
    def set_enabled_knowledge_bases(self, *args, **kwargs) -> bool: return False
    def add_category(self, *args, **kwargs) -> bool: return False
    def delete_category(self, *args, **kwargs) -> bool: return False
    def search_in_enabled_kbs(self, *args, **kwargs) -> List[Dict[str, Any]]: return []
    def search_similar_documents(self, *args, **kwargs) -> List[Dict[str, Any]]: return []
    def search_across_knowledge_bases(self, *args, **kwargs) -> List[Dict[str, Any]]: return []
    def search_agent_knowledge_bases(self, *args, **kwargs) -> List[Dict[str, Any]]: return []
    def enqueue_documents(self, *args, **kwargs) -> Dict[str, Any]:
        return {"accepted": False, "status": "disabled", "error": "legacy_knowledge_base_retired"}


class LazyStoreProxy:
    def __init__(self, name: str, factory: Callable[[], _T]):
        self._name = name
        self._factory = factory
        self._instance: Optional[_T] = None
        self._lock = threading.RLock()

    def _get_instance(self) -> _T:
        with self._lock:
            if self._instance is None:
                self._instance = self._factory()
        return cast(_T, self._instance)

    def warmup(self) -> bool:
        try:
            method = getattr(self._get_instance(), "warmup", None)
            return bool(method()) if callable(method) else True
        except Exception as exc:
            logger.warning("Warmup failed for %s: %s", self._name, exc)
            return False

    def is_initialized(self) -> bool:
        return self._instance is not None

    def __getattr__(self, item: str):
        return getattr(self._get_instance(), item)


def warmup_vector_services() -> Dict[str, bool]:
    return {
        "entity": vector_store.warmup(),
        "fact": memory_fact_vector_store.warmup(),
        "file": file_vector_store.warmup(),
        "knowledge": False,
    }


vector_store = LazyStoreProxy("entity_search_store", EntityVectorStore)
memory_fact_vector_store = LazyStoreProxy("memory_fact_search_store", MemoryFactVectorStore)
file_vector_store = LazyStoreProxy("file_search_store", FileVectorStore)
knowledge_base_store = LazyStoreProxy("retired_knowledge_base_store", DisabledKnowledgeBaseStore)
