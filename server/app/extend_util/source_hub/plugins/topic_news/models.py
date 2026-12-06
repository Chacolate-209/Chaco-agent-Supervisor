from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, dataclass, field as dc_field, replace
from typing import Any, Dict, List, Optional


@dataclass
class TopicProfile:
    profile_id: str
    name: str
    description: str = ""
    # A monitoring profile owns its archive/KB boundary.  Directions are the
    # individual, independently collected focuses within that boundary.  The
    # legacy target_topics/keywords fields remain authoritative fallbacks so
    # existing profiles and their material archives keep working unchanged.
    watch_directions: List[Dict[str, Any]] = dc_field(default_factory=list)
    target_topics: List[str] = dc_field(default_factory=list)
    keywords: List[str] = dc_field(default_factory=list)
    entities: List[Any] = dc_field(default_factory=list)
    alias_map: Dict[str, Any] = dc_field(default_factory=dict)
    entity_type_hints: Dict[str, str] = dc_field(default_factory=dict)
    excluded_terms: List[str] = dc_field(default_factory=list)
    languages: List[str] = dc_field(default_factory=list)
    include_sources: List[str] = dc_field(default_factory=list)
    exclude_sources: List[str] = dc_field(default_factory=list)
    source_policy: Dict[str, Any] = dc_field(default_factory=dict)
    connector_policy: Dict[str, Any] = dc_field(default_factory=dict)
    freshness_hours: int = 24
    max_items: int = 80
    report_time: str = "09:00"
    kb_export_enabled: bool = True
    auto_parse_kb: bool = True
    graph_sync_enabled: bool = False

    @classmethod
    def from_dict(cls, payload: Dict[str, Any]) -> "TopicProfile":
        data = dict(payload or {})
        return cls(
            profile_id=str(data.get("profile_id") or data.get("id") or "").strip(),
            name=str(data.get("name") or "").strip(),
            description=str(data.get("description") or "").strip(),
            watch_directions=_to_watch_directions(data.get("watch_directions") or data.get("directions")),
            target_topics=_to_str_list(data.get("target_topics")),
            keywords=_to_str_list(data.get("keywords")),
            entities=list(data.get("entities") or []),
            alias_map=dict(data.get("alias_map") or {}),
            entity_type_hints=dict(data.get("entity_type_hints") or {}),
            excluded_terms=_to_str_list(data.get("excluded_terms") or data.get("exclude_terms")),
            languages=_to_str_list(data.get("languages")),
            include_sources=_to_str_list(data.get("include_sources")),
            exclude_sources=_to_str_list(data.get("exclude_sources")),
            source_policy=dict(data.get("source_policy") or {}),
            connector_policy=dict(data.get("connector_policy") or {}),
            freshness_hours=_to_int(data.get("freshness_hours"), default=24),
            max_items=_to_int(data.get("max_items"), default=80),
            report_time=str(data.get("report_time") or "09:00").strip() or "09:00",
            kb_export_enabled=_to_bool(data.get("kb_export_enabled"), default=True),
            auto_parse_kb=_to_bool(
                data.get("auto_parse_kb", (data.get("source_policy") or {}).get("auto_parse_kb")),
                default=True,
            ),
            graph_sync_enabled=_to_bool(data.get("graph_sync_enabled"), default=False),
        )

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def enabled_watch_directions(self) -> List[Dict[str, Any]]:
        """Return validated configured directions, or one legacy direction.

        A profile ID intentionally remains the only storage identity: changing
        directions must not move or disconnect that profile's collected
        materials, exports, or topic-news KB.
        """
        configured = [item for item in self.watch_directions if item.get("enabled", True)]
        if configured:
            return [deepcopy(item) for item in configured]
        if self.watch_directions:
            return []
        terms = _unique_strings([*self.target_topics, *self.keywords])
        if not terms and not self.entities:
            return []
        return [{
            "direction_id": "legacy-default",
            "name": self.name or "默认方向",
            "target_topics": list(self.target_topics),
            "keywords": list(self.keywords),
            "entities": deepcopy(self.entities),
            "enabled": True,
            "legacy": True,
        }]

    def monitoring_terms(self, *, include_disabled: bool = True) -> List[str]:
        """Terms used for profile recognition and local-material retrieval."""
        terms: List[Any] = [*self.target_topics, *self.keywords]
        directions = self.watch_directions if include_disabled else self.enabled_watch_directions()
        for direction in directions:
            if not isinstance(direction, dict):
                continue
            terms.extend(direction.get("target_topics") or direction.get("topics") or [])
            terms.extend(direction.get("keywords") or [])
            terms.extend(_entity_names(direction.get("entities") or []))
        terms.extend(_entity_names(self.entities))
        return _unique_strings(terms)

    def for_watch_direction(self, direction: Dict[str, Any]) -> "TopicProfile":
        """Build a transient per-direction query profile without changing ID."""
        raw = dict(direction or {})
        topics = _to_str_list(raw.get("target_topics") or raw.get("topics"))
        direction_keywords = _to_str_list(raw.get("keywords"))
        # A collection lane must not inherit every profile-wide keyword: doing
        # so makes all directions issue the same broad source-pack query and
        # leaves later lanes empty after de-duplication.
        keywords = direction_keywords or list(self.keywords)
        entities = [*deepcopy(self.entities), *deepcopy(list(raw.get("entities") or []))]
        policy = deepcopy(self.source_policy)
        policy["watch_direction"] = {
            "direction_id": str(raw.get("direction_id") or raw.get("id") or "").strip(),
            "name": str(raw.get("name") or "").strip(),
            "target_topics": topics,
            "keywords": direction_keywords,
            "entities": deepcopy(list(raw.get("entities") or [])),
        }
        return replace(
            self,
            watch_directions=[deepcopy(raw)],
            target_topics=topics or list(self.target_topics),
            keywords=keywords,
            entities=entities,
            freshness_hours=_to_int(raw.get("freshness_hours"), default=self.freshness_hours),
            source_policy=policy,
        )


@dataclass
class EntityMention:
    canonical_name: str
    entity_name: str
    entity_type: str = "unknown"
    confidence: float = 0.0
    evidence_text: str = ""
    field: str = ""
    aliases: List[str] = dc_field(default_factory=list)
    mention_count: int = 1

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class NewsArticle:
    article_id: str = ""
    title: str = ""
    url: str = ""
    original_url: str = ""
    resolved_url: str = ""
    url_resolution_status: str = ""
    source: str = ""
    source_tier: int = 3
    published_at: str = ""
    fetched_at: str = ""
    language: str = ""
    snippet: str = ""
    content_excerpt: str = ""
    full_text_path: str = ""
    full_text_excerpt: str = ""
    content_fetch_status: str = ""
    authors: List[str] = dc_field(default_factory=list)
    topic_tags: List[str] = dc_field(default_factory=list)
    entity_mentions: List[Dict[str, Any]] = dc_field(default_factory=list)
    raw_collector: str = ""
    freshness_state: str = "unknown"
    confidence: float = 0.0
    evidence_hash: str = ""
    personalization_score: float = 0.0
    reasons: List[str] = dc_field(default_factory=list)

    @classmethod
    def from_dict(cls, payload: Dict[str, Any]) -> "NewsArticle":
        data = dict(payload or {})
        mentions: List[Dict[str, Any]] = []
        for item in data.get("entity_mentions") or []:
            if isinstance(item, EntityMention):
                mentions.append(item.to_dict())
            elif isinstance(item, dict):
                mentions.append(dict(item))
        return cls(
            article_id=str(data.get("article_id") or data.get("id") or "").strip(),
            title=str(data.get("title") or "").strip(),
            url=str(data.get("url") or data.get("link") or "").strip(),
            original_url=str(data.get("original_url") or data.get("google_news_url") or "").strip(),
            resolved_url=str(data.get("resolved_url") or "").strip(),
            url_resolution_status=str(data.get("url_resolution_status") or "").strip(),
            source=str(data.get("source") or data.get("source_name") or "").strip(),
            source_tier=_to_int(data.get("source_tier"), default=3),
            published_at=str(data.get("published_at") or data.get("published") or "").strip(),
            fetched_at=str(data.get("fetched_at") or "").strip(),
            language=str(data.get("language") or "").strip(),
            snippet=str(data.get("snippet") or data.get("summary") or "").strip(),
            content_excerpt=str(data.get("content_excerpt") or data.get("content") or "").strip(),
            full_text_path=str(data.get("full_text_path") or "").strip(),
            full_text_excerpt=str(data.get("full_text_excerpt") or "").strip(),
            content_fetch_status=str(data.get("content_fetch_status") or "").strip(),
            authors=_to_str_list(data.get("authors")),
            topic_tags=_to_str_list(data.get("topic_tags")),
            entity_mentions=mentions,
            raw_collector=str(data.get("raw_collector") or "").strip(),
            freshness_state=str(data.get("freshness_state") or "unknown").strip(),
            confidence=float(data.get("confidence") or 0.0),
            evidence_hash=str(data.get("evidence_hash") or "").strip(),
            personalization_score=float(data.get("personalization_score") or 0.0),
            reasons=_to_str_list(data.get("reasons")),
        )

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class NewsEventCluster:
    cluster_id: str
    profile_id: str
    primary_title: str
    article_ids: List[str] = dc_field(default_factory=list)
    sources: List[str] = dc_field(default_factory=list)
    source_count: int = 0
    first_published_at: str = ""
    last_published_at: str = ""
    first_seen_at: str = ""
    last_seen_at: str = ""
    lifecycle_phase: str = "breaking"
    importance_score: float = 0.0
    confidence_score: float = 0.0
    topic_tags: List[str] = dc_field(default_factory=list)
    entity_mentions: List[Dict[str, Any]] = dc_field(default_factory=list)
    evidence_refs: List[str] = dc_field(default_factory=list)
    merge_reasons: List[str] = dc_field(default_factory=list)
    personalization_score: float = 0.0
    reasons: List[str] = dc_field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class DailyTopicReport:
    report_id: str
    profile_id: str
    report_date: str
    generated_at: str
    output_language: str = "zh-CN"
    language_instruction: str = "报告正文使用中文；新闻标题、来源名称和专有名词可保留原文。"
    window_start_at: str = ""
    window_end_at: str = ""
    headline_summary: str = ""
    key_signals: List[Dict[str, Any]] = dc_field(default_factory=list)
    clusters: List[Dict[str, Any]] = dc_field(default_factory=list)
    risks: List[str] = dc_field(default_factory=list)
    followups: List[str] = dc_field(default_factory=list)
    report_method: str = "rule"
    model_report_status: str = ""
    model_report_error: str = ""
    model_report_excerpt: str = ""
    markdown_path: str = ""
    json_path: str = ""
    export_path: str = ""
    kb_parse_status: str = "pending"
    graph_sync_status: str = "pending"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class EntityDayRecord:
    profile_id: str
    entity_name: str
    entity_type: str
    date: str
    article_ids: List[str] = dc_field(default_factory=list)
    cluster_ids: List[str] = dc_field(default_factory=list)
    first_seen_at: str = ""
    last_seen_at: str = ""
    mention_count: int = 0
    source_count: int = 0
    confidence_score: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _to_str_list(value: Any) -> List[str]:
    if value is None:
        return []
    items = value if isinstance(value, list) else [value]
    out: List[str] = []
    seen: set[str] = set()
    for item in items:
        text = str(item or "").strip()
        if not text:
            continue
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(text)
    return out


def _to_watch_directions(value: Any) -> List[Dict[str, Any]]:
    rows = value if isinstance(value, list) else []
    out: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for index, raw in enumerate(rows):
        if not isinstance(raw, dict):
            continue
        topics = _to_str_list(raw.get("target_topics") or raw.get("topics"))
        keywords = _to_str_list(raw.get("keywords"))
        entities = list(raw.get("entities") or [])
        name = str(raw.get("name") or raw.get("label") or "").strip()
        if not name:
            name = (topics or keywords or [f"方向 {index + 1}"])[0]
        direction_id = str(raw.get("direction_id") or raw.get("id") or name).strip()
        key = direction_id.lower()
        if key in seen:
            direction_id = f"{direction_id}-{index + 1}"
            key = direction_id.lower()
        seen.add(key)
        out.append(
            {
                "direction_id": direction_id[:120],
                "name": name[:160],
                "target_topics": topics,
                "keywords": keywords,
                "entities": entities,
                "enabled": _to_bool(raw.get("enabled"), default=True),
                "weight": _to_int(raw.get("weight"), default=1),
                **({"freshness_hours": _to_int(raw.get("freshness_hours"), default=24)} if raw.get("freshness_hours") is not None else {}),
            }
        )
    return out


def _entity_names(items: List[Any]) -> List[str]:
    names: List[str] = []
    for item in items:
        if isinstance(item, dict):
            names.append(str(item.get("name") or item.get("canonical_name") or ""))
            names.extend(str(alias or "") for alias in (item.get("aliases") or []))
        else:
            names.append(str(item or ""))
    return names


def _unique_strings(values: List[Any]) -> List[str]:
    out: List[str] = []
    seen: set[str] = set()
    for item in values:
        text = str(item or "").strip()
        if not text or text.lower() in seen:
            continue
        seen.add(text.lower())
        out.append(text)
    return out


def _to_int(value: Any, *, default: int) -> int:
    try:
        return int(value)
    except Exception:
        return default


def _to_bool(value: Any, *, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    return default
