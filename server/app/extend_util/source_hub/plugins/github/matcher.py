from __future__ import annotations

from typing import Any, Dict, Iterable, List, Sequence

from server.app.extend_util.source_hub.interest_profile.models import ResolvedSearchProfile


def rank_items(
    items: Sequence[Dict[str, Any]],
    profile: ResolvedSearchProfile,
    *,
    limit: int | None = None,
) -> List[Dict[str, Any]]:
    """
    Lightweight profile-match ranking.
    Does not port full Radar scoring; focuses on keyword overlap + stars/freshness.
    """
    ranked: List[Dict[str, Any]] = []
    for raw in items:
        if not isinstance(raw, dict):
            continue
        item = dict(raw)
        match = score_item(item, profile)
        item["match_score"] = match["score"]
        item["matched_terms"] = match["matched_terms"]
        item["match_reasons"] = match["reasons"]
        item["score_breakdown"] = match["breakdown"]
        # Drop hard excludes.
        if match.get("excluded"):
            continue
        ranked.append(item)

    ranked.sort(
        key=lambda row: (
            -float(row.get("match_score") or 0.0),
            -int((row.get("extra") or {}).get("stars") or 0),
        )
    )
    if limit is not None:
        return ranked[: max(0, int(limit))]
    return ranked


def score_item(item: Dict[str, Any], profile: ResolvedSearchProfile) -> Dict[str, Any]:
    text = _item_text(item)
    text_l = text.lower()
    exclude = [t.lower() for t in profile.exclude_terms if t]
    for term in exclude:
        if term and term in text_l:
            return {
                "score": 0.0,
                "matched_terms": [],
                "reasons": [f"excluded:{term}"],
                "breakdown": {"excluded": 1.0},
                "excluded": True,
            }

    matched: List[str] = []
    interest_score = 0.0
    for interest in profile.interests:
        if not interest:
            continue
        token = interest.lower()
        if token in text_l:
            weight = float(profile.interest_weights.get(interest, 0.55))
            interest_score += 0.35 + weight * 0.45
            matched.append(interest)

    keyword_score = 0.0
    for keyword in profile.keywords:
        if keyword and keyword.lower() in text_l:
            keyword_score += 0.25
            matched.append(keyword)

    skill_score = 0.0
    for skill in profile.skills:
        if skill and skill.lower() in text_l:
            skill_score += 0.12
            matched.append(skill)

    extra = item.get("extra") if isinstance(item.get("extra"), dict) else {}
    stars = float(extra.get("stars") or 0)
    star_score = min(stars / 5000.0, 1.0) * 0.25

    updated = str(extra.get("pushed_at") or extra.get("updated_at") or "")
    freshness = _freshness_score(updated) * 0.2

    score = min(interest_score + keyword_score + skill_score + star_score + freshness, 1.5)
    reasons: List[str] = []
    if matched:
        reasons.append("profile_term_match")
    if stars >= 100:
        reasons.append("popular_repo")
    if freshness >= 0.15:
        reasons.append("recently_active")
    if not reasons:
        reasons.append("weak_profile_match")

    return {
        "score": round(score, 4),
        "matched_terms": _unique(matched),
        "reasons": reasons,
        "breakdown": {
            "interest": round(interest_score, 4),
            "keyword": round(keyword_score, 4),
            "skill": round(skill_score, 4),
            "stars": round(star_score, 4),
            "freshness": round(freshness, 4),
        },
        "excluded": False,
    }


def _item_text(item: Dict[str, Any]) -> str:
    parts: List[str] = [
        str(item.get("title") or ""),
        str(item.get("summary") or ""),
    ]
    tags = item.get("tags") or []
    if isinstance(tags, list):
        parts.extend(str(t) for t in tags)
    extra = item.get("extra") if isinstance(item.get("extra"), dict) else {}
    parts.append(str(extra.get("full_name") or ""))
    parts.append(str(extra.get("language") or ""))
    topics = extra.get("topics") or []
    if isinstance(topics, list):
        parts.extend(str(t) for t in topics)
    return " ".join(parts)


def _freshness_score(iso_ts: str) -> float:
    if not iso_ts:
        return 0.2
    try:
        from datetime import datetime, timezone

        dt = datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        age_days = max((datetime.now(timezone.utc) - dt).days, 0)
    except Exception:
        return 0.2
    if age_days <= 14:
        return 1.0
    if age_days <= 60:
        return 0.75
    if age_days <= 180:
        return 0.45
    if age_days <= 365:
        return 0.25
    return 0.1


def _unique(values: Iterable[str]) -> List[str]:
    out: List[str] = []
    seen: set[str] = set()
    for value in values:
        key = value.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(value)
    return out
