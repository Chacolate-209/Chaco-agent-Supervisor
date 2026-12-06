from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


CHANNEL = "skills"


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def normalize_skill_hit(
    *,
    name: str,
    source: str = "",
    skill_id: str = "",
    description: str = "",
    url: str = "",
    github_url: str = "",
    install_cmd: str = "",
    installs: int = 0,
    stars: int = 0,
    updated_at: str = "",
    provider: str = "",
    author: str = "",
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Normalize an external skill into a Source Hub materials-shaped item."""
    slug = str(skill_id or name or "").strip()
    src = str(source or "").strip()
    dedupe = f"{src}/{slug}".strip("/").lower() if src else slug.lower()
    item_id = f"skills:{dedupe or slug or name}"
    title = str(name or slug or "skill").strip()
    page_url = str(url or github_url or "").strip()
    cmd = str(install_cmd or "").strip()
    if not cmd and src and slug:
        # skills.sh style: owner/repo@skill
        if "/" in src:
            cmd = f"npx skills add {src} --skill {slug}"
        else:
            cmd = f"npx skills add {src}/{slug}"

    payload = {
        "skill_id": slug,
        "source": src,
        "provider": provider,
        "author": author,
        "installs": int(installs or 0),
        "stars": int(stars or 0),
        "updated_at": updated_at,
        "github_url": github_url,
        "install_cmd": cmd,
        "dedupe_key": dedupe,
    }
    if isinstance(extra, dict):
        payload.update(extra)

    return {
        "item_id": item_id,
        "channel": CHANNEL,
        "media_type": "skill",
        "title": title,
        "url": page_url,
        "summary": str(description or "").strip(),
        "source": provider or src or "skills",
        "tags": [t for t in [provider, author, "skill"] if t],
        "match_score": 0.0,
        "extra": payload,
        "payload": payload,
        "fetched_at": _now_iso(),
    }


def merge_hits(batches: List[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """Dedupe by extra.dedupe_key / item_id, keeping richer metadata."""
    by_key: Dict[str, Dict[str, Any]] = {}
    for batch in batches or []:
        for raw in batch or []:
            if not isinstance(raw, dict):
                continue
            extra = raw.get("extra") if isinstance(raw.get("extra"), dict) else {}
            key = str(extra.get("dedupe_key") or raw.get("item_id") or "").strip().lower()
            if not key:
                continue
            prev = by_key.get(key)
            if prev is None:
                by_key[key] = raw
                continue
            prev_ex = prev.get("extra") if isinstance(prev.get("extra"), dict) else {}
            # Prefer higher installs/stars; fill missing urls/desc.
            if int(extra.get("installs") or 0) > int(prev_ex.get("installs") or 0):
                prev_ex["installs"] = int(extra.get("installs") or 0)
            if int(extra.get("stars") or 0) > int(prev_ex.get("stars") or 0):
                prev_ex["stars"] = int(extra.get("stars") or 0)
            for field in ("github_url", "install_cmd", "provider", "author", "updated_at"):
                if not prev_ex.get(field) and extra.get(field):
                    prev_ex[field] = extra[field]
            if not prev.get("summary") and raw.get("summary"):
                prev["summary"] = raw.get("summary")
            if not prev.get("url") and raw.get("url"):
                prev["url"] = raw.get("url")
            # Keep multiple providers noted
            providers = set()
            for bag in (prev_ex, extra):
                p = str(bag.get("provider") or "").strip()
                if p:
                    providers.add(p)
            if providers:
                prev_ex["providers"] = sorted(providers)
            prev["extra"] = prev_ex
            prev["payload"] = dict(prev_ex)
            by_key[key] = prev
    return list(by_key.values())
