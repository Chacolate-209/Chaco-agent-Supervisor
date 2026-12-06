from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from server.app.core_tool.core.global_params import CAPABILITIES_PATH, DATA_PATH

# Local work-profile storage only.
_REGISTRY_ROOT = Path(CAPABILITIES_PATH).resolve() / "work_profiles"
_ENTRIES_DIR = _REGISTRY_ROOT / "entries"

# Kinds allowed in this local registry.
ALLOWED_KINDS = frozenset(
    {
        "cli_agent",
        "mcp_server",
        "toolkit_skill",
        "toolkit_runtime",
    }
)

USER_EDITABLE_FIELDS = frozenset(
    {
        "title",
        "suitable_for",
        "not_suitable_for",
        "strengths",
        "limits",
        "tags",
        "selection_group",
        "preference_rank",
        "risk_level",
        "requires_confirmation",
        "enabled",
        "draft_status",
        "capabilities",
    }
)


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _safe_id(value: str) -> str:
    text = str(value or "").strip()
    text = re.sub(r"[^a-zA-Z0-9._-]+", "-", text).strip("-._")
    return text or "unknown"


def ensure_dirs() -> None:
    _ENTRIES_DIR.mkdir(parents=True, exist_ok=True)


def entries_dir() -> Path:
    ensure_dirs()
    return _ENTRIES_DIR


def entry_path(entry_id: str) -> Path:
    return entries_dir() / f"{_safe_id(entry_id)}.json"


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def normalize_capability_item(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    cap_id = str(raw.get("id") or raw.get("skill_id") or raw.get("name") or "").strip()
    if not cap_id:
        return None
    name = str(raw.get("name") or raw.get("title") or cap_id).strip()
    description = str(raw.get("description") or raw.get("summary") or "").strip()
    return {
        "id": cap_id[:120],
        "name": name[:120],
        "description": description[:500],
        "source": str(raw.get("source") or "manual").strip()[:40] or "manual",
        "enabled": bool(raw.get("enabled", True)),
        "source_ref": str(raw.get("source_ref") or "").strip()[:500],
    }


def normalize_entry(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    entry_id = str(raw.get("id") or "").strip()
    kind = str(raw.get("kind") or "").strip()
    if not entry_id or kind not in ALLOWED_KINDS:
        return None

    caps: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw.get("capabilities") or []:
        cap = normalize_capability_item(item)
        if not cap:
            continue
        key = cap["id"].lower()
        if key in seen:
            continue
        seen.add(key)
        caps.append(cap)

    tags = []
    for tag in raw.get("tags") or []:
        text = str(tag or "").strip()
        if text and text not in tags:
            tags.append(text[:40])

    try:
        preference_rank = int(raw.get("preference_rank") or 100)
    except Exception:
        preference_rank = 100

    ref = raw.get("ref") if isinstance(raw.get("ref"), dict) else {}
    draft_status = str(raw.get("draft_status") or "draft").strip().lower()
    if draft_status not in {"draft", "confirmed", "rejected"}:
        draft_status = "draft"

    user_edited = []
    for field in raw.get("user_edited_fields") or []:
        name = str(field or "").strip()
        if name and name not in user_edited:
            user_edited.append(name)

    return {
        "id": entry_id[:160],
        "kind": kind,
        "title": str(raw.get("title") or entry_id).strip()[:120],
        "enabled": bool(raw.get("enabled", True)),
        "ref": {
            "backend": str(ref.get("backend") or "").strip()[:80],
            "target": str(ref.get("target") or "").strip()[:120],
            "resource_id": str(ref.get("resource_id") or "").strip()[:160],
        },
        "suitable_for": str(raw.get("suitable_for") or "").strip()[:1000],
        "not_suitable_for": str(raw.get("not_suitable_for") or "").strip()[:1000],
        "strengths": str(raw.get("strengths") or "").strip()[:500],
        "limits": str(raw.get("limits") or "").strip()[:500],
        "tags": tags[:20],
        "selection_group": str(raw.get("selection_group") or "default").strip()[:80] or "default",
        "preference_rank": preference_rank,
        "risk_level": str(raw.get("risk_level") or "unknown").strip()[:40] or "unknown",
        "requires_confirmation": bool(raw.get("requires_confirmation", False)),
        "capabilities": caps[:50],
        "draft_status": draft_status,
        "user_edited_fields": user_edited[:40],
        "last_scanned_at": str(raw.get("last_scanned_at") or "").strip(),
        "updated_at": str(raw.get("updated_at") or "").strip(),
        "created_at": str(raw.get("created_at") or "").strip(),
        "notes": str(raw.get("notes") or "").strip()[:500],
    }


def list_entries() -> List[Dict[str, Any]]:
    ensure_dirs()
    items: List[Dict[str, Any]] = []
    for path in sorted(_ENTRIES_DIR.glob("*.json")):
        raw = _read_json(path, None)
        entry = normalize_entry(raw)
        if entry:
            items.append(entry)
    items.sort(key=lambda item: (str(item.get("selection_group") or ""), int(item.get("preference_rank") or 100), str(item.get("id") or "")))
    return items


def get_entry(entry_id: str) -> Optional[Dict[str, Any]]:
    path = entry_path(entry_id)
    if not path.exists():
        # Try direct id match across files
        for item in list_entries():
            if item.get("id") == entry_id:
                return item
        return None
    return normalize_entry(_read_json(path, None))


def save_entry(entry: Dict[str, Any]) -> Dict[str, Any]:
    normalized = normalize_entry(entry)
    if not normalized:
        raise ValueError("invalid capability entry")
    now = utc_now()
    if not normalized.get("created_at"):
        existing = get_entry(normalized["id"])
        normalized["created_at"] = str((existing or {}).get("created_at") or now)
    normalized["updated_at"] = now
    _write_json(entry_path(normalized["id"]), normalized)
    return normalized


def delete_entry(entry_id: str) -> bool:
    path = entry_path(entry_id)
    if path.exists():
        path.unlink()
        return True
    return False


def registry_root() -> Path:
    ensure_dirs()
    return _REGISTRY_ROOT


def data_path_hint() -> str:
    return str(Path(DATA_PATH).resolve())
