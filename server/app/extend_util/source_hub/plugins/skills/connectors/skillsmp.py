from __future__ import annotations

"""SkillsMP connector — GitHub SKILL.md aggregator."""

import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import requests

from ..models import normalize_skill_hit

BASE = "https://skillsmp.com/api/v1"


def _headers() -> Dict[str, str]:
    headers = {"Accept": "application/json"}
    key = str(os.getenv("SKILLSMP_API_KEY") or "").strip()
    if key:
        headers["Authorization"] = f"Bearer {key}"
    return headers


def _fmt_updated(value: Any) -> str:
    try:
        ts = int(value)
        return datetime.fromtimestamp(ts, tz=timezone.utc).replace(microsecond=0).isoformat()
    except Exception:
        return str(value or "")


def search(
    query: str,
    *,
    limit: int = 20,
    sort_by: str = "stars",
    page: int = 1,
    timeout: float = 20.0,
) -> Dict[str, Any]:
    q = str(query or "").strip()
    if len(q) < 2:
        return {"ok": False, "provider": "skillsmp", "items": [], "errors": ["query too short"]}
    try:
        resp = requests.get(
            f"{BASE}/skills/search",
            headers=_headers(),
            params={
                "q": q,
                "limit": min(max(int(limit or 20), 1), 50),
                "page": max(int(page or 1), 1),
                "sortBy": sort_by if sort_by in {"stars", "recent"} else "stars",
            },
            timeout=timeout,
        )
    except Exception as exc:
        return {"ok": False, "provider": "skillsmp", "items": [], "errors": [str(exc)]}

    if resp.status_code == 401:
        return {
            "ok": False,
            "provider": "skillsmp",
            "items": [],
            "errors": ["SkillsMP auth required or invalid SKILLSMP_API_KEY"],
        }
    if resp.status_code == 429:
        return {"ok": False, "provider": "skillsmp", "items": [], "errors": ["SkillsMP rate limited"]}
    if resp.status_code >= 400:
        return {
            "ok": False,
            "provider": "skillsmp",
            "items": [],
            "errors": [f"HTTP {resp.status_code}: {resp.text[:240]}"],
        }

    payload = resp.json() if resp.content else {}
    data = payload.get("data") if isinstance(payload, dict) else {}
    raw_skills = (data or {}).get("skills") if isinstance(data, dict) else []
    items: List[Dict[str, Any]] = []
    for row in raw_skills or []:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or "").strip()
        github_url = str(row.get("githubUrl") or "").strip()
        skill_url = str(row.get("skillUrl") or "").strip()
        author = str(row.get("author") or "").strip()
        # Derive source-ish id from github path when possible.
        source = author
        skill_id = name
        items.append(
            normalize_skill_hit(
                name=name,
                source=source,
                skill_id=skill_id,
                description=str(row.get("description") or ""),
                url=skill_url or github_url,
                github_url=github_url,
                stars=int(row.get("stars") or 0),
                updated_at=_fmt_updated(row.get("updatedAt")),
                provider="skillsmp",
                author=author,
                extra={"skillsmp_id": row.get("id"), "content_language": row.get("contentLanguage")},
            )
        )
    return {
        "ok": True,
        "provider": "skillsmp",
        "items": items,
        "query": q,
        "count": len(items),
        "errors": [],
        "auth": "key" if os.getenv("SKILLSMP_API_KEY") else "anonymous",
    }


def list_recent(*, query: str = "skill", limit: int = 20, timeout: float = 20.0) -> Dict[str, Any]:
    return search(query or "skill", limit=limit, sort_by="recent", timeout=timeout)
