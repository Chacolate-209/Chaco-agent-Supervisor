from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, List

import requests

from .models import NewsArticle, TopicProfile
from .storage import TopicNewsStorage, write_json
from .text_utils import canonicalize_url, host_from_url, isoformat_utc, normalize_space, stable_id


DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; ChacoTopicNews/1.0; +https://localhost)",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


@dataclass
class ContentFetchResult:
    articles: List[NewsArticle] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    fetched_count: int = 0
    cached_count: int = 0


class ArticleContentFetcher:
    def __init__(
        self,
        *,
        storage: TopicNewsStorage | None = None,
        session: requests.Session | None = None,
        timeout_sec: int = 8,
    ) -> None:
        self.storage = storage or TopicNewsStorage()
        self.session = session or requests.Session()
        self.timeout_sec = timeout_sec

    def enrich(
        self,
        articles: List[NewsArticle],
        profile: TopicProfile,
        *,
        config: Dict[str, Any] | None = None,
    ) -> ContentFetchResult:
        config = dict(config or {})
        max_articles = max(0, min(_int_config(config.get("max_articles"), default=12), 80))
        min_source_tier = max(1, min(int(config.get("max_source_tier") or 3), 5))
        min_text_chars = max(120, min(int(config.get("min_text_chars") or 400), 2000))
        skip_google_news_urls = _bool_config(config.get("skip_google_news_urls"), default=True)
        result = ContentFetchResult(articles=list(articles or []))
        if max_articles <= 0:
            return result

        selected = 0
        for article in sorted(result.articles, key=_fetch_priority):
            if selected >= max_articles:
                break
            if not article.url or int(article.source_tier or 3) > min_source_tier:
                continue
            if skip_google_news_urls and _is_google_news_url(article.url):
                continue
            if len(str(article.full_text_excerpt or article.content_excerpt or "")) >= min_text_chars:
                continue
            selected += 1
            status = self._load_or_fetch(article, profile=profile, config=config)
            if status == "cached":
                result.cached_count += 1
            elif status == "fetched":
                result.fetched_count += 1
            elif status:
                result.warnings.append(f"{article.url}: {status}")
        return result

    def _load_or_fetch(self, article: NewsArticle, *, profile: TopicProfile, config: Dict[str, Any]) -> str:
        cache_path = self._cache_path(article.url)
        cached = _read_json(cache_path)
        if isinstance(cached, dict) and cached.get("status") == "fetched":
            self._apply_cache(article, cache_path, cached)
            return "cached"

        try:
            response = self.session.get(article.url, headers=DEFAULT_HEADERS, timeout=self.timeout_sec)
            response.raise_for_status()
            html = str(getattr(response, "text", "") or "")
        except Exception as exc:
            record = _cache_record(article.url, status="failed", error=str(exc))
            write_json(cache_path, record)
            article.full_text_path = str(cache_path)
            article.content_fetch_status = "failed"
            return f"fetch_failed:{exc}"

        text = extract_article_text(html)
        if not text:
            record = _cache_record(article.url, status="empty")
            write_json(cache_path, record)
            article.full_text_path = str(cache_path)
            article.content_fetch_status = "empty"
            return "empty_text"

        excerpt_chars = max(600, min(int(config.get("excerpt_chars") or 2200), 6000))
        record = _cache_record(
            article.url,
            status="fetched",
            title=article.title,
            text=text,
            excerpt=text[:excerpt_chars],
        )
        write_json(cache_path, record)
        self._apply_cache(article, cache_path, record)
        return "fetched"

    def _cache_path(self, url: str) -> Path:
        key = stable_id("", canonicalize_url(url), length=24)
        return self.storage.data_dir / "cache" / "articles" / f"{key}.json"

    @staticmethod
    def _apply_cache(article: NewsArticle, cache_path: Path, record: Dict[str, Any]) -> None:
        excerpt = _clean_article_text(normalize_space(str(record.get("excerpt") or record.get("text") or "")))
        article.full_text_path = str(cache_path)
        article.full_text_excerpt = excerpt[:6000]
        article.content_fetch_status = str(record.get("status") or "")
        if excerpt and not article.content_excerpt:
            article.content_excerpt = excerpt[:1200]


def extract_article_text(html: str) -> str:
    parser = _ReadableHTMLParser()
    try:
        parser.feed(str(html or ""))
    except Exception:
        return ""
    text = normalize_space(" ".join(parser.parts))
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    text = _clean_article_text(text)
    return text[:50000]


def _clean_article_text(text: str) -> str:
    cleaned = str(text or "")
    noise_patterns = [
        r"Getting the conversation ready\.\.\.",
        r"Posts from this (?:topic|author) will be added to your daily email digest and your homepage feed\.?",
        r"\bJun\s+\d{1,2},\s+20\d{2},\s+\d{1,2}:\d{2}\s+[AP]M\s+UTC\b",
        r"\b(?:Senior Policy Reporter|is a London-based reporter at covering all things AI and a Senior Tarbell Fellow)\.?",
    ]
    for pattern in noise_patterns:
        cleaned = re.sub(pattern, " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\|\s*Image:\s*.{0,180}?(?=\s+[A-Z][a-z]+|\s+Posts\s+from|$)", " ", cleaned)
    cleaned = re.sub(r"\bImage:\s*.{0,180}?(?=\s+All\s+the\s+latest|\s+Posts\s+from|$)", " ", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    return normalize_space(cleaned)


def _cache_record(url: str, *, status: str, title: str = "", text: str = "", excerpt: str = "", error: str = "") -> Dict[str, Any]:
    return {
        "url": canonicalize_url(url),
        "status": status,
        "title": title,
        "text": text,
        "excerpt": excerpt or text[:2200],
        "error": error,
        "fetched_at": isoformat_utc(datetime.now(timezone.utc)),
        "extractor": "htmlparser-v1",
    }


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _fetch_priority(article: NewsArticle) -> tuple[int, int]:
    url = str(article.url or "")
    google_news = _is_google_news_url(url)
    tier = int(article.source_tier or 3)
    return (1 if google_news else 0, tier)


def _is_google_news_url(url: str) -> bool:
    host = host_from_url(str(url or ""))
    return host == "news.google.com" or host.endswith(".news.google.com")


def _bool_config(value: Any, *, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _int_config(value: Any, *, default: int) -> int:
    if value is None:
        return default
    try:
        return int(value)
    except Exception:
        return default


class _ReadableHTMLParser(HTMLParser):
    SKIP_TAGS = {"script", "style", "noscript", "svg", "canvas", "nav", "footer", "header", "form"}
    TEXT_TAGS = {"p", "article", "section", "main", "h1", "h2", "h3", "li", "blockquote"}

    def __init__(self) -> None:
        super().__init__()
        self.parts: List[str] = []
        self._skip_depth = 0
        self._capture_depth = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        lowered = tag.lower()
        if lowered in self.SKIP_TAGS:
            self._skip_depth += 1
            return
        if lowered in self.TEXT_TAGS:
            self._capture_depth += 1

    def handle_endtag(self, tag: str) -> None:
        lowered = tag.lower()
        if lowered in self.SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
            return
        if lowered in self.TEXT_TAGS and self._capture_depth > 0:
            self._capture_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        text = normalize_space(data)
        if len(text) < 20:
            return
        if self._capture_depth > 0 or len(text) >= 80:
            self.parts.append(text)
