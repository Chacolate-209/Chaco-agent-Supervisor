from __future__ import annotations

"""Popularity / recency / query-hit ranking — no interest profile."""

from datetime import datetime, timezone
from typing import Any, Dict, List, Sequence

PROVIDER_WEIGHT = {
    "skills.sh": 1.15,
    "skillsmp": 1.0,
    "github_curated": 1.08,
}


def _parse_ts(value: str) -> float:
    text = str(value or "").strip()
    if not text:
        return 0.0
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except Exception:
        return 0.0


def _query_hit(item: Dict[str, Any], queries: Sequence[str]) -> float:
    if not queries:
        return 0.0
    blob = " ".join(
        [
            str(item.get("title") or ""),
            str(item.get("summary") or ""),
            str((item.get("extra") or {}).get("source") or ""),
            str((item.get("extra") or {}).get("skill_id") or ""),
        ]
    ).lower()
    hits = 0
    for q in queries:
        token = str(q or "").strip().lower()
        if token and token in blob:
            hits += 1
    return min(1.0, hits / max(1, len(queries)))


def score_item(item: Dict[str, Any], *, queries: Sequence[str] = ()) -> float:
    extra = item.get("extra") if isinstance(item.get("extra"), dict) else {}
    installs = float(extra.get("installs") or 0)
    stars = float(extra.get("stars") or 0)
    provider = str(extra.get("provider") or item.get("source") or "")
    # log-ish compress
    pop = 0.0
    if installs > 0:
        pop += min(40.0, (installs ** 0.35) * 1.2)
    if stars > 0:
        pop += min(25.0, (stars ** 0.3) * 1.1)
    recency = 0.0
    ts = _parse_ts(str(extra.get("updated_at") or ""))
    if ts:
        age_days = max(0.0, (datetime.now(timezone.utc).timestamp() - ts) / 86400.0)
        recency = max(0.0, 12.0 - min(age_days, 365.0) / 30.0)
    hit = _query_hit(item, queries) * 18.0
    weight = PROVIDER_WEIGHT.get(provider, 1.0)
    # curated baseline bump when no popularity signal
    if provider == "github_curated" and installs <= 0 and stars <= 0:
        pop += 8.0
    return (pop + recency + hit) * weight


def rank_items(
    items: Sequence[Dict[str, Any]],
    *,
    queries: Sequence[str] = (),
    limit: int = 30,
) -> List[Dict[str, Any]]:
    ranked: List[Dict[str, Any]] = []
    for raw in items or []:
        if not isinstance(raw, dict):
            continue
        row = dict(raw)
        score = score_item(row, queries=queries)
        row["match_score"] = round(score, 3)
        reasons = []
        extra = row.get("extra") if isinstance(row.get("extra"), dict) else {}
        if int(extra.get("installs") or 0) > 0:
            reasons.append(f"installs {int(extra.get('installs') or 0)}")
        if int(extra.get("stars") or 0) > 0:
            reasons.append(f"stars {int(extra.get('stars') or 0)}")
        if extra.get("provider"):
            reasons.append(str(extra.get("provider")))
        row["reasons"] = reasons
        ranked.append(row)
    ranked.sort(key=lambda x: float(x.get("match_score") or 0), reverse=True)
    return ranked[: max(1, int(limit or 30))]
