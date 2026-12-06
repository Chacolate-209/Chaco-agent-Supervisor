from __future__ import annotations

import math
import time
from typing import Any, Dict, List

import requests

from .base import ConnectorResult, NewsConnector, topic_query
from .http_guard import bounded_get
from .rss import parse_feed_items
from ..models import TopicProfile
from ..source_health import source_health_registry
from ..source_packs import resolve_source_policy
from ..text_utils import date_key, host_from_url
from ..url_resolver import GoogleNewsURLResolver

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; ChacoTopicNews/1.0; +https://localhost)",
    "Accept": "application/rss+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
}


class GoogleNewsRSSConnector(NewsConnector):
    connector_name = "google_news_rss"
    endpoint = "https://news.google.com/rss/search"

    def __init__(
        self,
        *,
        timeout_sec: int = 8,
        session: requests.Session | None = None,
        url_resolver: GoogleNewsURLResolver | None = None,
    ) -> None:
        self.timeout_sec = timeout_sec
        self.session = session or requests.Session()
        self.url_resolver = url_resolver or GoogleNewsURLResolver(session=self.session)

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
        max_records = max(1, min(int(limit or profile.max_items or 50), 100))
        max_queries = max(1, min(int(config.get("max_queries") or source_policy.get("google_news_max_queries") or 5), 12))
        locales = _locales_for_profile(profile, config=config, source_policy=source_policy)
        warnings: List[str] = []
        items: List[Dict[str, Any]] = []
        seen_urls: set[str] = set()
        # Split budget across locales (en/zh) so neither side monopolizes.
        per_locale_cap = max(5, math.ceil(max_records / max(1, len(locales))))
        retries = config["retries"] if "retries" in config else 1
        attempts = max(1, min(int(retries), 4))
        # Resolving every Google News redirect can issue several additional
        # requests per result.  With independently collected directions that
        # turns a normal refresh into hundreds of serial requests.  Keep the
        # stable Google URL by default; callers that truly need publisher URLs
        # can explicitly opt in for a small, focused run.
        resolve_original_urls = bool(config.get("resolve_original_urls", False))

        for locale in locales:
            # Bilingual topic lanes: zh queries for CN locale, en queries for international.
            queries = _build_google_news_queries_for_locale(
                profile,
                locale=locale,
                config=config,
                source_policy=source_policy,
                window_start_at=window_start_at,
                window_end_at=window_end_at,
                max_queries=max_queries,
            )
            if not queries:
                warnings.append(f"{locale.get('hl')}: empty query lane")
                continue
            per_query_limit = max(8, math.ceil(per_locale_cap / max(1, len(queries))) + 3)
            locale_count = 0
            region = "domestic" if str(locale.get("gl") or "").upper() == "CN" else "international"
            for query in queries:
                params = {
                    "q": query,
                    "hl": config.get("hl") or locale["hl"],
                    "gl": config.get("gl") or locale["gl"],
                    "ceid": config.get("ceid") or locale["ceid"],
                }
                parsed: List[Dict[str, Any]] = []
                last_error = ""
                for attempt in range(attempts):
                    request_started = time.monotonic()
                    try:
                        skipped, reason = source_health_registry.should_skip(self.endpoint)
                        if skipped:
                            last_error = reason
                            break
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
                        feed_text = _read_response_text(response, timeout_sec=timeout_sec)
                        parsed = parse_feed_items(feed_text, source_url=response.url, limit=per_query_limit)
                        source_health_registry.record_success(
                            self.endpoint,
                            elapsed_ms=int((time.monotonic() - request_started) * 1000),
                        )
                        last_error = ""
                        break
                    except Exception as exc:
                        last_error = str(exc)
                        source_health_registry.record_failure(
                            self.endpoint,
                            elapsed_ms=int((time.monotonic() - request_started) * 1000),
                            error=last_error,
                        )
                        if attempt + 1 < attempts:
                            time.sleep(min(2.0, 0.4 * (attempt + 1)))
                if last_error:
                    warnings.append(f"{locale.get('hl')}:{query}: {last_error}")
                    continue

                for item in parsed:
                    enriched = _normalize_google_news_item(
                        dict(item),
                        url_resolver=self.url_resolver,
                        resolve_original_url=resolve_original_urls,
                    )
                    url = str(enriched.get("url") or "").strip()
                    if url and url in seen_urls:
                        continue
                    if url:
                        seen_urls.add(url)
                    enriched["raw_collector"] = self.connector_name
                    enriched.setdefault("query", query)
                    enriched.setdefault("locale", locale.get("hl") or "")
                    enriched.setdefault("google_locale", locale.get("hl") or "")
                    enriched.setdefault("region", region)
                    items.append(enriched)
                    locale_count += 1
                    if locale_count >= per_locale_cap or len(items) >= max_records:
                        break
                if locale_count >= per_locale_cap or len(items) >= max_records:
                    break
            if len(items) >= max_records:
                break

        return ConnectorResult(
            connector=self.connector_name,
            items=items[:max_records],
            ok=bool(items) or not warnings,
            warnings=warnings,
            elapsed_ms=int((time.time() - started) * 1000),
        )


def _read_response_text(response: requests.Response, *, timeout_sec: int) -> str:
    """Bound the whole HTTP body, not merely a gap between socket reads."""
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


def _build_google_news_queries_for_locale(
    profile: TopicProfile,
    *,
    locale: Dict[str, str],
    config: Dict[str, Any],
    source_policy: Dict[str, Any],
    window_start_at: str = "",
    window_end_at: str = "",
    max_queries: int = 5,
) -> List[str]:
    """Pick language-matched query lane for a Google News locale."""
    is_zh = str(locale.get("hl") or "").lower().startswith("zh") or str(locale.get("gl") or "").upper() == "CN"
    # Direction terms take precedence over pack-wide seed queries.  Packs
    # provide reliable sources and defaults, but their broad query must not
    # collapse multiple configured directions into identical collection runs.
    direction_queries = _watch_direction_queries(profile, is_zh=is_zh)
    if direction_queries:
        return _finalize_queries(
            direction_queries,
            profile=profile,
            config=config,
            window_start_at=window_start_at,
            window_end_at=window_end_at,
            max_queries=max_queries,
        )
    lane_key = "google_news_queries_zh" if is_zh else "google_news_queries_en"
    explicit = config.get("queries_zh" if is_zh else "queries_en")
    if explicit is None:
        explicit = config.get("queries")
    if isinstance(explicit, list) and explicit:
        base = [str(x or "").strip() for x in explicit if str(x or "").strip()]
    else:
        base = [str(x or "").strip() for x in (source_policy.get(lane_key) or []) if str(x or "").strip()]
        if not base:
            # Fall back to bilingual split of combined list / topic labels.
            topic_label = str(source_policy.get("topic_zh" if is_zh else "topic_en") or "").strip()
            if topic_label:
                base.append(topic_label)
            for q in source_policy.get("google_news_queries") or []:
                text = str(q or "").strip()
                if not text:
                    continue
                has_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in text)
                if is_zh and has_cjk:
                    base.append(text)
                elif (not is_zh) and not has_cjk:
                    base.append(text)
        if not base:
            # Last resort: old combined builder (may mix languages).
            return _build_google_news_queries(
                profile,
                config=config,
                window_start_at=window_start_at,
                window_end_at=window_end_at,
                max_queries=max_queries,
            )

    return _finalize_queries(
        base,
        profile=profile,
        config=config,
        window_start_at=window_start_at,
        window_end_at=window_end_at,
        max_queries=max_queries,
    )


def _watch_direction_queries(profile: TopicProfile, *, is_zh: bool) -> List[str]:
    direction = dict(profile.source_policy or {}).get("watch_direction")
    if not isinstance(direction, dict):
        return []
    values: List[str] = []
    values.extend(str(item or "").strip() for item in (direction.get("target_topics") or []))
    values.extend(str(item or "").strip() for item in (direction.get("keywords") or []))
    for entity in direction.get("entities") or []:
        if isinstance(entity, dict):
            values.append(str(entity.get("name") or entity.get("canonical_name") or "").strip())
        else:
            values.append(str(entity or "").strip())
    values = [item for item in values if item]
    if not values:
        return []
    language_matched = [
        item for item in values if (any("\u4e00" <= ch <= "\u9fff" for ch in item) if is_zh else not any("\u4e00" <= ch <= "\u9fff" for ch in item))
    ]
    chosen = language_matched or values
    return [f"({' OR '.join(chosen[:6])})"]


def _finalize_queries(
    base: List[str],
    *,
    profile: TopicProfile,
    config: Dict[str, Any],
    window_start_at: str,
    window_end_at: str,
    max_queries: int,
) -> List[str]:
    out: List[str] = []
    seen: set[str] = set()
    freshness = _freshness_clause(
        profile, config=config, window_start_at=window_start_at, window_end_at=window_end_at
    )
    for query in base:
        normalized = " ".join(str(query or "").split())
        if not normalized:
            continue
        if freshness and "when:" not in normalized and "after:" not in normalized and "before:" not in normalized:
            normalized = f"{normalized} {freshness}"
        key = normalized.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(normalized)
        if len(out) >= max_queries:
            break
    return out


def _build_google_news_queries(
    profile: TopicProfile,
    *,
    config: Dict[str, Any],
    window_start_at: str = "",
    window_end_at: str = "",
    max_queries: int = 5,
) -> List[str]:
    explicit_queries = config.get("queries")
    if isinstance(explicit_queries, list) and explicit_queries:
        base_queries = [str(item or "").strip() for item in explicit_queries]
    else:
        explicit_query = str(config.get("query") or "").strip()
        base_queries = [explicit_query] if explicit_query else []
        source_policy = resolve_source_policy(profile.source_policy)
        profile_queries = source_policy.get("google_news_queries") if isinstance(source_policy, dict) else None
        if isinstance(profile_queries, list):
            base_queries.extend(str(item or "").strip() for item in profile_queries)
        trusted_domains = source_policy.get("trusted_domains") if isinstance(source_policy, dict) else None
        if isinstance(trusted_domains, list):
            primary_terms = [str(item or "").strip() for item in (profile.keywords or [])[:4] if str(item or "").strip()]
            scoped_terms = " OR ".join(primary_terms[:3]) if primary_terms else topic_query(profile)
            for domain in trusted_domains[:5]:
                host = str(domain or "").strip()
                if host and scoped_terms:
                    base_queries.append(f"site:{host} ({scoped_terms})")
        if not base_queries:
            combined = topic_query(profile)
            if combined:
                base_queries.append(combined)
        for term in list(profile.keywords or []) + list(profile.target_topics or []):
            text = str(term or "").strip()
            if text:
                base_queries.append(text)

    out: List[str] = []
    seen: set[str] = set()
    freshness = _freshness_clause(profile, config=config, window_start_at=window_start_at, window_end_at=window_end_at)
    for query in base_queries:
        normalized = " ".join(str(query or "").split())
        if not normalized:
            continue
        if freshness and "when:" not in normalized and "after:" not in normalized and "before:" not in normalized:
            normalized = f"{normalized} {freshness}"
        key = normalized.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(normalized)
        if len(out) >= max_queries:
            break
    return out


def _freshness_clause(
    profile: TopicProfile,
    *,
    config: Dict[str, Any],
    window_start_at: str,
    window_end_at: str,
) -> str:
    if config.get("freshness") is False:
        return ""
    start_day = date_key(window_start_at)
    end_day = date_key(window_end_at)
    if start_day or end_day:
        parts: List[str] = []
        if start_day:
            parts.append(f"after:{start_day}")
        if end_day:
            parts.append(f"before:{end_day}")
        return " ".join(parts)
    days = max(1, math.ceil(max(1, int(profile.freshness_hours or 24)) / 24))
    return f"when:{days}d"


def _google_news_locale(language: str) -> Dict[str, str]:
    lang = str(language or "").strip().lower()
    if lang.startswith("zh"):
        return {"hl": "zh-CN", "gl": "CN", "ceid": "CN:zh-Hans"}
    return {"hl": "en-US", "gl": "US", "ceid": "US:en"}


def _locales_for_profile(
    profile: TopicProfile,
    *,
    config: Dict[str, Any],
    source_policy: Dict[str, Any],
) -> List[Dict[str, str]]:
    """Prefer dual en+zh locales when profile/languages or packs imply both."""
    if config.get("hl") and config.get("gl") and config.get("ceid"):
        return [
            {
                "hl": str(config.get("hl")),
                "gl": str(config.get("gl")),
                "ceid": str(config.get("ceid")),
            }
        ]

    locales: List[Dict[str, str]] = []
    seen: set[str] = set()

    def _add(language: str) -> None:
        locale = _google_news_locale(language)
        key = f"{locale['hl']}|{locale['gl']}"
        if key in seen:
            return
        seen.add(key)
        locales.append(locale)

    # Explicit multi-locale list in policy.
    multi = source_policy.get("google_news_locales") or source_policy.get("google_news_languages")
    if isinstance(multi, list) and multi:
        for item in multi:
            _add(str(item or ""))
        if locales:
            return locales

    langs = [str(x or "").strip() for x in (profile.languages or []) if str(x or "").strip()]
    has_zh = any(x.lower().startswith("zh") for x in langs)
    has_en = any(x.lower().startswith("en") for x in langs)
    preferred = str(config.get("language") or source_policy.get("google_news_language") or "").strip()
    packs = [str(x).lower() for x in (source_policy.get("resolved_source_packs") or source_policy.get("enabled_source_packs") or [])]
    pack_implies_cn = any(p.startswith("cn-") or p.startswith("china") for p in packs)
    pack_implies_global = any(p in {"ai-industry", "tech-general", "world-general", "finance-markets"} for p in packs)

    if preferred:
        _add(preferred)
    if has_zh or pack_implies_cn:
        _add("zh-CN")
    if has_en or pack_implies_global or not locales:
        _add("en")
    # Profile default languages often ["zh-CN","en"] → dual locale.
    if has_zh and has_en:
        _add("zh-CN")
        _add("en")
    if not locales:
        _add("en")
    return locales


def _preferred_google_language(profile: TopicProfile) -> str:
    source_policy = resolve_source_policy(profile.source_policy)
    preferred = str(source_policy.get("google_news_language") or "").strip()
    if preferred:
        return preferred
    for language in profile.languages or []:
        text = str(language or "").strip()
        if text.lower().startswith("en"):
            return text
    return profile.languages[0] if profile.languages else ""


def _normalize_google_news_item(
    item: Dict[str, Any],
    *,
    url_resolver: GoogleNewsURLResolver | None = None,
    resolve_original_url: bool = False,
) -> Dict[str, Any]:
    title, source = _split_google_title(str(item.get("title") or ""))
    if title:
        item["title"] = title
    if source:
        item["source"] = source
    elif " - Google News" in str(item.get("source") or ""):
        item["source"] = host_from_url(str(item.get("url") or "")) or "Google News"
    raw_url = str(item.get("url") or "").strip()
    if resolve_original_url and raw_url:
        resolution = (url_resolver or GoogleNewsURLResolver()).resolve(raw_url)
        item["url_resolution_status"] = resolution.status
        item["url_resolution_method"] = resolution.method
        if resolution.status == "resolved" and resolution.resolved_url:
            item["original_url"] = resolution.original_url
            item["google_news_url"] = resolution.original_url
            item["resolved_url"] = resolution.resolved_url
            item["url"] = resolution.resolved_url
        elif resolution.status in {"failed", "unresolved"}:
            item["google_news_url"] = resolution.original_url
            if resolution.error:
                item["url_resolution_error"] = resolution.error
    return item


def _split_google_title(title: str) -> tuple[str, str]:
    raw = str(title or "").strip()
    if " - " not in raw:
        return raw, ""
    headline, source = raw.rsplit(" - ", 1)
    source = source.strip()
    if not headline.strip() or not source:
        return raw, ""
    return headline.strip(), source
