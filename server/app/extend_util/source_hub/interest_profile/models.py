from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List


@dataclass
class GlobalInterestProfile:
    """
    Shared user portrait for Source Hub discovery channels.

    Inspired by AI Product Radar UserProfile, but kept lightweight and local-first.
    """

    schema_version: str = "1"
    display_name: str = ""
    skills: List[str] = field(default_factory=list)
    interests: List[str] = field(default_factory=list)
    core_interests: List[str] = field(default_factory=list)
    explore_interests: List[str] = field(default_factory=list)
    interest_weights: Dict[str, float] = field(default_factory=dict)
    goal: str = ""
    level: str = "intermediate"
    content_preferences: List[str] = field(default_factory=lambda: ["project", "product", "model"])
    time_budget: str = "1 day"
    exclude_topics: List[str] = field(default_factory=list)
    preferred_sources: List[str] = field(default_factory=list)
    notes: str = ""

    @classmethod
    def from_dict(cls, payload: Dict[str, Any] | None) -> "GlobalInterestProfile":
        data = dict(payload or {})
        interests = _str_list(data.get("interests"))
        core = _str_list(data.get("core_interests")) or list(interests)
        return cls(
            schema_version=str(data.get("schema_version") or "1"),
            display_name=str(data.get("display_name") or "").strip(),
            skills=_str_list(data.get("skills")),
            interests=interests,
            core_interests=core,
            explore_interests=_str_list(data.get("explore_interests")),
            interest_weights=_weight_map(data.get("interest_weights")),
            goal=str(data.get("goal") or "").strip(),
            level=str(data.get("level") or "intermediate").strip() or "intermediate",
            content_preferences=_str_list(data.get("content_preferences"))
            or ["project", "product", "model"],
            time_budget=str(data.get("time_budget") or "1 day").strip() or "1 day",
            exclude_topics=_str_list(data.get("exclude_topics")),
            preferred_sources=_str_list(data.get("preferred_sources")),
            notes=str(data.get("notes") or "").strip(),
        )

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def all_interest_terms(self) -> List[str]:
        ordered: List[str] = []
        seen: set[str] = set()
        for term in list(self.core_interests) + list(self.interests) + list(self.explore_interests):
            key = term.lower()
            if key in seen:
                continue
            seen.add(key)
            ordered.append(term)
        return ordered


@dataclass
class ChannelSpecialty:
    """
    Per-channel search preference overlay on top of the global portrait.
    """

    channel_id: str
    enabled: bool = True
    keywords: List[str] = field(default_factory=list)
    exclude_terms: List[str] = field(default_factory=list)
    languages: List[str] = field(default_factory=list)
    topics: List[str] = field(default_factory=list)
    query_hints: List[str] = field(default_factory=list)
    content_types: List[str] = field(default_factory=list)
    settings: Dict[str, Any] = field(default_factory=dict)
    notes: str = ""

    @classmethod
    def from_dict(cls, payload: Dict[str, Any] | None, *, channel_id: str = "") -> "ChannelSpecialty":
        data = dict(payload or {})
        cid = str(data.get("channel_id") or channel_id or "").strip()
        return cls(
            channel_id=cid,
            enabled=_to_bool(data.get("enabled"), default=True),
            keywords=_str_list(data.get("keywords")),
            exclude_terms=_str_list(data.get("exclude_terms") or data.get("excluded_terms")),
            languages=_str_list(data.get("languages")),
            topics=_str_list(data.get("topics")),
            query_hints=_str_list(data.get("query_hints")),
            content_types=_str_list(data.get("content_types")),
            settings=dict(data.get("settings") or {}),
            notes=str(data.get("notes") or "").strip(),
        )

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ResolvedSearchProfile:
    """Merged view used by collectors: global + specialty."""

    channel_id: str
    goal: str = ""
    level: str = "intermediate"
    skills: List[str] = field(default_factory=list)
    interests: List[str] = field(default_factory=list)
    interest_weights: Dict[str, float] = field(default_factory=dict)
    exclude_terms: List[str] = field(default_factory=list)
    keywords: List[str] = field(default_factory=list)
    query_hints: List[str] = field(default_factory=list)
    languages: List[str] = field(default_factory=list)
    topics: List[str] = field(default_factory=list)
    content_preferences: List[str] = field(default_factory=list)
    settings: Dict[str, Any] = field(default_factory=dict)
    search_queries: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _str_list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        # support comma / newline separated
        parts = [part.strip() for part in value.replace("\n", ",").split(",")]
        return [part for part in parts if part]
    out: List[str] = []
    for item in value:
        text = str(item or "").strip()
        if text:
            out.append(text)
    return out


def _weight_map(value: Any) -> Dict[str, float]:
    if not isinstance(value, dict):
        return {}
    out: Dict[str, float] = {}
    for key, weight in value.items():
        name = str(key or "").strip()
        if not name:
            continue
        try:
            num = float(weight)
        except (TypeError, ValueError):
            continue
        out[name] = min(max(num, 0.0), 1.0)
    return out


def _to_bool(value: Any, *, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}
