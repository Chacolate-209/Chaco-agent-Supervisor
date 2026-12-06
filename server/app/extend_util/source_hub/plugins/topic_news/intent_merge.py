from __future__ import annotations

"""
Merge Source Hub global interest portrait into TopicProfile for collection.

Global portrait = who the user is / long-term goals.
TopicProfile = monitoring task (still primary for KB isolation).
"""

from typing import Any, Dict, List, Optional, Tuple

from .models import TopicProfile
from .source_packs import resolve_source_policy


def apply_global_interest_to_profile(
    profile: TopicProfile,
    *,
    channel_id: str = "topic_news",
    max_extra_keywords: int = 12,
    max_queries: int = 8,
    resolved: Any | None = None,
) -> Tuple[TopicProfile, Dict[str, Any]]:
    """
    Enrich a TopicProfile in-place for one collect run.

    Returns (profile, meta) where meta describes what was merged.
    """
    meta: Dict[str, Any] = {
        "merged": False,
        "goal": "",
        "added_keywords": [],
        "added_excluded": [],
        "search_queries": [],
        "interests": [],
    }
    try:
        from server.app.extend_util.source_hub.interest_profile import (
            interest_profile_store,
            resolve_search_profile,
        )
    except Exception as exc:
        meta["error"] = f"interest_profile_unavailable:{exc}"
        return profile, meta

    interest_profile_store.ensure_defaults()
    resolved_obj = resolved or resolve_search_profile(channel_id, max_queries=max_queries)
    meta["goal"] = str(getattr(resolved_obj, "goal", "") or "")
    meta["interests"] = list(getattr(resolved_obj, "interests", None) or [])
    meta["search_queries"] = list(getattr(resolved_obj, "search_queries", None) or [])

    added_kw = _merge_unique_list(
        profile.keywords,
        [
            *list(getattr(resolved_obj, "keywords", None) or []),
            *list(getattr(resolved_obj, "query_hints", None) or []),
            *list(getattr(resolved_obj, "topics", None) or []),
            *list(getattr(resolved_obj, "interests", None) or []),
        ],
        limit=max(len(profile.keywords or []), max_extra_keywords + len(profile.keywords or [])),
    )
    meta["added_keywords"] = [k for k in added_kw if k not in set(profile.keywords or [])]
    if meta["added_keywords"]:
        profile.keywords = added_kw
        meta["merged"] = True

    # Goal fragment as a soft target topic when profile has few topics.
    goal = meta["goal"].strip()
    if goal and len(profile.target_topics or []) < 4:
        topics = _merge_unique_list(profile.target_topics, [goal[:80]], limit=8)
        if topics != list(profile.target_topics or []):
            profile.target_topics = topics
            meta["merged"] = True

    exclude = list(getattr(resolved_obj, "exclude_terms", None) or [])
    if exclude:
        merged_ex = _merge_unique_list(profile.excluded_terms, exclude, limit=80)
        added_ex = [x for x in merged_ex if x not in set(profile.excluded_terms or [])]
        if added_ex:
            profile.excluded_terms = merged_ex
            meta["added_excluded"] = added_ex
            meta["merged"] = True

    langs = list(getattr(resolved_obj, "languages", None) or [])
    if langs and not profile.languages:
        profile.languages = langs[:4]
        meta["merged"] = True

    # Inject planned queries into source_policy for Google News / connectors.
    queries = [str(q).strip() for q in (meta["search_queries"] or []) if str(q).strip()]
    if queries:
        policy = dict(profile.source_policy or {})
        existing = policy.get("google_news_queries")
        existing_list = [str(x).strip() for x in existing] if isinstance(existing, list) else []
        merged_q = _merge_unique_list(existing_list, queries, limit=max_queries)
        if merged_q != existing_list:
            policy["google_news_queries"] = merged_q
            # Remember intent metadata for ranker / debug without changing pack structure.
            policy.setdefault("intent_meta", {})
            if isinstance(policy["intent_meta"], dict):
                policy["intent_meta"].update(
                    {
                        "goal": meta["goal"],
                        "interests": meta["interests"][:12],
                        "search_queries": merged_q,
                    }
                )
            profile.source_policy = policy
            meta["search_queries"] = merged_q
            meta["merged"] = True

    return profile, meta


def seed_generate_request_from_global(
    request_payload: Dict[str, Any] | None = None,
    *,
    channel_id: str = "topic_news",
) -> Dict[str, Any]:
    """
    Enrich profile-generate request with global portrait when fields are sparse.
    """
    data = dict(request_payload or {})
    try:
        from server.app.extend_util.source_hub.interest_profile import (
            interest_profile_store,
            resolve_search_profile,
        )
    except Exception:
        return data

    interest_profile_store.ensure_defaults()
    global_p = interest_profile_store.get_global()
    resolved = resolve_search_profile(channel_id, max_queries=8)

    if not str(data.get("topic") or data.get("name") or data.get("description") or "").strip():
        topic = global_p.goal or (global_p.core_interests[0] if global_p.core_interests else "")
        if topic:
            data.setdefault("topic", topic)
            data.setdefault("description", global_p.goal or topic)

    if not data.get("target_topics"):
        topics = list(global_p.core_interests or global_p.interests or [])
        if global_p.goal:
            topics = [global_p.goal] + topics
        if topics:
            data["target_topics"] = topics[:6]

    if not data.get("keywords"):
        kws = list(resolved.keywords or []) + list(resolved.interests or [])
        if kws:
            data["keywords"] = _unique(kws)[:16]

    if not data.get("excluded_terms") and not data.get("exclude_terms"):
        if global_p.exclude_topics:
            data["excluded_terms"] = list(global_p.exclude_topics)

    # Always attach portrait for LLM context.
    data.setdefault(
        "user_portrait",
        {
            "goal": global_p.goal,
            "skills": list(global_p.skills),
            "interests": global_p.all_interest_terms(),
            "interest_weights": dict(global_p.interest_weights),
            "exclude_topics": list(global_p.exclude_topics),
            "level": global_p.level,
            "search_queries": list(resolved.search_queries),
        },
    )
    return data


def intent_terms_for_ranking(profile: TopicProfile) -> Dict[str, Any]:
    """Collect weighted terms used by the personalization ranker."""
    policy = resolve_source_policy(profile.source_policy)
    intent_meta = {}
    raw_policy = dict(profile.source_policy or {})
    if isinstance(raw_policy.get("intent_meta"), dict):
        intent_meta = dict(raw_policy["intent_meta"])

    goal = str(intent_meta.get("goal") or "").strip()
    interests = [str(x).strip() for x in (intent_meta.get("interests") or []) if str(x).strip()]
    queries = [str(x).strip() for x in (intent_meta.get("search_queries") or policy.get("google_news_queries") or []) if str(x).strip()]

    # Fallback: live global portrait if run had no merge meta.
    if not goal and not interests:
        try:
            from server.app.extend_util.source_hub.interest_profile import (
                interest_profile_store,
                resolve_search_profile,
            )

            interest_profile_store.ensure_defaults()
            resolved = resolve_search_profile("topic_news", max_queries=8)
            goal = str(resolved.goal or "").strip()
            interests = list(resolved.interests or [])
            queries = list(resolved.search_queries or queries)
            weights = dict(resolved.interest_weights or {})
        except Exception:
            weights = {}
    else:
        weights = {}
        try:
            from server.app.extend_util.source_hub.interest_profile import interest_profile_store

            weights = dict(interest_profile_store.get_global().interest_weights or {})
        except Exception:
            weights = {}

    keywords = list(profile.keywords or [])
    topics = list(profile.monitoring_terms())
    entities: List[str] = []
    for item in profile.entities or []:
        if isinstance(item, dict):
            name = str(item.get("name") or item.get("canonical_name") or "").strip()
            if name:
                entities.append(name)
            for alias in item.get("aliases") or []:
                text = str(alias or "").strip()
                if text:
                    entities.append(text)
        else:
            text = str(item or "").strip()
            if text:
                entities.append(text)
    for key, value in (profile.alias_map or {}).items():
        if str(key or "").strip():
            entities.append(str(key).strip())
        if isinstance(value, list):
            entities.extend(str(v).strip() for v in value if str(v).strip())
        elif str(value or "").strip():
            entities.append(str(value).strip())

    return {
        "goal": goal,
        "interests": _unique(interests),
        "interest_weights": weights,
        "keywords": _unique(keywords),
        "topics": _unique(topics),
        "entities": _unique(entities),
        "queries": _unique(queries),
        "excluded": _unique(list(profile.excluded_terms or [])),
    }


def _merge_unique_list(base: Optional[List[str]], extra: List[str], *, limit: int) -> List[str]:
    out: List[str] = []
    seen: set[str] = set()
    for item in list(base or []) + list(extra or []):
        text = str(item or "").strip()
        if not text:
            continue
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(text)
        if len(out) >= max(1, limit):
            break
    return out


def _unique(values: List[str]) -> List[str]:
    out: List[str] = []
    seen: set[str] = set()
    for item in values:
        text = str(item or "").strip()
        if not text:
            continue
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(text)
    return out
