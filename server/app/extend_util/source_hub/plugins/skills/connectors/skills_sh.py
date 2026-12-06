from __future__ import annotations

"""skills.sh connector — public search API (no OIDC required)."""

from typing import Any, Dict, List

import requests

from ..models import normalize_skill_hit

SEARCH_URL = "https://skills.sh/api/search"

# Seed queries to approximate a "hot" feed without authenticated leaderboard API.
TRENDING_SEEDS = [
    "react",
    "frontend",
    "testing",
    "pdf",
    "docs",
    "security",
    "typescript",
    "design",
    "cli",
    "agent",
]


def search(query: str, *, limit: int = 20, timeout: float = 20.0) -> Dict[str, Any]:
    q = str(query or "").strip()
    if len(q) < 2:
        return {"ok": False, "provider": "skills.sh", "items": [], "errors": ["query too short"]}
    try:
        resp = requests.get(
            SEARCH_URL,
            params={"q": q, "limit": min(max(int(limit or 20), 1), 100)},
            timeout=timeout,
        )
    except Exception as exc:
        return {"ok": False, "provider": "skills.sh", "items": [], "errors": [str(exc)]}

    if resp.status_code >= 400:
        return {
            "ok": False,
            "provider": "skills.sh",
            "items": [],
            "errors": [f"HTTP {resp.status_code}: {resp.text[:240]}"],
        }

    data = resp.json() if resp.content else {}
    raw_skills = data.get("skills") if isinstance(data, dict) else []
    items: List[Dict[str, Any]] = []
    for row in raw_skills or []:
        if not isinstance(row, dict):
            continue
        skill_id = str(row.get("skillId") or row.get("name") or "").strip()
        source = str(row.get("source") or "").strip()
        name = str(row.get("name") or skill_id).strip()
        page = ""
        if source and skill_id:
            page = f"https://skills.sh/{source}/{skill_id}"
        elif row.get("url"):
            page = str(row.get("url"))
        items.append(
            normalize_skill_hit(
                name=name,
                source=source,
                skill_id=skill_id,
                description=str(row.get("description") or ""),
                url=page,
                installs=int(row.get("installs") or 0),
                provider="skills.sh",
                install_cmd=f"npx skills add {source} --skill {skill_id}" if source and skill_id else "",
                extra={"raw_id": row.get("id"), "search_type": data.get("searchType")},
            )
        )
    return {
        "ok": True,
        "provider": "skills.sh",
        "items": items,
        "query": q,
        "count": len(items),
        "errors": [],
    }


def trending(*, limit: int = 24, per_seed: int = 6, timeout: float = 15.0) -> Dict[str, Any]:
    """Build a hot list by merging seed searches sorted by installs."""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    from ..models import merge_hits

    batches: List[List[Dict[str, Any]]] = []
    errors: List[str] = []
    seeds = TRENDING_SEEDS[:6]  # keep latency reasonable
    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = {pool.submit(search, seed, limit=per_seed, timeout=timeout): seed for seed in seeds}
        for fut in as_completed(futs):
            result = fut.result()
            if result.get("ok"):
                batches.append(list(result.get("items") or []))
            else:
                errors.extend(result.get("errors") or [])
    merged = merge_hits(batches)
    merged.sort(key=lambda x: int((x.get("extra") or {}).get("installs") or 0), reverse=True)
    return {
        "ok": bool(merged) or not errors,
        "provider": "skills.sh",
        "items": merged[: max(1, int(limit or 24))],
        "errors": errors[:5],
        "mode": "seed_merge",
    }
