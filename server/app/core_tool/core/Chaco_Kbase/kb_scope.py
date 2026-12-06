from __future__ import annotations

import re
from typing import Any, Dict, Iterable, Mapping


KB_SCOPE_VERSION = "2026-06-02"

KB_DOMAIN_GENERAL = "general_kb"
KB_DOMAIN_TOPIC_NEWS = "topic_news"
KB_DOMAIN_FILE_SUMMARY = "file_summary"
KB_DOMAIN_ENTITY = "entity_names"
KB_DOMAIN_GRAPH = "graphbase"


def normalize_kb_token(value: Any, *, fallback: str = "default") -> str:
    text = str(value or "").strip().lower()
    text = re.sub(r"[^a-z0-9_\-]+", "-", text)
    text = re.sub(r"-{2,}", "-", text).strip("-_")
    return text or fallback


def build_collection_boundary(
    *,
    domain: str,
    owner_module: str,
    scope: str,
    content_type: str,
    isolation_key: str = "",
    query_hint: str = "",
    routing_tags: Iterable[str] | None = None,
    extra: Mapping[str, Any] | None = None,
) -> Dict[str, Any]:
    metadata: Dict[str, Any] = {
        "schema": "kb_collection_boundary",
        "version": KB_SCOPE_VERSION,
        "domain": str(domain or KB_DOMAIN_GENERAL),
        "owner_module": str(owner_module or "unknown"),
        "scope": str(scope or "general"),
        "content_type": str(content_type or "document_chunks"),
        "isolation_key": str(isolation_key or ""),
        "query_hint": str(query_hint or ""),
        "routing_tags": [str(item) for item in (routing_tags or []) if str(item).strip()],
    }
    if extra:
        metadata.update(dict(extra))
    return metadata


def topic_news_kb_id(profile_id: str) -> str:
    safe = normalize_kb_token(profile_id)
    return f"{KB_DOMAIN_TOPIC_NEWS}_{safe}"


def topic_news_collection_name(profile_id: str) -> str:
    safe = normalize_kb_token(profile_id).replace("-", "_")
    return f"kb_{KB_DOMAIN_TOPIC_NEWS}_{safe}"


def topic_news_boundary_metadata(
    *,
    profile_id: str,
    profile_name: str = "",
    topic_scope: str = "",
) -> Dict[str, Any]:
    safe = normalize_kb_token(profile_id)
    display_name = str(profile_name or profile_id or safe).strip()
    return build_collection_boundary(
        domain=KB_DOMAIN_TOPIC_NEWS,
        owner_module="topic-news-report",
        scope=f"topic_news:{safe}",
        content_type="daily_reports,event_clusters,entity_day_records,article_evidence",
        isolation_key=safe,
        query_hint=(
            f"Use this collection only for collected topic-news materials"
            f"{' about ' + display_name if display_name else ''}; query by profile, date, entity, or event cluster."
        ),
        routing_tags=["web_capability", "daily_report", "event_cluster", "entity_day"],
        extra={
            "profile_id": str(profile_id or ""),
            "profile_name": display_name,
            "topic_scope": topic_scope or display_name,
        },
    )


def default_boundary_metadata(kb_info: Mapping[str, Any] | None = None) -> Dict[str, Any]:
    info = dict(kb_info or {})
    category = str(info.get("category") or "").strip()
    kb_id = str(info.get("kb_id") or "").strip()
    kb_name = str(info.get("kb_name") or "").strip()
    collection_name = str(info.get("collection_name") or "").strip()

    if category == KB_DOMAIN_TOPIC_NEWS or kb_id.startswith(f"{KB_DOMAIN_TOPIC_NEWS}_"):
        profile_id = kb_id[len(f"{KB_DOMAIN_TOPIC_NEWS}_") :] if kb_id.startswith(f"{KB_DOMAIN_TOPIC_NEWS}_") else kb_name
        return topic_news_boundary_metadata(profile_id=profile_id or kb_name or collection_name)

    return build_collection_boundary(
        domain=KB_DOMAIN_GENERAL,
        owner_module="knowledge-base",
        scope=f"kb:{kb_id or normalize_kb_token(kb_name or collection_name)}",
        content_type="document_chunks",
        isolation_key=kb_id or normalize_kb_token(collection_name or kb_name),
        query_hint="General user knowledge base; use when the selected agent or user explicitly targets this KB.",
        routing_tags=["search_knowledge"],
    )


def merge_boundary_metadata(
    kb_info: Mapping[str, Any] | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> Dict[str, Any]:
    merged = default_boundary_metadata(kb_info)
    if isinstance(metadata, Mapping):
        merged.update({str(key): value for key, value in metadata.items()})
    return merged
