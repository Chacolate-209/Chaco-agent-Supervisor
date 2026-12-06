#!/usr/bin/env python3
"""Migrate task packages to the single per-turn directory layout.

Old layout kept two parallel per-turn trees:

    _tasks/<pkg>/progress/<turn>.md
    _tasks/<pkg>/turns/<turn>/request.json

New layout keeps one:

    _tasks/<pkg>/turns/<turn>/progress.md

This script moves progress notes into their turn directory, drops the unused
``request.json`` and removes the now empty ``progress/`` directory.  It is a
dry run unless ``--apply`` is passed.

    python server/scripts/migrate_task_package_layout.py
    python server/scripts/migrate_task_package_layout.py --apply
    python server/scripts/migrate_task_package_layout.py --apply --prune
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

DEFAULT_ROOTS = (
    REPO_ROOT / "data" / "chaco" / "workspaces",
    REPO_ROOT / "data" / "workspaces",
    REPO_ROOT / "data" / "local_sessions",
)


def iter_package_dirs(roots: list[Path]):
    for root in roots:
        if not root.is_dir():
            continue
        for tasks_root in root.rglob("_tasks"):
            if "trash" in tasks_root.parts:
                continue
            for package_dir in sorted(tasks_root.iterdir()):
                if package_dir.is_dir() and (package_dir / "package.json").is_file():
                    yield package_dir


def migrate_package(package_dir: Path, *, apply: bool, prune: bool) -> dict:
    stats = {"moved": 0, "duplicate": 0, "orphan": 0, "request_removed": 0, "pruned": 0}
    turns_root = package_dir / "turns"
    progress_root = package_dir / "progress"

    if progress_root.is_dir():
        for progress_file in sorted(progress_root.glob("*.md")):
            turn_dir = turns_root / progress_file.stem
            if not turn_dir.is_dir():
                stats["orphan"] += 1
                continue
            target = turn_dir / "progress.md"
            if target.exists():
                stats["duplicate"] += 1
            else:
                stats["moved"] += 1
                if apply:
                    target.write_text(
                        progress_file.read_text(encoding="utf-8"), encoding="utf-8"
                    )
                    progress_file.unlink()
            if apply:
                try:
                    progress_file.unlink()
                except OSError:
                    pass
        if apply:
            try:
                if not any(progress_root.iterdir()):
                    progress_root.rmdir()
            except OSError:
                pass

    if turns_root.is_dir():
        for request_file in turns_root.glob("*/request.json"):
            stats["request_removed"] += 1
            if apply:
                try:
                    request_file.unlink()
                except OSError:
                    pass

    if prune:
        try:
            from server.app.core_tool.delegate_agent.task_packages import (
                stable_task_package_store,
            )

            import json

            metadata = json.loads((package_dir / "package.json").read_text(encoding="utf-8"))
            turn_ids = [
                str(item.get("turn_id") or "")
                for item in (metadata.get("turns") or [])
                if isinstance(item, dict)
            ]
            if apply and turn_ids:
                stable_task_package_store._prune_old_turns(package_dir, turn_ids)
            stats["pruned"] = 1
        except Exception:
            pass

    return stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="迁移任务包目录结构")
    parser.add_argument("--apply", action="store_true", help="真正写入（默认只预览）")
    parser.add_argument("--prune", action="store_true", help="顺带裁剪超过 20 轮的旧轮次")
    parser.add_argument("--root", action="append", default=[], help="额外扫描的工作区根目录")
    args = parser.parse_args(argv)

    roots = list(DEFAULT_ROOTS) + [Path(item).expanduser().resolve() for item in args.root]
    totals = {"moved": 0, "duplicate": 0, "orphan": 0, "request_removed": 0, "pruned": 0}
    packages = 0
    for package_dir in iter_package_dirs(roots):
        packages += 1
        stats = migrate_package(package_dir, apply=args.apply, prune=args.prune)
        for key, value in stats.items():
            totals[key] += value
        if any(stats.values()):
            print(f"{package_dir.name}: {stats}")

    mode = "APPLIED" if args.apply else "DRY RUN"
    print(
        f"[{mode}] packages={packages} moved={totals['moved']} "
        f"duplicates={totals['duplicate']} orphans={totals['orphan']} "
        f"request_removed={totals['request_removed']} pruned={totals['pruned']}"
    )
    if not args.apply:
        print("加 --apply 才会真正写入。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
