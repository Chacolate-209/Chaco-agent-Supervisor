from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

import requests

from .base import ConnectorResult, NewsConnector, topic_query
from .http_guard import bounded_get
from ..models import TopicProfile
from ..source_health import source_health_registry
from ..text_utils import isoformat_utc

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; ChacoTopicNews/1.0; +https://localhost)",
    "Accept": "application/json",
}


class GDELTDocConnector(NewsConnector):
    connector_name = "gdelt"
    endpoint = "https://api.gdeltproject.org/api/v2/doc/doc"

    def __init__(self, *, timeout_sec: int = 15, session: requests.Session | None = None) -> None:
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
        timeout_sec = max(1, min(int(config.get("timeout_sec") or self.timeout_sec), 60))
        max_records = int(limit or config.get("max_records") or min(profile.max_items, 75))
        query = str(config.get("query") or topic_query(profile)).strip()
        if not query:
            return ConnectorResult(connector=self.connector_name, ok=False, warnings=["empty query"])
        params = {
            "query": query,
            "mode": "ArtList",
            "format": "json",
            "maxrecords": max(1, min(max_records, 250)),
            "sort": config.get("sort") or "HybridRel",
        }
        resolved_start, resolved_end = _resolve_time_window(
            profile,
            window_start_at=window_start_at,
            window_end_at=window_end_at,
            config=config,
        )
        if resolved_start:
            params["startdatetime"] = _gdelt_datetime(resolved_start)
        if resolved_end:
            params["enddatetime"] = _gdelt_datetime(resolved_end)

        request_started = time.monotonic()
        try:
            skipped, reason = source_health_registry.should_skip(self.endpoint)
            if skipped:
                return ConnectorResult(connector=self.connector_name, ok=False, warnings=[reason])
            response = bounded_get(
                self.session,
                self.endpoint,
                params=params,
                headers=DEFAULT_HEADERS,
                timeout=timeout_sec,
                stream=True,
                total_timeout_sec=int(config.get("total_timeout_sec") or timeout_sec),
            )
            response.raise_for_status()
            payload = json.loads(_read_response_text(response, timeout_sec=timeout_sec))
            items = parse_gdelt_articles(payload)
            source_health_registry.record_success(
                self.endpoint, elapsed_ms=int((time.monotonic() - request_started) * 1000)
            )
            return ConnectorResult(
                connector=self.connector_name,
                items=items[:max_records],
                ok=True,
                elapsed_ms=int((time.time() - started) * 1000),
            )
        except Exception as exc:
            source_health_registry.record_failure(
                self.endpoint,
                elapsed_ms=int((time.monotonic() - request_started) * 1000),
                error=str(exc),
            )
            return ConnectorResult(
                connector=self.connector_name,
                ok=False,
                warnings=[str(exc)],
                elapsed_ms=int((time.time() - started) * 1000),
            )


def parse_gdelt_articles(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    articles = payload.get("articles") if isinstance(payload, dict) else []
    if not isinstance(articles, list):
        return []
    out: List[Dict[str, Any]] = []
    for item in articles:
        if not isinstance(item, dict):
            continue
        out.append(
            {
                "title": str(item.get("title") or "").strip(),
                "url": str(item.get("url") or "").strip(),
                "source": str(item.get("domain") or item.get("source") or "").strip(),
                "published_at": _gdelt_seen_date(str(item.get("seendate") or item.get("published_at") or "").strip()),
                "language": str(item.get("language") or "").strip(),
                "snippet": str(item.get("snippet") or "").strip(),
                "raw_collector": "gdelt",
            }
        )
    return [item for item in out if item.get("title") or item.get("url")]


def _read_response_text(response: requests.Response, *, timeout_sec: int) -> str:
    """Prevent a continuously streaming source from bypassing the request budget."""
    deadline = time.monotonic() + max(1, timeout_sec)
    chunks: List[bytes] = []
    try:
        for chunk in response.iter_content(chunk_size=64 * 1024):
            if time.monotonic() > deadline:
                raise requests.Timeout(f"response exceeded {timeout_sec}s total budget")
            if chunk:
                chunks.append(chunk)
        if time.monotonic() > deadline:
            raise requests.Timeout(f"response exceeded {timeout_sec}s total budget")
        return b"".join(chunks).decode(response.encoding or "utf-8", errors="replace")
    finally:
        response.close()
def _gdelt_datetime(value: str) -> str:
    import re

    digits = re.sub(r"\D", "", str(value or ""))
    if len(digits) >= 14:
        return digits[:14]
    if len(digits) >= 8:
        return digits[:8] + "000000"
    return ""


def _gdelt_seen_date(value: str) -> str:
    raw = str(value or "").strip()
    digits = _gdelt_datetime(raw)
    return digits or raw


def _resolve_time_window(
    profile: TopicProfile,
    *,
    window_start_at: str,
    window_end_at: str,
    config: Dict[str, Any],
) -> tuple[str, str]:
    if config.get("freshness") is False:
        return window_start_at, window_end_at
    if window_start_at or window_end_at:
        return window_start_at, window_end_at
    end = datetime.now(timezone.utc)
    start = end - timedelta(hours=max(1, int(profile.freshness_hours or 24)))
    return isoformat_utc(start), isoformat_utc(end)
