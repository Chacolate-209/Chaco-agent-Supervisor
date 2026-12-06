"""JSON day-bucket store for life capture events."""

from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from server.app.core_tool.core.global_params import DATA_PATH

_LOCK = threading.RLock()

LIFE_ROOT = Path(DATA_PATH) / "life"
MEDIA_ROOT = LIFE_ROOT / "media"
EVENTS_ROOT = LIFE_ROOT / "events"
STATE_PATH = LIFE_ROOT / "state.json"


def ensure_dirs() -> None:
    MEDIA_ROOT.mkdir(parents=True, exist_ok=True)
    EVENTS_ROOT.mkdir(parents=True, exist_ok=True)


def new_item_id() -> str:
    return uuid.uuid4().hex[:16]


def media_dir_for_date(day: str) -> Path:
    path = MEDIA_ROOT / day
    path.mkdir(parents=True, exist_ok=True)
    return path


def _events_path(day: str) -> Path:
    return EVENTS_ROOT / f"{day}.json"


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except Exception:
        return default


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _load_day_events_unlocked(day: str) -> List[Dict[str, Any]]:
    raw = _read_json(_events_path(day), [])
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, dict)]


def load_day_events(day: str) -> List[Dict[str, Any]]:
    with _LOCK:
        return _load_day_events_unlocked(day)


def save_day_events(day: str, events: List[Dict[str, Any]]) -> None:
    with _LOCK:
        _write_json(_events_path(day), events)


def append_event(day: str, event: Dict[str, Any]) -> Dict[str, Any]:
    with _LOCK:
        events = _load_day_events_unlocked(day)
        events.append(event)
        _write_json(_events_path(day), events)
        return event


def update_event(day: str, item_id: str, patch: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    with _LOCK:
        events = _load_day_events_unlocked(day)
        updated = None
        for index, item in enumerate(events):
            if str(item.get("id") or "") != str(item_id):
                continue
            merged = dict(item)
            merged.update(patch)
            events[index] = merged
            updated = merged
            break
        if updated is not None:
            _write_json(_events_path(day), events)
        return updated


def list_event_days() -> List[str]:
    ensure_dirs()
    days: List[str] = []
    for path in EVENTS_ROOT.glob("*.json"):
        name = path.stem
        if len(name) == 10 and name[4] == "-" and name[7] == "-":
            days.append(name)
    return sorted(days)


def load_state() -> Dict[str, Any]:
    with _LOCK:
        raw = _read_json(STATE_PATH, {})
        return raw if isinstance(raw, dict) else {}


def save_state(patch: Dict[str, Any]) -> Dict[str, Any]:
    with _LOCK:
        state = load_state()
        state.update(patch)
        state["updated_at"] = datetime.now().isoformat(timespec="seconds")
        _write_json(STATE_PATH, state)
        return state


def resolve_media_path(relative: str) -> Path:
    rel = str(relative or "").replace("\\", "/").lstrip("/")
    return (LIFE_ROOT / rel).resolve()
