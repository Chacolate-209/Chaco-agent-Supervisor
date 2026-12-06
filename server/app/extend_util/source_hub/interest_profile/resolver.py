from __future__ import annotations

from typing import List

from .models import ChannelSpecialty, GlobalInterestProfile, ResolvedSearchProfile
from .store import interest_profile_store


def resolve_search_profile(
    channel_id: str,
    *,
    global_profile: GlobalInterestProfile | None = None,
    specialty: ChannelSpecialty | None = None,
    max_queries: int = 6,
) -> ResolvedSearchProfile:
    """
    Merge global portrait + channel specialty into collector-facing search profile.
    """
    global_obj = global_profile or interest_profile_store.get_global()
    specialty_obj = specialty or interest_profile_store.get_specialty(channel_id)

    interests = global_obj.all_interest_terms()
    weights = dict(global_obj.interest_weights)
    for interest in interests:
        weights.setdefault(interest, 0.5)

    exclude = _unique([*global_obj.exclude_topics, *specialty_obj.exclude_terms])
    keywords = _unique([*specialty_obj.keywords, *specialty_obj.topics, *specialty_obj.query_hints])
    content_prefs = _unique([*specialty_obj.content_types, *global_obj.content_preferences])

    queries = build_search_queries(
        interests=interests,
        weights=weights,
        keywords=keywords,
        goal=global_obj.goal,
        query_hints=specialty_obj.query_hints,
        exclude=exclude,
        max_queries=max_queries,
    )

    return ResolvedSearchProfile(
        channel_id=str(channel_id or "").strip(),
        goal=global_obj.goal,
        level=global_obj.level,
        skills=list(global_obj.skills),
        interests=interests,
        interest_weights=weights,
        exclude_terms=exclude,
        keywords=keywords,
        query_hints=list(specialty_obj.query_hints),
        languages=list(specialty_obj.languages),
        topics=list(specialty_obj.topics),
        content_preferences=content_prefs,
        settings=dict(specialty_obj.settings or {}),
        search_queries=queries,
    )


def build_search_queries(
    *,
    interests: List[str],
    weights: dict,
    keywords: List[str],
    goal: str = "",
    query_hints: List[str] | None = None,
    exclude: List[str] | None = None,
    max_queries: int = 6,
) -> List[str]:
    """
    Lightweight query planner (no LLM required).

    Priority: specialty keywords/hints → weighted core interests → goal fragment.
    """
    exclude_set = {item.lower() for item in (exclude or []) if item}
    scored: list[tuple[float, str]] = []

    for hint in query_hints or []:
        if hint and hint.lower() not in exclude_set:
            scored.append((1.1, hint))
    for keyword in keywords:
        if keyword and keyword.lower() not in exclude_set:
            scored.append((1.0, keyword))
    for interest in interests:
        if not interest or interest.lower() in exclude_set:
            continue
        weight = float(weights.get(interest, 0.5))
        scored.append((0.4 + weight, interest))

    goal_text = str(goal or "").strip()
    if goal_text and goal_text.lower() not in exclude_set:
        # Use short goal fragment as last-resort query material.
        fragment = goal_text[:48]
        scored.append((0.35, fragment))

    scored.sort(key=lambda item: (-item[0], item[1].lower()))
    return _unique([text for _, text in scored])[: max(1, max_queries)]


def _unique(values: List[str]) -> List[str]:
    out: List[str] = []
    seen: set[str] = set()
    for value in values:
        text = str(value or "").strip()
        if not text:
            continue
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(text)
    return out
