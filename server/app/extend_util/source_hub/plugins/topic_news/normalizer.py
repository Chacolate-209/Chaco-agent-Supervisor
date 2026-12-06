from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List

from .models import NewsArticle, TopicProfile
from .source_packs import resolve_source_policy
from .text_utils import (
    canonicalize_url,
    host_from_url,
    isoformat_utc,
    mixed_tokens,
    normalize_title,
    overlap_ratio,
    parse_datetime_to_utc,
    stable_id,
    text_fingerprint,
)


@dataclass
class NormalizationIssue:
    reason: str
    item_ref: str = ""
    detail: str = ""

    def to_dict(self) -> Dict[str, str]:
        return {"reason": self.reason, "item_ref": self.item_ref, "detail": self.detail}


@dataclass
class NormalizationResult:
    articles: List[NewsArticle] = field(default_factory=list)
    rejected: List[NormalizationIssue] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "articles": [item.to_dict() for item in self.articles],
            "rejected": [item.to_dict() for item in self.rejected],
            "warnings": list(self.warnings),
        }


class ArticleNormalizer:
    def normalize(
        self,
        raw_items: Iterable[Dict[str, Any]],
        profile: TopicProfile,
        *,
        window_start_at: str = "",
        window_end_at: str = "",
        fetched_at: str = "",
    ) -> NormalizationResult:
        result = NormalizationResult()
        now = datetime.now(timezone.utc)
        fetched_dt = parse_datetime_to_utc(fetched_at) or now
        window_start = parse_datetime_to_utc(window_start_at)
        window_end = parse_datetime_to_utc(window_end_at)
        reference_end = window_end or fetched_dt
        freshness_start = reference_end - timedelta(hours=max(1, int(profile.freshness_hours or 24)))
        seen_keys: set[str] = set()

        for raw in raw_items or []:
            item = dict(raw or {})
            title = str(item.get("title") or "").strip()
            original_url = str(item.get("url") or item.get("link") or "").strip()
            canonical_url = canonicalize_url(original_url)
            item_ref = canonical_url or title[:80]
            if not title:
                result.rejected.append(NormalizationIssue("missing_title", item_ref=item_ref))
                continue
            if not canonical_url:
                result.rejected.append(NormalizationIssue("missing_url", item_ref=item_ref))
                continue

            published_dt = parse_datetime_to_utc(
                str(item.get("published_at") or item.get("published") or item.get("date") or "").strip()
            )
            if published_dt is None:
                result.rejected.append(NormalizationIssue("missing_or_invalid_published_at", item_ref=item_ref))
                continue
            if published_dt > fetched_dt + timedelta(hours=1):
                result.rejected.append(
                    NormalizationIssue(
                        "future_published_at",
                        item_ref=item_ref,
                        detail=isoformat_utc(published_dt),
                    )
                )
                continue
            if window_start is not None and published_dt < window_start:
                result.rejected.append(NormalizationIssue("before_window", item_ref=item_ref))
                continue
            if window_end is not None and published_dt > window_end:
                result.rejected.append(NormalizationIssue("after_window", item_ref=item_ref))
                continue
            if window_start is None and published_dt < freshness_start:
                result.rejected.append(NormalizationIssue("stale_by_freshness", item_ref=item_ref))
                continue

            source = str(item.get("source") or item.get("source_name") or "").strip() or host_from_url(canonical_url)
            source_host = host_from_url(canonical_url)
            if self._is_excluded_source(profile, source, source_host):
                result.rejected.append(NormalizationIssue("excluded_source", item_ref=item_ref, detail=source or source_host))
                continue

            relevance = self._topic_relevance(profile, title, item)
            min_relevance = self._min_relevance(profile)
            if relevance < min_relevance:
                result.rejected.append(
                    NormalizationIssue(
                        "low_topic_relevance",
                        item_ref=item_ref,
                        detail=f"{relevance:.3f}",
                    )
                )
                continue

            dedupe_key = canonical_url or f"{source_host}|{text_fingerprint(title)}"
            if dedupe_key in seen_keys:
                result.rejected.append(NormalizationIssue("duplicate_raw_item", item_ref=item_ref))
                continue
            seen_keys.add(dedupe_key)

            published_iso = isoformat_utc(published_dt)
            fetched_iso = isoformat_utc(fetched_dt)
            evidence_hash = stable_id("", canonical_url, normalize_title(title), published_iso)
            article = NewsArticle(
                article_id=str(item.get("article_id") or item.get("id") or "").strip()
                or stable_id("article", canonical_url, title, published_iso),
                title=title,
                url=canonical_url,
                original_url=str(item.get("original_url") or item.get("google_news_url") or "").strip(),
                resolved_url=str(item.get("resolved_url") or canonical_url).strip(),
                url_resolution_status=str(item.get("url_resolution_status") or "").strip(),
                source=source,
                source_tier=int(item.get("source_tier") or self._source_tier(profile, source, source_host)),
                published_at=published_iso,
                fetched_at=fetched_iso,
                language=str(item.get("language") or "").strip(),
                snippet=str(item.get("snippet") or item.get("summary") or item.get("description") or "").strip(),
                content_excerpt=str(item.get("content_excerpt") or item.get("content") or "").strip(),
                full_text_path=str(item.get("full_text_path") or "").strip(),
                full_text_excerpt=str(item.get("full_text_excerpt") or "").strip(),
                content_fetch_status=str(item.get("content_fetch_status") or "").strip(),
                authors=_to_str_list(item.get("authors")),
                topic_tags=_to_str_list(item.get("topic_tags")),
                raw_collector=str(item.get("raw_collector") or "").strip(),
                freshness_state="fresh",
                confidence=self._confidence(profile, item, source, source_host, relevance),
                evidence_hash=evidence_hash,
            )
            result.articles.append(article)
        return result

    @staticmethod
    def _is_excluded_source(profile: TopicProfile, source: str, host: str) -> bool:
        values = [source.lower(), host.lower()]
        for excluded in profile.exclude_sources:
            text = str(excluded or "").strip().lower()
            if not text:
                continue
            if any(value == text or value.endswith("." + text) for value in values if value):
                return True
        return False

    @staticmethod
    def _source_tier(profile: TopicProfile, source: str, host: str) -> int:
        source_policy = resolve_source_policy(profile.source_policy)
        tier_map = source_policy.get("tier_map") if isinstance(source_policy, dict) else {}
        if isinstance(tier_map, dict):
            for key in (source, host):
                if key in tier_map:
                    try:
                        return int(tier_map[key])
                    except Exception:
                        return 3
        return 3

    @staticmethod
    def _min_relevance(profile: TopicProfile) -> float:
        policy = resolve_source_policy(profile.source_policy)
        try:
            value = float(policy.get("min_relevance"))
        except Exception:
            value = 0.08
        if not profile.keywords and not profile.target_topics and not profile.entities:
            return 0.0
        return max(0.0, min(0.8, value))

    @staticmethod
    def _topic_relevance(profile: TopicProfile, title: str, item: Dict[str, Any]) -> float:
        text = " ".join(
            [
                str(title or ""),
                str(item.get("snippet") or item.get("summary") or item.get("description") or ""),
                str(item.get("content_excerpt") or item.get("content") or ""),
            ]
        )
        text_lower = text.lower()
        # Items collected by a direction already carry its ID.  Re-score them
        # against that lane only, otherwise any term from a sibling direction
        # can make a weakly related article pass the final profile-wide pass.
        exact_terms = _profile_terms(profile, item=item)
        exact_hits = 0
        for term in exact_terms:
            if term and term.lower() in text_lower:
                exact_hits += 1
        query_tokens = []
        for term in exact_terms:
            query_tokens.extend(mixed_tokens(term))
        token_score = overlap_ratio(query_tokens, mixed_tokens(text))
        exact_score = min(1.0, exact_hits / max(1, min(6, len(exact_terms))))
        return round(max(token_score, exact_score), 3)

    @staticmethod
    def _confidence(
        profile: TopicProfile,
        item: Dict[str, Any],
        source: str,
        host: str,
        relevance: float,
    ) -> float:
        try:
            provided = float(item.get("confidence") or 0.0)
        except Exception:
            provided = 0.0
        tier = max(1, min(5, int(item.get("source_tier") or ArticleNormalizer._source_tier(profile, source, host))))
        tier_score = {1: 0.30, 2: 0.22, 3: 0.14, 4: 0.08, 5: 0.04}.get(tier, 0.12)
        collector = str(item.get("raw_collector") or "").strip().lower()
        collector_score = 0.10 if collector in {"rss", "atom", "google_news_rss", "gdelt", "newsapi", "brave"} else 0.04
        relevance_score = min(0.24, max(0.0, relevance) * 0.24)
        source_score = 0.06 if source or host else 0.0
        base = 0.36 + tier_score + collector_score + relevance_score + source_score
        return round(min(0.98, max(provided, base)), 3)


def _profile_terms(profile: TopicProfile, *, item: Dict[str, Any] | None = None) -> List[str]:
    terms: List[str] = []
    direction_id = str((item or {}).get("watch_direction_id") or "").strip()
    direction_name = str((item or {}).get("watch_direction_name") or "").strip()
    matched_direction = next(
        (
            direction
            for direction in profile.watch_directions
            if str(direction.get("direction_id") or direction.get("id") or "").strip() == direction_id
            or (direction_name and str(direction.get("name") or "").strip() == direction_name)
        ),
        None,
    )
    if matched_direction:
        terms.extend(matched_direction.get("target_topics") or matched_direction.get("topics") or [])
        terms.extend(matched_direction.get("keywords") or [])
        terms.extend(_entity_names(matched_direction.get("entities") or []))
    else:
        terms.extend(profile.monitoring_terms())
    # Global entities (OpenAI, NVIDIA, etc.) are valuable for an unspecialized
    # profile, but are too broad for routing a shared feed into one direction.
    entity_items = (matched_direction.get("entities") or []) if matched_direction else (profile.entities or [])
    for item in entity_items:
        if isinstance(item, dict):
            terms.append(str(item.get("name") or item.get("canonical_name") or ""))
            terms.extend(str(alias or "") for alias in (item.get("aliases") or []))
        else:
            terms.append(str(item or ""))
    if not matched_direction:
        terms.extend(str(key or "") for key in (profile.alias_map or {}).keys())
        for value in (profile.alias_map or {}).values():
            if isinstance(value, list):
                terms.extend(str(item or "") for item in value)
            else:
                terms.append(str(value or ""))
    out: List[str] = []
    seen: set[str] = set()
    for term in terms:
        text = str(term or "").strip()
        if not text:
            continue
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(text)
    return out


def _to_str_list(value: Any) -> List[str]:
    if value is None:
        return []
    values = value if isinstance(value, list) else [value]
    out: List[str] = []
    for item in values:
        text = str(item or "").strip()
        if text:
            out.append(text)
    return out


def _entity_names(value: Any) -> List[str]:
    out: List[str] = []
    for item in value or []:
        if isinstance(item, dict):
            out.append(str(item.get("name") or item.get("canonical_name") or "").strip())
            out.extend(str(alias or "").strip() for alias in (item.get("aliases") or []))
        else:
            out.append(str(item or "").strip())
    return [item for item in out if item]
