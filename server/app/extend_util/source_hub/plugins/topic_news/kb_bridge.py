from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

from server.app.core_tool.core.Chaco_Kbase.kb_scope import (
    KB_DOMAIN_TOPIC_NEWS,
    topic_news_boundary_metadata,
    topic_news_collection_name,
    topic_news_kb_id,
)

from .profile_store import normalize_profile_id
from .storage import TopicNewsStorage, write_json
from .text_utils import isoformat_utc, stable_id


NEWS_KB_CATEGORY = "topic_news"


@dataclass
class KBDocumentBuildResult:
    export_id: str
    profile_id: str
    date: str
    documents: List[Dict[str, Any]] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "export_id": self.export_id,
            "profile_id": self.profile_id,
            "date": self.date,
            "documents": list(self.documents),
            "warnings": list(self.warnings),
        }


@dataclass
class KBSyncResult:
    kb_id: str
    export_id: str
    status: str
    submitted_count: int = 0
    skipped_count: int = 0
    warnings: List[str] = field(default_factory=list)
    task_result: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "kb_id": self.kb_id,
            "export_id": self.export_id,
            "status": self.status,
            "submitted_count": self.submitted_count,
            "skipped_count": self.skipped_count,
            "warnings": list(self.warnings),
            "task_result": dict(self.task_result),
        }


@dataclass
class KBRebuildResult:
    status: str
    profile_ids: List[str] = field(default_factory=list)
    kb_ids: List[str] = field(default_factory=list)
    export_count: int = 0
    document_count: int = 0
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "profile_ids": list(self.profile_ids),
            "kb_ids": list(self.kb_ids),
            "export_count": self.export_count,
            "document_count": self.document_count,
            "warnings": list(self.warnings),
        }


class TopicNewsKBBridge:
    def __init__(self, storage: TopicNewsStorage | None = None, kb_store: Any | None = None) -> None:
        self.storage = storage or TopicNewsStorage()
        self.kb_store = kb_store

    def build_documents(self, export_path: str | Path) -> KBDocumentBuildResult:
        export_dir = Path(export_path)
        manifest = _read_json(export_dir / "manifest.json")
        export_id = str(manifest.get("export_id") or stable_id("topic-news-export", str(export_dir)))
        profile_id = str(manifest.get("profile_id") or export_dir.parent.name)
        report_date = str(manifest.get("date") or export_dir.name)
        files = manifest.get("files") if isinstance(manifest.get("files"), dict) else {}

        report_json = _read_json(export_dir / str(files.get("report_json") or "report.json"))
        report_md = _read_text(export_dir / str(files.get("report") or "report.md"))
        articles = _read_jsonl(export_dir / str(files.get("articles") or "articles.jsonl"))
        clusters = _read_json(export_dir / str(files.get("clusters") or "clusters.json"))
        entities = _read_jsonl(export_dir / str(files.get("entities") or "entities.jsonl"))
        if not isinstance(clusters, list):
            clusters = []

        article_map = {str(item.get("article_id") or ""): item for item in articles if isinstance(item, dict)}
        docs: List[Dict[str, Any]] = []
        warnings: List[str] = []
        if report_json or report_md:
            docs.append(
                self._make_doc(
                    profile_id=profile_id,
                    report_date=report_date,
                    doc_type="report_summary",
                    chunk_key="report",
                    text=_report_text(report_json, report_md),
                    tags={
                        "report_id": report_json.get("report_id") if isinstance(report_json, dict) else "",
                        "export_id": export_id,
                    },
                )
            )
        else:
            warnings.append("missing report document")

        for cluster in clusters:
            if not isinstance(cluster, dict):
                continue
            cluster_id = str(cluster.get("cluster_id") or stable_id("cluster", cluster.get("primary_title")))
            docs.append(
                self._make_doc(
                    profile_id=profile_id,
                    report_date=report_date,
                    doc_type="event_cluster",
                    chunk_key=f"cluster:{cluster_id}",
                    text=_cluster_text(cluster, article_map),
                    tags={
                        "cluster_id": cluster_id,
                        "article_ids": cluster.get("article_ids") or [],
                        "entities": _cluster_entities(cluster),
                        "source_urls": _source_urls(cluster, article_map),
                        "source_file_paths": _source_file_paths(cluster, article_map),
                        "source_markdown_paths": _source_markdown_paths(cluster, article_map),
                        "cluster_file_path": cluster.get("local_file_path") or "",
                        "cluster_markdown_path": cluster.get("local_markdown_path") or "",
                        "export_id": export_id,
                    },
                )
            )

        for article in articles:
            if not isinstance(article, dict):
                continue
            article_id = str(article.get("article_id") or stable_id("article", article.get("title")))
            docs.append(
                self._make_doc(
                    profile_id=profile_id,
                    report_date=report_date,
                    doc_type="article_evidence",
                    chunk_key=f"article:{article_id}",
                    text=_article_text(article),
                    tags={
                        "article_id": article_id,
                        "title": article.get("title") or "",
                        "url": article.get("url") or "",
                        "source_name": article.get("source") or "",
                        "published_at": article.get("published_at") or "",
                        "entities": _article_entities(article),
                        "source_urls": [article.get("url")] if article.get("url") else [],
                        "source_file_paths": [article.get("local_file_path")] if article.get("local_file_path") else [],
                        "source_markdown_paths": [article.get("local_markdown_path")] if article.get("local_markdown_path") else [],
                        "export_id": export_id,
                    },
                )
            )

        for entity in entities:
            if not isinstance(entity, dict):
                continue
            entity_name = str(entity.get("entity_name") or "").strip()
            day = str(entity.get("date") or report_date)
            if not entity_name:
                continue
            docs.append(
                self._make_doc(
                    profile_id=profile_id,
                    report_date=day,
                    doc_type="entity_day",
                    chunk_key=f"entity:{entity_name}:{day}",
                    text=_entity_text(entity, article_map),
                    tags={
                        "entity": entity_name,
                        "entity_type": entity.get("entity_type") or "",
                        "article_ids": entity.get("article_ids") or [],
                        "cluster_ids": entity.get("cluster_ids") or [],
                        "source_file_paths": _article_paths(entity.get("article_ids") or [], article_map, "local_file_path"),
                        "source_markdown_paths": _article_paths(
                            entity.get("article_ids") or [],
                            article_map,
                            "local_markdown_path",
                        ),
                        "export_id": export_id,
                    },
                )
            )

        return KBDocumentBuildResult(
            export_id=export_id,
            profile_id=profile_id,
            date=report_date,
            documents=docs,
            warnings=warnings,
        )

    def sync_export(
        self,
        export_path: str | Path,
        *,
        kb_id: str = "",
        ensure_kb: bool = True,
    ) -> KBSyncResult:
        build = self.build_documents(export_path)
        resolved_kb_id = kb_id or news_kb_id(build.profile_id)
        if not build.documents:
            result = KBSyncResult(
                kb_id=resolved_kb_id,
                export_id=build.export_id,
                status="skipped",
                submitted_count=0,
                skipped_count=0,
                warnings=build.warnings + ["empty export documents"],
            )
            self._write_export_sync(export_path, result)
            return result
        kb_store = self.kb_store or _load_kb_store()
        if kb_store is None:
            result = KBSyncResult(
                kb_id=resolved_kb_id,
                export_id=build.export_id,
                status="failed",
                warnings=build.warnings + ["knowledge_base_store unavailable"],
            )
            self._write_export_sync(export_path, result)
            return result

        if ensure_kb:
            ensured, ensure_warning = self._ensure_news_kb_status(kb_store, build.profile_id, resolved_kb_id)
            if not ensured:
                status = "disabled" if ensure_warning == "knowledge_base_disabled" else "failed"
                warning_text = _ensure_warning_text(ensure_warning)
                result = KBSyncResult(
                    kb_id=resolved_kb_id,
                    export_id=build.export_id,
                    status=status,
                    warnings=build.warnings + [warning_text],
                )
                self._write_export_sync(export_path, result)
                return result

        state = self._load_sync_state()
        pending_docs: List[Dict[str, Any]] = []
        skipped = 0
        for doc in build.documents:
            key = _sync_key(resolved_kb_id, doc["chunk_id"])
            row = state.get(key)
            if row and _sync_row_is_pending_or_done(kb_store, row):
                skipped += 1
                continue
            pending_docs.append(doc)

        if not pending_docs:
            result = KBSyncResult(
                kb_id=resolved_kb_id,
                export_id=build.export_id,
                status="skipped",
                submitted_count=0,
                skipped_count=skipped,
                warnings=build.warnings,
            )
            self._write_export_sync(export_path, result)
            return result

        try:
            task_result = kb_store.enqueue_documents(resolved_kb_id, pending_docs)
        except Exception as exc:
            task_result = {"accepted": False, "error": str(exc)}

        accepted = bool(task_result.get("accepted"))
        status = "accepted" if accepted else "failed"
        if accepted:
            synced_at = isoformat_utc(datetime.now(timezone.utc))
            for doc in pending_docs:
                state[_sync_key(resolved_kb_id, doc["chunk_id"])] = {
                    "kb_id": resolved_kb_id,
                    "chunk_id": doc["chunk_id"],
                    "export_id": build.export_id,
                    "status": str(task_result.get("status") or "queued"),
                    "task_id": str(task_result.get("task_id") or ""),
                    "synced_at": synced_at,
                }
            self._save_sync_state(state)

        result = KBSyncResult(
            kb_id=resolved_kb_id,
            export_id=build.export_id,
            status=status,
            submitted_count=len(pending_docs) if accepted else 0,
            skipped_count=skipped,
            warnings=build.warnings + ([] if accepted else [str(task_result.get("error") or task_result)]),
            task_result=task_result,
        )
        self._write_export_sync(export_path, result)
        return result

    @staticmethod
    def _make_doc(
        *,
        profile_id: str,
        report_date: str,
        doc_type: str,
        chunk_key: str,
        text: str,
        tags: Dict[str, Any],
    ) -> Dict[str, Any]:
        raw_chunk_id = f"topic-news:{profile_id}:{report_date}:{chunk_key}"
        chunk_id = raw_chunk_id if len(raw_chunk_id) <= 100 else stable_id("topic-news", raw_chunk_id, length=24)
        source = f"topic_news/{profile_id}/{report_date}/{chunk_key}"
        metadata = {
            "module": "topic-news-report",
            "owner_module": "topic-news-report",
            "kb_domain": KB_DOMAIN_TOPIC_NEWS,
            "kb_scope": f"topic_news:{profile_id}",
            "profile_id": profile_id,
            "date": report_date,
            "doc_type": doc_type,
        }
        metadata.update(tags)
        return {
            "source": source[:500],
            "chunk_id": chunk_id[:100],
            "text": str(text or "").strip()[:5000],
            "extra_tags": _metadata_json(metadata),
        }

    @staticmethod
    def _ensure_news_kb(kb_store: Any, profile_id: str, kb_id: str) -> bool:
        ok, _warning = TopicNewsKBBridge._ensure_news_kb_status(kb_store, profile_id, kb_id)
        return ok

    @staticmethod
    def _ensure_news_kb_status(kb_store: Any, profile_id: str, kb_id: str) -> Tuple[bool, str]:
        feature_state = _knowledge_feature_state(kb_store)
        if feature_state is False:
            return False, "knowledge_base_disabled"

        try:
            existing = kb_store.list_knowledge_bases()
            if any(str(item.get("kb_id") or "") == kb_id for item in existing or [] if isinstance(item, dict)):
                return True, ""
        except Exception as exc:
            return False, f"list_failed:{exc}"
        kb_name = normalize_profile_id(profile_id) or profile_id
        collection_name = topic_news_collection_name(profile_id)
        metadata = topic_news_boundary_metadata(profile_id=profile_id, profile_name=kb_name)
        try:
            created = bool(
                kb_store.create_knowledge_base(
                    kb_name,
                    "专题新闻独立知识库",
                    NEWS_KB_CATEGORY,
                    collection_name,
                    metadata=metadata,
                )
            )
            if created:
                return True, ""
            return False, "create_returned_false"
        except Exception as exc:
            return False, f"create_failed:{exc}"

    def _sync_state_path(self) -> Path:
        return self.storage.indexes_dir / "kb_sync_state.json"

    def _load_sync_state(self) -> Dict[str, Dict[str, Any]]:
        payload = _read_json(self._sync_state_path())
        rows = payload.get("synced") if isinstance(payload, dict) else {}
        return dict(rows or {})

    def _save_sync_state(self, state: Dict[str, Dict[str, Any]]) -> None:
        write_json(self._sync_state_path(), {"synced": state})

    @staticmethod
    def _write_export_sync(export_path: str | Path, result: KBSyncResult) -> None:
        write_json(Path(export_path) / "kb_sync.json", result.to_dict())

    def rebuild_exports(
        self,
        *,
        profile_id: str = "",
        ensure_kb: bool = True,
        clear_existing: bool = True,
    ) -> KBRebuildResult:
        kb_store = self.kb_store or _load_kb_store()
        if kb_store is None:
            return KBRebuildResult(status="failed", warnings=["knowledge_base_store unavailable"])

        grouped: Dict[str, List[Path]] = {}
        for export_dir in self._iter_export_dirs(profile_id=profile_id):
            manifest = _read_json(export_dir / "manifest.json")
            resolved_profile_id = str(manifest.get("profile_id") or export_dir.parent.name).strip()
            if not resolved_profile_id:
                continue
            grouped.setdefault(resolved_profile_id, []).append(export_dir)

        if not grouped:
            return KBRebuildResult(status="skipped", warnings=["no topic-news exports found"])

        warnings: List[str] = []
        profile_ids: List[str] = []
        kb_ids: List[str] = []
        export_count = 0
        document_count = 0
        for current_profile_id, export_dirs in sorted(grouped.items()):
            resolved_kb_id = news_kb_id(current_profile_id)
            if ensure_kb:
                ensured, ensure_warning = self._ensure_news_kb_status(kb_store, current_profile_id, resolved_kb_id)
                if not ensured:
                    warnings.append(f"{current_profile_id}:{_ensure_warning_text(ensure_warning)}")
                    continue

            if clear_existing:
                clearer = getattr(kb_store, "clear_knowledge_base_documents", None)
                if callable(clearer) and not clearer(resolved_kb_id):
                    warnings.append(f"{current_profile_id}:failed to clear existing KB documents")

            documents: List[Dict[str, Any]] = []
            for export_dir in sorted(export_dirs, key=lambda path: str(path)):
                build = self.build_documents(export_dir)
                export_count += 1
                documents.extend(build.documents)
                warnings.extend([f"{current_profile_id}:{item}" for item in build.warnings])

            if not documents:
                warnings.append(f"{current_profile_id}:empty export documents")
                continue
            try:
                added = bool(kb_store.add_documents(resolved_kb_id, documents))
            except Exception as exc:
                added = False
                warnings.append(f"{current_profile_id}:add_documents_failed:{exc}")
            if not added:
                warnings.append(f"{current_profile_id}:failed to add rebuilt documents")
                continue

            profile_ids.append(current_profile_id)
            kb_ids.append(resolved_kb_id)
            document_count += len(documents)

        status = "completed" if document_count and not warnings else "partial" if document_count else "failed"
        result = KBRebuildResult(
            status=status,
            profile_ids=profile_ids,
            kb_ids=kb_ids,
            export_count=export_count,
            document_count=document_count,
            warnings=warnings,
        )
        write_json(self.storage.indexes_dir / "kb_rebuild_state.json", result.to_dict())
        return result

    def _iter_export_dirs(self, *, profile_id: str = "") -> List[Path]:
        if hasattr(self.storage, "iter_export_dirs"):
            rows = self.storage.iter_export_dirs(profile_id=profile_id or "", report_date="")
            return [path for path in rows if (path / "manifest.json").exists()]
        root = self.storage.exports_dir
        if not root.exists():
            return []
        profile_dirs = [root / profile_id] if profile_id else [path for path in root.iterdir() if path.is_dir()]
        out: List[Path] = []
        for profile_dir in profile_dirs:
            if not profile_dir.exists() or not profile_dir.is_dir():
                continue
            out.extend([path for path in profile_dir.iterdir() if path.is_dir() and (path / "manifest.json").exists()])
        return sorted(out, key=lambda path: str(path), reverse=True)


def news_kb_id(profile_id: str) -> str:
    return topic_news_kb_id(profile_id)


def _load_kb_store() -> Any | None:
    try:
        from server.app.core_tool.core.main_manager.vector_store import knowledge_base_store

        return knowledge_base_store
    except Exception:
        return None


def _knowledge_feature_state(kb_store: Any) -> bool | None:
    feature_enabled = getattr(kb_store, "_feature_enabled", None)
    if callable(feature_enabled):
        try:
            return bool(feature_enabled())
        except Exception:
            return None
    return None


def _ensure_warning_text(reason: str) -> str:
    if reason == "knowledge_base_disabled":
        return "knowledge base feature disabled; set CHACO_ENABLE_KNOWLEDGE_BASE=1 to enable vector ingestion"
    if reason == "create_returned_false":
        return "failed to ensure news knowledge base: create_knowledge_base returned false"
    if reason.startswith("list_failed:"):
        return f"failed to list knowledge bases before sync: {reason.split(':', 1)[1]}"
    if reason.startswith("create_failed:"):
        return f"failed to create news knowledge base: {reason.split(':', 1)[1]}"
    return reason or "failed to ensure news knowledge base"


def _sync_row_is_pending_or_done(kb_store: Any, row: Dict[str, Any]) -> bool:
    status = str(row.get("status") or "").strip().lower()
    if status in {"accepted", "completed"}:
        return True
    if status not in {"queued", "running"}:
        return False
    task_id = str(row.get("task_id") or "").strip()
    if not task_id:
        return True
    task_status = _get_vector_task_status(kb_store, task_id)
    if not task_status:
        return True
    resolved_status = str(task_status.get("status") or "").strip().lower()
    return resolved_status in {"queued", "running", "completed"}


def _get_vector_task_status(kb_store: Any, task_id: str) -> Dict[str, Any]:
    getter = getattr(kb_store, "get_vector_task_status", None)
    if callable(getter):
        try:
            status = getter(task_id)
            return dict(status or {}) if isinstance(status, dict) else {}
        except Exception:
            return {}
    try:
        from server.app.core_tool.core.main_manager.vector_task_runner import vector_task_runner

        status = vector_task_runner.get_status(task_id)
        return dict(status or {}) if isinstance(status, dict) else {}
    except Exception:
        return {}


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _read_jsonl(path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            text = line.strip()
            if text:
                loaded = json.loads(text)
                if isinstance(loaded, dict):
                    rows.append(loaded)
    except Exception:
        return []
    return rows


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except Exception:
        return ""


def _report_text(report_json: Dict[str, Any], report_md: str) -> str:
    if isinstance(report_json, dict) and report_json:
        signals = report_json.get("key_signals") if isinstance(report_json.get("key_signals"), list) else []
        titles = [str(item.get("title") or "") for item in signals if isinstance(item, dict)]
        return "\n".join(
            [
                str(report_json.get("headline_summary") or ""),
                "关键信号：" + "；".join([title for title in titles if title]),
            ]
        ).strip()
    return report_md[:4500]


def _cluster_text(cluster: Dict[str, Any], article_map: Dict[str, Dict[str, Any]]) -> str:
    title = str(cluster.get("primary_title") or "").strip()
    summary = str(cluster.get("summary") or "").strip()
    entities = "、".join(_cluster_entities(cluster))
    sources = "、".join([str(item) for item in (cluster.get("sources") or []) if str(item).strip()])
    evidence_lines: List[str] = []
    for article_id in cluster.get("article_ids") or []:
        article = article_map.get(str(article_id))
        if not article:
            continue
        evidence_lines.append(
            f"- {article.get('title') or ''} | {article.get('source') or ''} | "
            f"{article.get('published_at') or ''} | {article.get('url') or ''}"
        )
        excerpt = str(article.get("full_text_excerpt") or article.get("content_excerpt") or article.get("snippet") or "").strip()
        if excerpt:
            evidence_lines.append(f"  excerpt: {excerpt[:700]}")
        local_path = str(article.get("local_markdown_path") or article.get("local_file_path") or "").strip()
        if local_path:
            evidence_lines.append(f"  local_file: {local_path}")
    return "\n".join(
        [
            f"事件：{title}",
            f"摘要：{summary}" if summary else "",
            f"实体：{entities}" if entities else "",
            f"来源：{sources}" if sources else "",
            "证据：",
            *evidence_lines,
        ]
    ).strip()


def _article_text(article: Dict[str, Any]) -> str:
    title = str(article.get("title") or "").strip()
    source = str(article.get("source") or "").strip()
    published_at = str(article.get("published_at") or "").strip()
    url = str(article.get("url") or "").strip()
    entities = "、".join(_article_entities(article))
    excerpt = str(
        article.get("full_text_excerpt")
        or article.get("content_excerpt")
        or article.get("snippet")
        or ""
    ).strip()
    return "\n".join(
        part
        for part in [
            f"标题：{title}" if title else "",
            f"来源：{source}" if source else "",
            f"时间：{published_at}" if published_at else "",
            f"实体：{entities}" if entities else "",
            f"摘要：{excerpt}" if excerpt else "",
            f"URL：{url}" if url else "",
        ]
        if part
    ).strip()


def _entity_text(entity: Dict[str, Any], article_map: Dict[str, Dict[str, Any]]) -> str:
    entity_name = str(entity.get("entity_name") or "").strip()
    day = str(entity.get("date") or "").strip()
    article_ids = [str(item) for item in (entity.get("article_ids") or [])]
    titles = []
    for article_id in article_ids:
        article = article_map.get(article_id)
        if article:
            titles.append(str(article.get("title") or "").strip())
    return (
        f"实体：{entity_name}\n"
        f"日期：{day}\n"
        f"文章数：{len(article_ids)}；事件数：{len(entity.get('cluster_ids') or [])}\n"
        f"相关文章：{'；'.join([title for title in titles if title])}"
    ).strip()


def _cluster_entities(cluster: Dict[str, Any]) -> List[str]:
    out: List[str] = []
    for item in cluster.get("entity_mentions") or []:
        if isinstance(item, dict):
            name = str(item.get("canonical_name") or item.get("entity_name") or "").strip()
            if name and name not in out:
                out.append(name)
    return out


def _article_entities(article: Dict[str, Any]) -> List[str]:
    out: List[str] = []
    for item in article.get("entity_mentions") or []:
        if isinstance(item, dict):
            name = str(item.get("canonical_name") or item.get("entity_name") or "").strip()
            if name and name not in out:
                out.append(name)
    return out


def _source_urls(cluster: Dict[str, Any], article_map: Dict[str, Dict[str, Any]]) -> List[str]:
    out: List[str] = []
    for article_id in cluster.get("article_ids") or []:
        article = article_map.get(str(article_id))
        url = str((article or {}).get("url") or "").strip()
        if url and url not in out:
            out.append(url)
    return out


def _source_file_paths(cluster: Dict[str, Any], article_map: Dict[str, Dict[str, Any]]) -> List[str]:
    paths = _article_paths(cluster.get("article_ids") or [], article_map, "local_file_path")
    cluster_path = str(cluster.get("local_file_path") or "").strip()
    return _dedupe([cluster_path] + paths if cluster_path else paths)


def _source_markdown_paths(cluster: Dict[str, Any], article_map: Dict[str, Dict[str, Any]]) -> List[str]:
    paths = _article_paths(cluster.get("article_ids") or [], article_map, "local_markdown_path")
    cluster_path = str(cluster.get("local_markdown_path") or "").strip()
    return _dedupe([cluster_path] + paths if cluster_path else paths)


def _article_paths(article_ids: List[Any], article_map: Dict[str, Dict[str, Any]], field: str) -> List[str]:
    out: List[str] = []
    for article_id in article_ids:
        article = article_map.get(str(article_id))
        path = str((article or {}).get(field) or "").strip()
        if path and path not in out:
            out.append(path)
    return out


def _metadata_json(metadata: Dict[str, Any]) -> str:
    text = json.dumps(metadata, ensure_ascii=False)
    if len(text) <= 1000:
        return text
    keep = [
        "module",
        "owner_module",
        "kb_domain",
        "kb_scope",
        "profile_id",
        "date",
        "doc_type",
        "report_id",
        "cluster_id",
        "entity",
        "entity_type",
        "article_ids",
        "cluster_ids",
        "entities",
        "source_urls",
        "source_file_paths",
        "source_markdown_paths",
        "cluster_file_path",
        "cluster_markdown_path",
        "export_id",
    ]
    compact = {key: _compact_value(metadata.get(key)) for key in keep if key in metadata}
    compact["metadata_truncated"] = True
    text = json.dumps(compact, ensure_ascii=False)
    if len(text) <= 1000:
        return text
    smaller = {key: _compact_value(metadata.get(key), list_limit=2, text_limit=120) for key in keep if key in metadata}
    smaller["metadata_truncated"] = True
    text = json.dumps(smaller, ensure_ascii=False)
    if len(text) <= 1000:
        return text
    minimal = {
        "module": metadata.get("module", ""),
        "owner_module": metadata.get("owner_module", ""),
        "kb_domain": metadata.get("kb_domain", ""),
        "kb_scope": metadata.get("kb_scope", ""),
        "profile_id": metadata.get("profile_id", ""),
        "date": metadata.get("date", ""),
        "doc_type": metadata.get("doc_type", ""),
        "cluster_id": metadata.get("cluster_id", ""),
        "entity": metadata.get("entity", ""),
        "metadata_truncated": True,
    }
    for key in ("source_file_paths", "source_markdown_paths", "cluster_file_path", "cluster_markdown_path", "source_urls"):
        if metadata.get(key):
            minimal[key] = _compact_value(metadata.get(key), list_limit=1, text_limit=260)
    text = json.dumps(minimal, ensure_ascii=False)
    if len(text) <= 1000:
        return text
    for key in ("source_markdown_paths", "source_file_paths", "source_urls"):
        minimal.pop(key, None)
        text = json.dumps(minimal, ensure_ascii=False)
        if len(text) <= 1000:
            return text
    return json.dumps(
        {
            "module": metadata.get("module", ""),
            "owner_module": metadata.get("owner_module", ""),
            "kb_domain": metadata.get("kb_domain", ""),
            "kb_scope": metadata.get("kb_scope", ""),
            "profile_id": metadata.get("profile_id", ""),
            "date": metadata.get("date", ""),
            "doc_type": metadata.get("doc_type", ""),
            "cluster_id": metadata.get("cluster_id", ""),
            "metadata_truncated": True,
        },
        ensure_ascii=False,
    )


def _compact_value(value: Any, *, list_limit: int = 5, text_limit: int = 180) -> Any:
    if isinstance(value, list):
        return [_compact_value(item, list_limit=list_limit, text_limit=text_limit) for item in value[:list_limit]]
    if isinstance(value, dict):
        return {str(key): _compact_value(val, list_limit=list_limit, text_limit=text_limit) for key, val in list(value.items())[:list_limit]}
    if isinstance(value, str):
        return value[:text_limit]
    return value


def _dedupe(values: List[str]) -> List[str]:
    out: List[str] = []
    seen: set[str] = set()
    for value in values:
        text = str(value or "").strip()
        if not text:
            continue
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(text)
    return out


def _sync_key(kb_id: str, chunk_id: str) -> str:
    return f"{kb_id}|{chunk_id}"
