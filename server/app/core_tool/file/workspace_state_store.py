from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List

from server.app.core_tool.core.global_params import DATA_PATH
from server.app.core_tool.file.chaco_file_manager import chaco_manager

_WORKSPACE_STATE_PATH = Path(DATA_PATH).resolve() / "workspace" / "delivery_state.json"
_LOCK = threading.Lock()
_MAX_RECENT_IMPORTS = 60


def _workspace_root() -> Path:
    return Path(chaco_manager.chaco_folder).resolve()


def _default_state() -> Dict[str, Any]:
    return {
        "version": 2,
        "delivered_sources": {},
        "recent_imports": [],
    }


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _to_workspace_rel_path(path_text: str | Path) -> str:
    text = str(path_text or "").strip()
    if not text:
        return ""

    target = Path(text)
    root = _workspace_root()
    try:
        resolved = target.resolve() if target.is_absolute() else (root / target).resolve()
        return resolved.relative_to(root).as_posix()
    except Exception:
        return text.replace("\\", "/").lstrip("./")


def _normalize_source_key(path_text: str | Path) -> str:
    text = str(path_text or "").strip()
    if not text:
        return ""
    try:
        return str(Path(text).resolve()).replace("\\", "/").lower()
    except Exception:
        return text.replace("\\", "/").lower()


def _normalize_recent_imports(items: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    normalized: List[Dict[str, Any]] = []
    seen_paths: set[str] = set()

    for raw in items:
        if not isinstance(raw, dict):
            continue

        rel_path = _to_workspace_rel_path(raw.get("path") or raw.get("target") or "")
        if not rel_path:
            continue

        key = rel_path.lower()
        if key in seen_paths:
            continue
        seen_paths.add(key)

        row = {
            "path": rel_path,
            "name": str(raw.get("name") or Path(rel_path).name),
            "source_path": str(raw.get("source_path") or raw.get("source") or "").strip(),
            "imported_at": str(raw.get("imported_at") or raw.get("updated_at") or _now_iso()),
        }
        # Optional metadata for Source Hub → warehouse overview (and similar importers).
        for key in ("channel", "title", "item_id", "source_module", "content_kind"):
            val = raw.get(key)
            if val is None:
                continue
            text = str(val).strip()
            if text:
                row[key] = text
        normalized.append(row)

    normalized.sort(key=lambda item: item.get("imported_at") or "", reverse=True)
    return normalized[:_MAX_RECENT_IMPORTS]


def _read_state_unlocked() -> Dict[str, Any]:
    state = _default_state()
    try:
        if not _WORKSPACE_STATE_PATH.exists():
            return state
        payload = json.loads(_WORKSPACE_STATE_PATH.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            return state
        delivered_sources = payload.get("delivered_sources")
        recent_imports = payload.get("recent_imports")
        state["version"] = int(payload.get("version") or state["version"])
        state["delivered_sources"] = delivered_sources if isinstance(delivered_sources, dict) else {}
        state["recent_imports"] = _normalize_recent_imports(recent_imports or [])
        return state
    except Exception:
        return state


def _write_state_unlocked(state: Dict[str, Any]) -> None:
    payload = _default_state()
    payload["version"] = int(state.get("version") or payload["version"])
    delivered_sources = state.get("delivered_sources")
    payload["delivered_sources"] = delivered_sources if isinstance(delivered_sources, dict) else {}
    payload["recent_imports"] = _normalize_recent_imports(state.get("recent_imports") or [])

    _WORKSPACE_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    temp_path = _WORKSPACE_STATE_PATH.with_suffix(_WORKSPACE_STATE_PATH.suffix + ".tmp")
    temp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temp_path.replace(_WORKSPACE_STATE_PATH)


def load_workspace_state() -> Dict[str, Any]:
    with _LOCK:
        return _read_state_unlocked()


def save_workspace_state(state: Dict[str, Any]) -> None:
    with _LOCK:
        _write_state_unlocked(state)


def list_recent_imports(*, limit: int = 12, existing_only: bool = True) -> List[Dict[str, Any]]:
    with _LOCK:
        state = _read_state_unlocked()
        items = list(state.get("recent_imports") or [])
        if existing_only:
            root = _workspace_root()
            filtered = []
            for item in items:
                rel_path = str(item.get("path") or "").strip()
                if rel_path and (root / rel_path).exists():
                    filtered.append(item)
            if len(filtered) != len(items):
                state["recent_imports"] = filtered
                _write_state_unlocked(state)
            items = filtered
        return items[: max(1, min(int(limit), _MAX_RECENT_IMPORTS))]


def record_recent_imports(items: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    normalized_items = _normalize_recent_imports(items)
    if not normalized_items:
        return []

    with _LOCK:
        state = _read_state_unlocked()
        merged = normalized_items + list(state.get("recent_imports") or [])
        state["recent_imports"] = _normalize_recent_imports(merged)
        _write_state_unlocked(state)
    return normalized_items


def update_recent_import_path(from_path: str | Path, to_path: str | Path) -> bool:
    from_rel = _to_workspace_rel_path(from_path)
    to_rel = _to_workspace_rel_path(to_path)
    if not from_rel or not to_rel or from_rel == to_rel:
        return False

    changed = False
    with _LOCK:
        state = _read_state_unlocked()
        recent_items = list(state.get("recent_imports") or [])
        for item in recent_items:
            if str(item.get("path") or "").strip().lower() != from_rel.lower():
                continue
            item["path"] = to_rel
            item["name"] = Path(to_rel).name
            changed = True
        if changed:
            state["recent_imports"] = _normalize_recent_imports(recent_items)
            _write_state_unlocked(state)
    return changed


def remove_recent_import_path(path_text: str | Path) -> bool:
    rel_path = _to_workspace_rel_path(path_text)
    if not rel_path:
        return False

    removed = False
    with _LOCK:
        state = _read_state_unlocked()
        recent_items = list(state.get("recent_imports") or [])
        filtered = []
        for item in recent_items:
            if str(item.get("path") or "").strip().lower() == rel_path.lower():
                removed = True
                continue
            filtered.append(item)
        if removed:
            state["recent_imports"] = filtered
            _write_state_unlocked(state)
    return removed


def update_delivered_target_path(from_path: str | Path, to_path: str | Path) -> bool:
    from_rel = _to_workspace_rel_path(from_path)
    to_rel = _to_workspace_rel_path(to_path)
    if not from_rel or not to_rel or from_rel == to_rel:
        return False

    changed = False
    with _LOCK:
        state = _read_state_unlocked()
        delivered_sources = state.get("delivered_sources") if isinstance(state.get("delivered_sources"), dict) else {}
        for meta in delivered_sources.values():
            if not isinstance(meta, dict):
                continue
            target_rel = _to_workspace_rel_path(meta.get("target_path") or "")
            if target_rel.lower() != from_rel.lower():
                continue
            meta["target_path"] = to_rel
            changed = True
        if changed:
            state["delivered_sources"] = delivered_sources
            _write_state_unlocked(state)
    return changed


def remove_delivered_source_by_target(path_text: str | Path) -> bool:
    target_rel = _to_workspace_rel_path(path_text)
    if not target_rel:
        return False

    removed = False
    with _LOCK:
        state = _read_state_unlocked()
        delivered_sources = state.get("delivered_sources") if isinstance(state.get("delivered_sources"), dict) else {}
        filtered: Dict[str, Any] = {}
        for source_key, meta in delivered_sources.items():
            if not isinstance(meta, dict):
                filtered[source_key] = meta
                continue
            meta_target = _to_workspace_rel_path(meta.get("target_path") or "")
            if meta_target.lower() == target_rel.lower():
                removed = True
                continue
            filtered[source_key] = meta
        if removed:
            state["delivered_sources"] = filtered
            _write_state_unlocked(state)
    return removed


def remove_delivered_source_by_source(path_text: str | Path) -> bool:
    source_key = _normalize_source_key(path_text)
    if not source_key:
        return False

    removed = False
    with _LOCK:
        state = _read_state_unlocked()
        delivered_sources = state.get("delivered_sources") if isinstance(state.get("delivered_sources"), dict) else {}
        if source_key in delivered_sources:
            delivered_sources.pop(source_key, None)
            state["delivered_sources"] = delivered_sources
            _write_state_unlocked(state)
            removed = True
    return removed
