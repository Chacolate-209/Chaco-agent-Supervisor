from __future__ import annotations

import os
import time
from typing import Any, Dict, List

import requests

from .base import ConnectorResult, NewsConnector, topic_query
from ..models import TopicProfile

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; ChacoTopicNews/1.0; +https://localhost)",
    "Accept": "application/json",
}


class NewsAPIConnector(NewsConnector):
    connector_name = "newsapi"
    endpoint = "https://newsapi.org/v2/everything"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        timeout_sec: int = 15,
        session: requests.Session | None = None,
    ) -> None:
        self.api_key = api_key or os.getenv("NEWSAPI_KEY") or os.getenv("NEWS_API_KEY") or ""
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
            return ConnectorResult(connector=self.connector_name, ok=False, warnings=["missing NewsAPI key"])
        page_size = max(1, min(int(limit or profile.max_items or 50), 100))
        params = {
            "apiKey": api_key,
            "q": str(config.get("query") or topic_query(profile)),
            "sortBy": "publishedAt",
            "pageSize": page_size,
        }
        if profile.languages:
            lang = _newsapi_language(profile.languages[0])
            if lang:
                params["language"] = lang
        if window_start_at:
            params["from"] = window_start_at
        if window_end_at:
            params["to"] = window_end_at
        if profile.include_sources:
            params["domains"] = ",".join(profile.include_sources[:20])
        try:
            response = self.session.get(self.endpoint, params=params, headers=DEFAULT_HEADERS, timeout=self.timeout_sec)
            response.raise_for_status()
            items = parse_newsapi_articles(response.json())
            return ConnectorResult(
                connector=self.connector_name,
                items=items[:page_size],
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


def parse_newsapi_articles(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    articles = payload.get("articles") if isinstance(payload, dict) else []
    if not isinstance(articles, list):
        return []
    out: List[Dict[str, Any]] = []
    for item in articles:
        if not isinstance(item, dict):
            continue
        source = item.get("source") if isinstance(item.get("source"), dict) else {}
        out.append(
            {
                "title": str(item.get("title") or "").strip(),
                "url": str(item.get("url") or "").strip(),
                "source": str(source.get("name") or "").strip(),
                "published_at": str(item.get("publishedAt") or "").strip(),
                "snippet": str(item.get("description") or "").strip(),
                "content_excerpt": str(item.get("content") or "").strip(),
                "raw_collector": "newsapi",
            }
        )
    return [item for item in out if item.get("title") or item.get("url")]


def _newsapi_language(value: str) -> str:
    lang = str(value or "").strip().lower()
    if lang.startswith("zh"):
        return "zh"
    if lang.startswith("en"):
        return "en"
    return lang[:2] if len(lang) >= 2 else ""
