from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from math import ceil
from typing import Any, Dict, List

import requests

from .base import ConnectorResult, NewsConnector
from .http_guard import bounded_get
from ..models import TopicProfile
from ..source_health import source_health_registry
from ..source_packs import resolve_source_policy
from ..text_utils import isoformat_utc, normalize_space, parse_datetime_to_utc

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; ChacoTopicNews/1.0; +https://localhost)",
    "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
}


class RSSConnector(NewsConnector):
    connector_name = "rss"

    def __init__(self, *, timeout_sec: int = 8, session: requests.Session | None = None) -> None:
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
        source_policy = resolve_source_policy(profile.source_policy)
        feed_urls = list(config.get("feed_urls") or source_policy.get("feed_urls") or [])
        max_records = max(0, int(limit or profile.max_items or 50))
        per_feed_limit = int(config.get("per_feed_limit") or 0)
        if not per_feed_limit and feed_urls and max_records:
            per_feed_limit = max(3, min(max_records, ceil(max_records / max(1, len(feed_urls))) + 3))
        warnings: List[str] = []
        items: List[Dict[str, Any]] = []
        retries = config["retries"] if "retries" in config else 1
        attempts = max(1, min(int(retries), 4))
        max_workers = max(1, min(int(config.get("max_workers") or 4), len(feed_urls) or 1, 8))

        def fetch_one(feed_url: str) -> tuple[str, List[Dict[str, Any]], List[str]]:
            skipped, reason = source_health_registry.should_skip(feed_url)
            if skipped:
                return feed_url, [], [f"{feed_url}: {reason}"]
            last_error = ""
            for attempt in range(attempts):
                request_started = time.monotonic()
                try:
                    response = bounded_get(
                        self.session,
                        str(feed_url),
                        headers=DEFAULT_HEADERS,
                        timeout=timeout_sec,
                        stream=True,
                        total_timeout_sec=int(config.get("total_timeout_sec") or timeout_sec),
                    )
                    response.raise_for_status()
                    feed_text = _read_response_text(response, timeout_sec=timeout_sec)
                    if not looks_like_rss_xml(feed_text):
                        return feed_url, [], [f"{feed_url}: non-rss response body"]
                    parsed = parse_feed_items(feed_text, source_url=str(feed_url), limit=per_feed_limit or None)
                    feed_warnings: List[str] = []
                    if not parsed:
                        feed_warnings.append(f"{feed_url}: empty feed result")
                    source_health_registry.record_success(
                        feed_url, elapsed_ms=int((time.monotonic() - request_started) * 1000)
                    )
                    return feed_url, parsed, feed_warnings
                except Exception as exc:
                    last_error = str(exc)
                    source_health_registry.record_failure(
                        feed_url,
                        elapsed_ms=int((time.monotonic() - request_started) * 1000),
                        error=last_error,
                    )
                    if attempt + 1 < attempts:
                        time.sleep(min(2.0, 0.4 * (attempt + 1)))
            if last_error:
                return feed_url, [], [f"{feed_url}: {last_error}"]
            return feed_url, [], []

        # Direct feeds are independent.  Bounded parallelism changes refresh
        # time from the sum of slow feeds to roughly the slowest feed, while
        # result insertion below keeps the configured source order stable.
        fetched: Dict[str, tuple[List[Dict[str, Any]], List[str]]] = {}
        with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="topic-rss") as executor:
            futures = {executor.submit(fetch_one, str(feed_url)): str(feed_url) for feed_url in feed_urls}
            for future in as_completed(futures):
                feed_url = futures[future]
                try:
                    _, feed_items, feed_warnings = future.result()
                except Exception as exc:
                    feed_items, feed_warnings = [], [f"{feed_url}: {exc}"]
                fetched[feed_url] = (feed_items, feed_warnings)
        for feed_url in feed_urls:
            feed_items, feed_warnings = fetched.get(str(feed_url), ([], []))
            items.extend(feed_items)
            warnings.extend(feed_warnings)
        items = _sort_by_published_desc(items)
        if max_records:
            items = items[:max_records]
        return ConnectorResult(
            connector=self.connector_name,
            items=items,
            ok=bool(items) or not warnings,
            warnings=warnings,
            elapsed_ms=int((time.time() - started) * 1000),
        )


def _read_response_text(response: requests.Response, *, timeout_sec: int) -> str:
    """Keep one slow feed from holding up an entire topic refresh."""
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


def looks_like_rss_xml(text: str) -> bool:
    head = str(text or "").lstrip()[:2048].lower()
    if not head:
        return False
    if "<!doctype html" in head or "<html" in head:
        return False
    return "<rss" in head or "<feed" in head or "<rdf:rdf" in head


def parse_feed_items(xml_text: str, *, source_url: str = "", limit: int | None = None) -> List[Dict[str, Any]]:
    raw = str(xml_text or "").strip()
    if not raw:
        return []
    if not looks_like_rss_xml(raw):
        return []
    root = ET.fromstring(raw)
    items = _parse_atom(root, source_url=source_url)
    if not items:
        items = _parse_rss(root, source_url=source_url)
    if limit:
        return items[: max(0, int(limit))]
    return items


def _parse_rss(root: ET.Element, *, source_url: str) -> List[Dict[str, Any]]:
    channel = root.find("channel")
    if channel is None:
        return _parse_rdf(root, source_url=source_url)
    source_title = _text(channel, "title")
    out: List[Dict[str, Any]] = []
    for item in channel.findall("item"):
        title = _text(item, "title")
        link = _text(item, "link") or _text(item, "{http://purl.org/rss/1.0/}link")
        item_source = _text(item, "source")
        source_node = item.find("source")
        item_source_url = str(source_node.attrib.get("url") or "").strip() if source_node is not None else ""
        published_at = _parse_feed_date(
            _text(item, "pubDate")
            or _text(item, "published")
            or _text(item, "{http://purl.org/dc/elements/1.1/}date")
        )
        out.append(
            {
                "title": title,
                "url": link,
                "source": item_source or source_title,
                "source_url": item_source_url,
                "published_at": published_at,
                "snippet": _strip_html(_text(item, "description") or _text(item, "summary")),
                "raw_collector": "rss",
                "feed_url": source_url,
            }
        )
    return [item for item in out if item.get("title") or item.get("url")]


def _parse_rdf(root: ET.Element, *, source_url: str) -> List[Dict[str, Any]]:
    if _local_name(root.tag).lower() != "rdf":
        return []
    source_title = ""
    for child in list(root):
        if _local_name(child.tag) == "channel":
            source_title = _child_text(child, "title")
            break
    out: List[Dict[str, Any]] = []
    for item in list(root):
        if _local_name(item.tag) != "item":
            continue
        out.append(
            {
                "title": _child_text(item, "title"),
                "url": _child_text(item, "link"),
                "source": source_title,
                "published_at": _parse_feed_date(
                    _child_text(item, "date") or _child_text(item, "published") or _child_text(item, "updated")
                ),
                "snippet": _strip_html(_child_text(item, "description") or _child_text(item, "summary")),
                "raw_collector": "rss",
                "feed_url": source_url,
            }
        )
    return [item for item in out if item.get("title") or item.get("url")]


def _parse_atom(root: ET.Element, *, source_url: str) -> List[Dict[str, Any]]:
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    if _local_name(root.tag) != "feed":
        return []
    source_title = _child_text(root, "title")
    out: List[Dict[str, Any]] = []
    entries = root.findall("atom:entry", ns) or root.findall("entry")
    for entry in entries:
        link = ""
        link_node = entry.find("atom:link", ns)
        if link_node is None:
            link_node = entry.find("link")
        if link_node is not None:
            link = str(link_node.attrib.get("href") or link_node.text or "").strip()
        out.append(
            {
                "title": _child_text(entry, "title"),
                "url": link,
                "source": source_title,
                "published_at": _parse_feed_date(
                    _child_text(entry, "published") or _child_text(entry, "updated")
                ),
                "snippet": _strip_html(_child_text(entry, "summary") or _child_text(entry, "content")),
                "raw_collector": "atom",
                "feed_url": source_url,
            }
        )
    return [item for item in out if item.get("title") or item.get("url")]


def _text(node: ET.Element, path: str) -> str:
    child = node.find(path)
    if child is None or child.text is None:
        return ""
    return normalize_space(child.text)


def _child_text(node: ET.Element, local_name: str) -> str:
    for child in list(node):
        if _local_name(child.tag) == local_name and child.text:
            return normalize_space(child.text)
    return ""


def _local_name(tag: str) -> str:
    raw = str(tag or "")
    if "}" in raw:
        return raw.rsplit("}", 1)[1]
    return raw


def _parse_feed_date(value: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    try:
        dt = parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return isoformat_utc(dt)
    except Exception:
        pass
    try:
        normalized = raw.replace("Z", "+00:00")
        dt = datetime.fromisoformat(normalized)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return isoformat_utc(dt)
    except Exception:
        pass
    return raw


def _strip_html(value: str) -> str:
    import re

    text = re.sub(r"<[^>]+>", " ", str(value or ""))
    return normalize_space(text)


def _sort_by_published_desc(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    def key(item: Dict[str, Any]) -> float:
        dt = parse_datetime_to_utc(str(item.get("published_at") or ""))
        return dt.timestamp() if dt else 0.0

    return sorted(items, key=key, reverse=True)
