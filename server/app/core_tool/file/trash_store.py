from __future__ import annotations

"""Recoverable warehouse trash for user-managed archived files."""

import json
import os
import shutil
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import RLock
from typing import Any, Dict, List, Optional

from server.app.core_tool.core.global_params import CHACO_DATA_PATH


CHACO_ROOT = Path(CHACO_DATA_PATH).resolve()
TRASH_ROOT = (CHACO_ROOT / "_internal" / "trash").resolve()
TRASH_FILES_ROOT = (TRASH_ROOT / "files").resolve()
TRASH_META_ROOT = (TRASH_ROOT / "records").resolve()
DEFAULT_RETENTION_DAYS = 30

_LOCK = RLock()


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _atomic_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp, path)


def _record_path(trash_id: str) -> Path:
    return TRASH_META_ROOT / f"{trash_id}.json"


def _safe_original_path(path_text: str) -> tuple[Path, str]:
    relative = str(path_text or "").replace("\\", "/").strip("/")
    if not relative or ".." in Path(relative).parts:
        raise ValueError("invalid warehouse path")
    absolute = (CHACO_ROOT / relative).resolve()
    absolute.relative_to(CHACO_ROOT)
    if str(relative).startswith("_internal/"):
        raise ValueError("internal files cannot be moved to warehouse trash")
    return absolute, relative


def move_to_trash(
    path_text: str,
    *,
    reason: str = "user_delete",
    summary_snapshot: Optional[Dict[str, Any]] = None,
    knowledge_enabled: bool = False,
) -> Dict[str, Any]:
    source, relative = _safe_original_path(path_text)
    if not source.is_file():
        raise ValueError("file not found")
    trash_id = f"trash-{uuid.uuid4().hex[:16]}"
    target_dir = (TRASH_FILES_ROOT / trash_id).resolve()
    target_dir.relative_to(TRASH_ROOT)
    target_dir.mkdir(parents=True, exist_ok=False)
    target = target_dir / source.name
    shutil.move(str(source), str(target))
    now = datetime.now(timezone.utc).replace(microsecond=0)
    record = {
        "trash_id": trash_id,
        "original_path": relative,
        "trashed_path": target.resolve().relative_to(CHACO_ROOT).as_posix(),
        "name": source.name,
        "size": int(target.stat().st_size),
        "reason": str(reason or "user_delete"),
        "trashed_at": now.isoformat().replace("+00:00", "Z"),
        "purge_after": (now + timedelta(days=DEFAULT_RETENTION_DAYS)).isoformat().replace("+00:00", "Z"),
        "summary_snapshot": dict(summary_snapshot or {}),
        "knowledge_enabled": bool(knowledge_enabled),
    }
    with _LOCK:
        _atomic_json(_record_path(trash_id), record)
    return record


def list_trash(*, limit: int = 300) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    if not TRASH_META_ROOT.is_dir():
        return rows
    for path in TRASH_META_ROOT.glob("*.json"):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(record, dict):
            continue
        trashed_path = (CHACO_ROOT / str(record.get("trashed_path") or "")).resolve()
        record["exists"] = trashed_path.is_file()
        rows.append(record)
    rows.sort(key=lambda item: str(item.get("trashed_at") or ""), reverse=True)
    return rows[: max(1, min(int(limit or 300), 1000))]


def restore_from_trash(trash_id: str) -> Dict[str, Any]:
    record_path = _record_path(str(trash_id or "").strip())
    try:
        record = json.loads(record_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ValueError("trash record not found") from exc
    source = (CHACO_ROOT / str(record.get("trashed_path") or "")).resolve()
    source.relative_to(TRASH_ROOT)
    if not source.is_file():
        raise ValueError("trashed file is missing")
    target, relative = _safe_original_path(str(record.get("original_path") or ""))
    if target.exists():
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        target = target.with_name(f"{target.stem}-restored-{stamp}{target.suffix}")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(source), str(target))
    shutil.rmtree(source.parent, ignore_errors=True)
    record_path.unlink(missing_ok=True)
    return {
        **record,
        "restored_path": target.resolve().relative_to(CHACO_ROOT).as_posix(),
        "restored_at": _utc_now(),
        "original_path": relative,
    }


def purge_trash(*, trash_ids: Optional[List[str]] = None, expired_only: bool = True) -> Dict[str, Any]:
    selected = {str(value or "").strip() for value in (trash_ids or []) if str(value or "").strip()}
    now = datetime.now(timezone.utc)
    purged: List[str] = []
    skipped: List[Dict[str, str]] = []
    for record in list_trash(limit=1000):
        trash_id = str(record.get("trash_id") or "")
        if selected and trash_id not in selected:
            continue
        if expired_only and not selected:
            try:
                purge_after = datetime.fromisoformat(str(record.get("purge_after") or "").replace("Z", "+00:00"))
            except Exception:
                purge_after = now + timedelta(days=1)
            if purge_after > now:
                continue
        try:
            trashed = (CHACO_ROOT / str(record.get("trashed_path") or "")).resolve()
            trashed.relative_to(TRASH_ROOT)
            if trashed.is_file():
                trashed.unlink()
            shutil.rmtree(trashed.parent, ignore_errors=True)
            _record_path(trash_id).unlink(missing_ok=True)
            purged.append(trash_id)
        except Exception as exc:
            skipped.append({"trash_id": trash_id, "reason": str(exc)})
    return {"success": not skipped, "purged": purged, "skipped": skipped}

