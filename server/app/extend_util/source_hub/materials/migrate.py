from __future__ import annotations

"""
One-shot consolidation: move legacy dual-path data into materials only.

Legacy sources removed after successful move:
- data/topic_news/exports/**
- data/source_hub/github/repos/**
"""

import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from server.app.extend_util.source_hub.paths import (
    data_root,
    materials_archive_channel_dir,
    materials_root,
    project_root,
    source_hub_data_dir,
)

from .archive_store import materials_archive_store
from .io_utils import read_json, write_json
from .library_store import materials_library_store


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def migration_state_path() -> Path:
    return materials_root() / "migration_state.json"


def consolidate_materials(*, force: bool = False) -> Dict[str, Any]:
    """
    Physically move dual-path leftovers into the single materials tree.
    Safe to re-run: skips already-moved targets; cleans empty legacy dirs.
    """
    state = read_json(migration_state_path(), default={}) or {}
    if state.get("completed") and not force:
        return {
            "ok": True,
            "skipped": True,
            "reason": "already_completed",
            "state": state,
        }

    report: Dict[str, Any] = {
        "ok": True,
        "started_at": _now(),
        "topic_news_exports": _migrate_topic_news_exports(),
        "github_library": _migrate_github_library(),
        "finished_at": "",
    }
    report["finished_at"] = _now()
    report["completed"] = bool(report["topic_news_exports"].get("ok") and report["github_library"].get("ok"))
    write_json(
        migration_state_path(),
        {
            "completed": report["completed"],
            "last_run_at": report["finished_at"],
            "report": report,
        },
    )
    # Rebuild archive catalog from the single tree only.
    try:
        materials_archive_store.rebuild_catalog_from_disk()
    except Exception as exc:
        report["catalog_rebuild_error"] = str(exc)
    return report


def _migrate_topic_news_exports() -> Dict[str, Any]:
    legacy_root = data_root() / "topic_news" / "exports"
    target_root = materials_archive_channel_dir("topic_news")
    target_root.mkdir(parents=True, exist_ok=True)

    moved: List[str] = []
    skipped: List[str] = []
    errors: List[str] = []

    if not legacy_root.exists():
        return {
            "ok": True,
            "legacy_root": str(legacy_root),
            "target_root": str(target_root),
            "moved": moved,
            "skipped": skipped,
            "errors": errors,
            "legacy_removed": False,
            "note": "legacy exports dir absent",
        }

    for profile_dir in sorted(p for p in legacy_root.iterdir() if p.is_dir()):
        for day_dir in sorted(d for d in profile_dir.iterdir() if d.is_dir()):
            rel = f"{profile_dir.name}/{day_dir.name}"
            dest = target_root / profile_dir.name / day_dir.name
            try:
                if dest.exists():
                    # Target already has data — drop legacy copy to avoid dual existence.
                    shutil.rmtree(day_dir)
                    skipped.append(f"{rel} (target exists, removed legacy)")
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(day_dir), str(dest))
                moved.append(rel)
                # Register under unified archive id (no legacy: prefix).
                try:
                    materials_archive_store.register_topic_news_export(
                        export_path=dest,
                        profile_id=profile_dir.name,
                        report_date=day_dir.name,
                    )
                except Exception as reg_exc:
                    errors.append(f"register {rel}: {reg_exc}")
            except Exception as exc:
                errors.append(f"{rel}: {exc}")

    # Clean empty legacy tree.
    legacy_removed = _rm_tree_if_empty(legacy_root)

    return {
        "ok": not errors,
        "legacy_root": str(legacy_root),
        "target_root": str(target_root),
        "moved": moved,
        "skipped": skipped,
        "errors": errors,
        "legacy_removed": legacy_removed,
    }


def _migrate_github_library() -> Dict[str, Any]:
    legacy_dir = source_hub_data_dir() / "github" / "repos"
    legacy_index = legacy_dir / "index.json"
    imported = 0
    errors: List[str] = []

    if legacy_index.exists():
        data = read_json(legacy_index, default=[])
        if isinstance(data, list):
            for row in data:
                if not isinstance(row, dict):
                    continue
                try:
                    payload = dict(row)
                    payload.setdefault("channel", "github")
                    payload.setdefault("media_type", "repo")
                    payload.setdefault("status", "saved")
                    note = str(payload.pop("note", "") or "")
                    materials_library_store.upsert_item(payload, note=note)
                    imported += 1
                except Exception as exc:
                    errors.append(str(exc))

    legacy_removed = False
    if legacy_dir.exists():
        try:
            shutil.rmtree(legacy_dir)
            legacy_removed = True
        except Exception as exc:
            errors.append(f"remove legacy github dir: {exc}")

    # Also remove empty parent data/source_hub/github if empty.
    github_parent = source_hub_data_dir() / "github"
    if github_parent.exists() and not any(github_parent.iterdir()):
        try:
            github_parent.rmdir()
        except Exception:
            pass

    return {
        "ok": not errors,
        "legacy_index": str(legacy_index),
        "imported": imported,
        "errors": errors,
        "legacy_removed": legacy_removed,
    }


def _rm_tree_if_empty(root: Path) -> bool:
    if not root.exists():
        return True
    # Remove empty directories bottom-up; if files remain, keep them and report false.
    try:
        for path in sorted(root.rglob("*"), reverse=True):
            if path.is_dir():
                try:
                    path.rmdir()
                except OSError:
                    pass
        if root.exists():
            try:
                root.rmdir()
            except OSError:
                return False
        return not root.exists()
    except Exception:
        return False


def ensure_materials_consolidated() -> Dict[str, Any]:
    """Idempotent entry used by API / service bootstrap."""
    return consolidate_materials(force=False)
