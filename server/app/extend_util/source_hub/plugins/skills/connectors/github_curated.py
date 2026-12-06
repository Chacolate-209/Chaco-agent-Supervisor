from __future__ import annotations

"""Curated GitHub skill repos as offline-capable fallback / official references."""

import os
from typing import Any, Dict, List, Tuple

import requests

from ..models import normalize_skill_hit

# (owner/repo, path_to_skills_dir, label)
CURATED_REPOS: List[Tuple[str, str, str]] = [
    ("anthropics/skills", "skills", "Anthropic official"),
    ("vercel-labs/agent-skills", "skills", "Vercel agent-skills"),
]


def _headers() -> Dict[str, str]:
    headers = {"Accept": "application/vnd.github+json"}
    token = str(os.getenv("GITHUB_TOKEN") or "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def list_curated(*, timeout: float = 20.0) -> Dict[str, Any]:
    items: List[Dict[str, Any]] = []
    errors: List[str] = []
    for repo, path, label in CURATED_REPOS:
        url = f"https://api.github.com/repos/{repo}/contents/{path}"
        try:
            resp = requests.get(url, headers=_headers(), timeout=timeout)
        except Exception as exc:
            errors.append(f"{repo}: {exc}")
            continue
        if resp.status_code >= 400:
            errors.append(f"{repo}: HTTP {resp.status_code}")
            continue
        rows = resp.json() if resp.content else []
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            if row.get("type") != "dir":
                continue
            name = str(row.get("name") or "").strip()
            if not name or name.startswith("."):
                continue
            html_url = str(row.get("html_url") or f"https://github.com/{repo}/tree/main/{path}/{name}")
            items.append(
                normalize_skill_hit(
                    name=name,
                    source=repo,
                    skill_id=name,
                    description=f"{label} · {repo}",
                    url=html_url,
                    github_url=html_url,
                    provider="github_curated",
                    author=repo.split("/")[0],
                    install_cmd=f"npx skills add {repo} --skill {name}",
                    extra={"label": label, "path": f"{path}/{name}"},
                )
            )
    return {
        "ok": bool(items) or not errors,
        "provider": "github_curated",
        "items": items,
        "errors": errors[:6],
        "count": len(items),
    }


def search_curated(query: str, *, limit: int = 20) -> Dict[str, Any]:
    base = list_curated()
    q = str(query or "").strip().lower()
    items = list(base.get("items") or [])
    if q:
        items = [
            it
            for it in items
            if q in str(it.get("title") or "").lower()
            or q in str(it.get("summary") or "").lower()
            or q in str((it.get("extra") or {}).get("source") or "").lower()
        ]
    return {
        "ok": bool(base.get("ok")),
        "provider": "github_curated",
        "items": items[: max(1, int(limit or 20))],
        "errors": list(base.get("errors") or []),
        "query": query,
    }
