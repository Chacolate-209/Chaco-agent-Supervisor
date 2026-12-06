"""Shared exchange zone for files handed over by CLIs, roles and devices.

The exchange zone is the ``temp/`` staging area that every device already
sees.  Submissions are grouped in one batch directory so the warehouse UI can
show them as a unit without going through the retired review/delivery cache.
"""

from __future__ import annotations

import json
import re
import shutil
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from server.app.core_tool.core.global_params import CHACO_DATA_PATH

EXCHANGE_REL_ROOT = "temp/exchange"


def exchange_root() -> Path:
    return (Path(CHACO_DATA_PATH).resolve() / EXCHANGE_REL_ROOT).resolve()


def new_batch_id() -> str:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return f"{stamp}-{uuid.uuid4().hex[:6]}"


def safe_filename(value: Any) -> str:
    text = Path(str(value or "").replace("\\", "/")).name.strip()
    text = re.sub(r"[\x00-\x1f<>:\"/\\|?*]+", "_", text).strip(" ._")
    return text or "file"


def _unique(path: Path) -> Path:
    if not path.exists():
        return path
    stem = path.stem
    suffix = path.suffix
    for index in range(1, 1000):
        candidate = path.with_name(f"{stem}_{index}{suffix}")
        if not candidate.exists():
            return candidate
    return path.with_name(f"{stem}_{uuid.uuid4().hex[:6]}{suffix}")


def store_exchange_files(
    paths: Iterable[Any],
    *,
    source: str = "",
    note: str = "",
    batch_id: str = "",
) -> Dict[str, Any]:
    """Copy existing files into a new exchange batch, without review state."""
    root = exchange_root()
    batch = str(batch_id or new_batch_id()).strip() or new_batch_id()
    target_dir = (root / batch).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    stored: List[Dict[str, Any]] = []
    invalid: List[str] = []
    for raw in paths:
        source_path = Path(str(raw or "")).expanduser()
        try:
            if not source_path.is_file():
                invalid.append(str(raw))
                continue
            target = _unique(target_dir / safe_filename(source_path.name))
            shutil.copy2(source_path, target)
            chaco_root = Path(CHACO_DATA_PATH).resolve()
            rel = target.relative_to(chaco_root).as_posix()
            origin_rel = ""
            try:
                origin_rel = source_path.resolve().relative_to(chaco_root).as_posix()
            except ValueError:
                origin_rel = ""
            stored.append(
                {
                    "name": target.name,
                    "path": rel,
                    "size": target.stat().st_size,
                    "source_name": source_path.name,
                    "origin_path": origin_rel,
                }
            )
        except Exception:
            invalid.append(str(raw))
    meta = {
        "batch_id": batch,
        "source": str(source or "").strip(),
        "note": str(note or "").strip(),
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "files": stored,
    }
    try:
        (target_dir / "meta.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    except OSError:
        pass
    return {
        "success": bool(stored),
        "batch_id": batch,
        "dir": target_dir.relative_to(Path(CHACO_DATA_PATH).resolve()).as_posix(),
        "files": stored,
        "paths": [item["path"] for item in stored],
        "invalid_paths": invalid,
        "message": f"已提交 {len(stored)} 个文件到共享交换区（临时区）" if stored else "没有可提交的文件",
    }
