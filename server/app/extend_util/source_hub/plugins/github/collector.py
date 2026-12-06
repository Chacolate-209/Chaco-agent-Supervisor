from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import requests


def search_repositories(
    query: str,
    *,
    limit: int = 20,
    sort: str = "stars",
    order: str = "desc",
    token: str | None = None,
    language: str = "",
    min_stars: int = 0,
    timeout: float = 20.0,
) -> Dict[str, Any]:
    """
    Lightweight GitHub repository search.
    Adapted from AI Product Radar github collector; intentionally simpler.
    """
    q = _build_query(query, language=language, min_stars=min_stars)
    headers = {"Accept": "application/vnd.github+json"}
    auth_token = token if token is not None else os.getenv("GITHUB_TOKEN", "").strip()
    if auth_token:
        headers["Authorization"] = f"Bearer {auth_token}"

    fetched_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    try:
        response = requests.get(
            "https://api.github.com/search/repositories",
            headers=headers,
            params={
                "q": q,
                "sort": sort or "stars",
                "order": order or "desc",
                "per_page": min(max(int(limit or 20), 1), 50),
            },
            timeout=timeout,
        )
    except Exception as exc:
        return {
            "ok": False,
            "status": "failed",
            "query": q,
            "items": [],
            "warnings": [],
            "errors": [str(exc)],
            "fetched_at": fetched_at,
            "auth_mode": "token" if auth_token else "optional_token",
        }

    if response.status_code == 403:
        return {
            "ok": False,
            "status": "failed",
            "query": q,
            "items": [],
            "warnings": ["GitHub rate limit or access denied; set GITHUB_TOKEN to increase quota"],
            "errors": [response.text[:300]],
            "fetched_at": fetched_at,
            "auth_mode": "token" if auth_token else "optional_token",
            "rate_limit": _rate_limit(response),
        }

    if response.status_code >= 400:
        return {
            "ok": False,
            "status": "failed",
            "query": q,
            "items": [],
            "warnings": [],
            "errors": [f"HTTP {response.status_code}: {response.text[:300]}"],
            "fetched_at": fetched_at,
            "auth_mode": "token" if auth_token else "optional_token",
            "rate_limit": _rate_limit(response),
        }

    payload = response.json() if response.content else {}
    items: List[Dict[str, Any]] = []
    for repo in (payload.get("items") or [])[:limit]:
        if not isinstance(repo, dict):
            continue
        items.append(normalize_repo(repo, fetched_at=fetched_at, query=q))

    return {
        "ok": True,
        "status": "success",
        "query": q,
        "items": items,
        "warnings": [],
        "errors": [],
        "fetched_at": fetched_at,
        "auth_mode": "token" if auth_token else "optional_token",
        "rate_limit": _rate_limit(response),
        "total_count": int(payload.get("total_count") or len(items)),
    }


def normalize_repo(repo: Dict[str, Any], *, fetched_at: str = "", query: str = "") -> Dict[str, Any]:
    owner = repo.get("owner") if isinstance(repo.get("owner"), dict) else {}
    license_obj = repo.get("license") if isinstance(repo.get("license"), dict) else {}
    full_name = str(repo.get("full_name") or repo.get("name") or "unknown").strip()
    topics = [str(t) for t in (repo.get("topics") or []) if t]
    language = str(repo.get("language") or "").strip()
    tags = list(topics)
    if language:
        tags.append(language)
    return {
        "item_id": f"github:{full_name}",
        "channel": "github",
        "media_type": "repo",
        "title": full_name,
        "url": str(repo.get("html_url") or ""),
        "summary": str(repo.get("description") or ""),
        "source": "github",
        "tags": tags,
        "published_at": str(repo.get("created_at") or ""),
        "fetched_at": fetched_at,
        "extra": {
            "full_name": full_name,
            "name": str(repo.get("name") or ""),
            "owner": str(owner.get("login") or ""),
            "stars": int(repo.get("stargazers_count") or 0),
            "forks": int(repo.get("forks_count") or 0),
            "open_issues": int(repo.get("open_issues_count") or 0),
            "watchers": int(repo.get("watchers_count") or 0),
            "language": language,
            "topics": topics,
            "license": str(license_obj.get("spdx_id") or license_obj.get("key") or ""),
            "homepage": str(repo.get("homepage") or ""),
            "default_branch": str(repo.get("default_branch") or ""),
            "pushed_at": str(repo.get("pushed_at") or ""),
            "updated_at": str(repo.get("updated_at") or ""),
            "archived": bool(repo.get("archived")),
            "fork": bool(repo.get("fork")),
            "search_query": query,
        },
    }


def _build_query(query: str, *, language: str = "", min_stars: int = 0) -> str:
    parts = [str(query or "").strip()]
    language = str(language or "").strip()
    if language:
        parts.append(f"language:{language}")
    if min_stars and int(min_stars) > 0:
        parts.append(f"stars:>={int(min_stars)}")
    return " ".join(part for part in parts if part)


def _rate_limit(response: requests.Response) -> Dict[str, Optional[str]]:
    return {
        "limit": response.headers.get("X-RateLimit-Limit"),
        "remaining": response.headers.get("X-RateLimit-Remaining"),
        "reset": response.headers.get("X-RateLimit-Reset"),
    }
