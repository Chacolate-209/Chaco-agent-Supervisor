from __future__ import annotations

import time
from typing import Any, Dict, List

from .base import ConnectorResult, NewsConnector, topic_query
from ..models import TopicProfile


class SiteScopedSearchConnector(NewsConnector):
    connector_name = "site_scoped_search"

    def __init__(self, agent: Any | None = None) -> None:
        self.agent = agent

    def collect(
        self,
        profile: TopicProfile,
        *,
        window_start_at: str = "",
        window_end_at: str = "",
        limit: int | None = None,
        config: Dict[str, Any] | None = None,
    ) -> ConnectorResult:
        started = time.time()
        config = dict(config or {})
        agent = self.agent or _load_agent()
        if agent is None:
            return ConnectorResult(connector=self.connector_name, ok=False, warnings=["site scoped search unavailable"])

        default_limit = min(int(limit or profile.max_items or 20), int(config.get("max_results_cap") or 12))
        max_results = max(1, min(int(config.get("max_results") or default_limit), 50))
        task = str(config.get("query") or topic_query(profile)).strip()
        if not task:
            return ConnectorResult(connector=self.connector_name, ok=False, warnings=["empty query"])
        search_config = {
            "profile_id": profile.profile_id,
            "target_topics": profile.target_topics,
            "include_sites": profile.include_sources,
            "exclude_sites": profile.exclude_sources,
            "strict_sites": bool(profile.include_sources),
            "max_results": max_results,
            "language": (profile.languages[0] if profile.languages else "zh-CN"),
            "time_range": "day" if profile.freshness_hours <= 24 else "week",
            "window_start_at": window_start_at,
            "window_end_at": window_end_at,
            "strict_time_filter": False,
            "return_resource_urls": True,
        }
        search_config.update(config.get("search_config") or {})
        try:
            payload = agent.run(task=task, context={}, config=search_config)
            items = _parse_site_search_items(payload)
            return ConnectorResult(
                connector=self.connector_name,
                items=items[:max_results],
                ok=bool(payload.get("success")) if isinstance(payload, dict) else bool(items),
                warnings=[] if items else [str(payload.get("message") or "empty search result")],
                elapsed_ms=int((time.time() - started) * 1000),
            )
        except Exception as exc:
            return ConnectorResult(
                connector=self.connector_name,
                ok=False,
                warnings=[str(exc)],
                elapsed_ms=int((time.time() - started) * 1000),
            )


def _load_agent() -> Any | None:
    try:
        from server.app.extend_util.search.site_scoped_search_agent import site_scoped_search_agent

        return site_scoped_search_agent
    except Exception:
        return None


def _parse_site_search_items(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    result = payload.get("result") if isinstance(payload, dict) else {}
    raw_items = result.get("items") if isinstance(result, dict) else []
    if not isinstance(raw_items, list):
        return []
    out: List[Dict[str, Any]] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        out.append(
            {
                "title": str(item.get("title") or "").strip(),
                "url": str(item.get("url") or "").strip(),
                "source": str(item.get("site") or item.get("source") or "").strip(),
                "published_at": str(item.get("published_at") or item.get("date") or item.get("published") or "").strip(),
                "snippet": str(item.get("content") or item.get("snippet") or "").strip(),
                "raw_collector": "site_scoped_search",
            }
        )
    return [item for item in out if item.get("title") or item.get("url")]
