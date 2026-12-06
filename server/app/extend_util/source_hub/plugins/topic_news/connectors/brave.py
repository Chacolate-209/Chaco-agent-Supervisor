from __future__ import annotations

import os
import time
from typing import Any, Dict, List

import requests

from .base import ConnectorResult, NewsConnector, topic_query
from ..models import TopicProfile


class BraveNewsConnector(NewsConnector):
    connector_name = "brave"
    endpoint = "https://api.search.brave.com/res/v1/news/search"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        timeout_sec: int = 15,
        session: requests.Session | None = None,
    ) -> None:
        self.api_key = api_key or os.getenv("BRAVE_SEARCH_API_KEY") or os.getenv("BRAVE_API_KEY") or ""
        self.timeout_sec = timeout_sec
        self.session = session or requests.Session()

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
        api_key = str(config.get("api_key") or self.api_key or "").strip()
        if not api_key:
            return ConnectorResult(connector=self.connector_name, ok=False, warnings=["missing Brave Search API key"])
        count = max(1, min(int(limit or profile.max_items or 20), 50))
        headers = {"Accept": "application/json", "X-Subscription-Token": api_key}
        params = {
            "q": str(config.get("query") or topic_query(profile)),
            "count": count,
            "freshness": config.get("freshness") or "pd",
        }
        if profile.languages:
            params["search_lang"] = _brave_language(profile.languages[0])
        try:
            response = self.session.get(self.endpoint, headers=headers, params=params, timeout=self.timeout_sec)
            response.raise_for_status()
            items = parse_brave_news_results(response.json())
            return ConnectorResult(
                connector=self.connector_name,
                items=items[:count],
                ok=True,
                elapsed_ms=int((time.time() - started) * 1000),
            )
        except Exception as exc:
            return ConnectorResult(
                connector=self.connector_name,
                ok=False,
                warnings=[str(exc)],
                elapsed_ms=int((time.time() - started) * 1000),
            )


def parse_brave_news_results(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    results = payload.get("results") if isinstance(payload, dict) else []
    if not isinstance(results, list):
        return []
    out: List[Dict[str, Any]] = []
    for item in results:
        if not isinstance(item, dict):
            continue
        meta_url = item.get("meta_url") if isinstance(item.get("meta_url"), dict) else {}
        out.append(
            {
                "title": str(item.get("title") or "").strip(),
                "url": str(item.get("url") or "").strip(),
                "source": str(meta_url.get("hostname") or item.get("source") or "").strip(),
                "published_at": str(item.get("age") or item.get("page_age") or "").strip(),
                "snippet": str(item.get("description") or "").strip(),
                "raw_collector": "brave",
            }
        )
    return [item for item in out if item.get("title") or item.get("url")]


def _brave_language(value: str) -> str:
    lang = str(value or "").strip().lower()
    if lang.startswith("zh"):
        return "zh-hans"
    if lang.startswith("en"):
        return "en"
    return lang
