"""Build Selection Brief for schedulers (local work selection only)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Set

from .store import list_entries


def _capability_lines(entry: Dict[str, Any], *, limit: int = 15) -> List[Dict[str, str]]:
    lines: List[Dict[str, str]] = []
    for item in entry.get("capabilities") or []:
        if not isinstance(item, dict):
            continue
        if item.get("enabled") is False:
            continue
        description = str(item.get("description") or "").strip()
        if not description:
            # No description → do not enter model brief.
            continue
        lines.append(
            {
                "id": str(item.get("id") or "").strip(),
                "name": str(item.get("name") or item.get("id") or "").strip(),
                "description": description[:200],
            }
        )
        if len(lines) >= limit:
            break
    return lines


def entry_selectable(entry: Dict[str, Any], *, allow_draft_named: bool = False) -> bool:
    """Gate for automatic selection (stricter than listing)."""
    if not entry.get("enabled", True):
        return False
    status = str(entry.get("draft_status") or "draft").strip().lower()
    if status == "rejected":
        return False
    if status != "confirmed" and not allow_draft_named:
        return False
    suitable = str(entry.get("suitable_for") or "").strip()
    if not suitable:
        return False
    # Prefer at least one described capability OR a reasonably long suitable_for.
    caps = _capability_lines(entry, limit=1)
    if not caps and len(suitable) < 12:
        return False
    return True


def build_selection_brief(
    *,
    kinds: Optional[List[str]] = None,
    selection_groups: Optional[List[str]] = None,
    include_draft: bool = False,
    max_items: int = 50,
) -> Dict[str, Any]:
    """Return brief list for model/scheduler consumption.

    Never includes command templates or env secrets.
    """
    kind_filter: Optional[Set[str]] = set(kinds) if kinds else None
    group_filter: Optional[Set[str]] = set(selection_groups) if selection_groups else None

    items: List[Dict[str, Any]] = []
    skipped: List[Dict[str, str]] = []

    for entry in list_entries():
        kind = str(entry.get("kind") or "")
        if kind_filter is not None and kind not in kind_filter:
            continue
        group = str(entry.get("selection_group") or "default")
        if group_filter is not None and group not in group_filter:
            continue

        if not entry.get("enabled", True):
            skipped.append({"id": entry.get("id", ""), "reason": "disabled"})
            continue
        status = str(entry.get("draft_status") or "draft")
        if status != "confirmed" and not include_draft:
            skipped.append({"id": entry.get("id", ""), "reason": f"draft_status={status}"})
            continue
        suitable = str(entry.get("suitable_for") or "").strip()
        if not suitable:
            skipped.append({"id": entry.get("id", ""), "reason": "missing suitable_for"})
            continue

        caps = _capability_lines(entry)
        if not caps and len(suitable) < 12 and status != "confirmed":
            skipped.append({"id": entry.get("id", ""), "reason": "weak_profile"})
            continue

        items.append(
            {
                "id": entry.get("id"),
                "kind": kind,
                "title": entry.get("title"),
                "suitable_for": suitable[:500],
                "not_suitable_for": str(entry.get("not_suitable_for") or "")[:300],
                "capabilities": caps,
                "selection_group": group,
                "preference_rank": int(entry.get("preference_rank") or 100),
                "risk_level": entry.get("risk_level") or "unknown",
                "requires_confirmation": bool(entry.get("requires_confirmation")),
                "tags": list(entry.get("tags") or [])[:12],
                "draft_status": status,
                "ref": {
                    "backend": (entry.get("ref") or {}).get("backend"),
                    "target": (entry.get("ref") or {}).get("target"),
                    "resource_id": (entry.get("ref") or {}).get("resource_id"),
                },
                "selectable": entry_selectable(entry, allow_draft_named=include_draft),
            }
        )

    items.sort(
        key=lambda item: (
            str(item.get("selection_group") or ""),
            int(item.get("preference_rank") or 100),
            str(item.get("id") or ""),
        )
    )
    if max_items > 0:
        items = items[:max_items]

    return {
        "items": items,
        "skipped_count": len(skipped),
        "skipped_sample": skipped[:20],
        "policy": {
            "scope": "local_work_profiles_only",
            "excludes": ["remote_workers", "role_agents"],
            "does_not_replace": [
                "multi-agent tools catalog / enabled switches",
                "MCP install registry",
                "skill package storage",
                "external_agents command templates",
            ],
        },
    }
