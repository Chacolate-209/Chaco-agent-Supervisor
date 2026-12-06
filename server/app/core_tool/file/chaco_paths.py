from __future__ import annotations

import logging
import shutil
import threading
import time
from pathlib import Path

from server.app.core_tool.core.global_params import CHACO_DATA_PATH, LEGACY_CHACO_DATA_PATH

logger = logging.getLogger(__name__)

_LEGACY_SYNC_MARKER = ".chaco_legacy_sync_complete"
_migration_lock = threading.Lock()
_migration_thread: threading.Thread | None = None


def get_chaco_root() -> Path:
    root = Path(CHACO_DATA_PATH).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def get_legacy_chaco_root() -> Path:
    return Path(LEGACY_CHACO_DATA_PATH).resolve()


def get_legacy_sync_marker_path(target_root: Path | None = None) -> Path:
    root = target_root or get_chaco_root()
    return root.parent / _LEGACY_SYNC_MARKER


def is_legacy_chaco_migration_complete(target_root: Path | None = None) -> bool:
    return get_legacy_sync_marker_path(target_root).exists()


def start_legacy_chaco_migration_async(delay_seconds: float = 0.0) -> bool:
    global _migration_thread

    target_root = get_chaco_root()
    if is_legacy_chaco_migration_complete(target_root):
        return False

    with _migration_lock:
        if _migration_thread is not None and _migration_thread.is_alive():
            return False

        def _runner():
            if delay_seconds > 0:
                time.sleep(delay_seconds)
            _merge_legacy_chaco_root(target_root)

        _migration_thread = threading.Thread(
            target=_runner,
            name="chaco-legacy-migration",
            daemon=True,
        )
        _migration_thread.start()
        return True


def _merge_legacy_chaco_root(target_root: Path) -> None:
    marker = get_legacy_sync_marker_path(target_root)
    if marker.exists():
        return

    legacy_root = get_legacy_chaco_root()
    if not legacy_root.exists() or not legacy_root.is_dir() or legacy_root == target_root:
        try:
            marker.write_text("no-legacy-or-already-local", encoding="utf-8")
        except Exception:
            pass
        return

    try:
        migrated_any = False
        for child in legacy_root.iterdir():
            destination = target_root / child.name
            if child.is_dir():
                shutil.copytree(child, destination, dirs_exist_ok=True)
                migrated_any = True
                continue
            if destination.exists():
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(child, destination)
            migrated_any = True
        marker.write_text("migrated-from-legacy", encoding="utf-8")
        if migrated_any:
            logger.info("Merged legacy Chaco workspace into %s", str(target_root))
        else:
            logger.info("Legacy Chaco workspace was already reflected in %s", str(target_root))
    except Exception as exc:
        logger.warning("Failed to merge legacy Chaco workspace from %s: %s", str(legacy_root), exc)
