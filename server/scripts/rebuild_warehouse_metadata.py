#!/usr/bin/env python3
"""Rebuild the current warehouse metadata schema from files on disk.

This intentionally does not migrate legacy summary rows. The project used the
old rows only as test data, so rebuilding is both simpler and more reliable.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--use-model", action="store_true", help="Use the configured model for six-field summaries")
    parser.add_argument("--index-vectors", action="store_true", help="Index summaries in the configured vector store")
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    if not args.use_model:
        os.environ["CHACO_FILE_SUMMARY_LOCAL_ONLY"] = "1"
    if not args.index_vectors:
        os.environ["CHACO_FILE_SUMMARY_SKIP_VECTOR"] = "1"

    from server.app.core_tool.core.global_params import CHACO_DATA_PATH
    from server.app.core_tool.file.chaco_file_manager import chaco_manager
    from server.app.core_tool.file.file_summary_manager import file_summary_manager

    root = Path(CHACO_DATA_PATH).resolve()
    archive_roots = ("library", "weekly_reports", "notes", "source_hub")
    files: list[Path] = []
    for root_name in archive_roots:
        base = root / root_name
        if not base.is_dir():
            continue
        files.extend(
            path for path in base.rglob("*")
            if path.is_file() and not any(part.startswith(".") for part in path.relative_to(base).parts)
        )
    files.sort(key=lambda path: path.relative_to(root).as_posix())

    if args.dry_run:
        print(json.dumps({"success": True, "dry_run": True, "files": len(files)}, ensure_ascii=False))
        return 0

    # Reset in one atomic write; old rows were test-only and are not migrated.
    with file_summary_manager._lock:
        file_summary_manager._save_db({})

    errors: list[dict[str, str]] = []
    for path in files:
        rel = path.relative_to(root).as_posix()
        try:
            chaco_manager._ensure_file_summary_record(rel, force_refresh=True)
        except Exception as exc:
            errors.append({"path": rel, "error": str(exc)})

    rows = file_summary_manager.get_all_summaries()
    hashes: dict[str, list[str]] = defaultdict(list)
    for key, entry in rows.items():
        if not isinstance(entry, dict):
            continue
        digest = str(entry.get("content_sha256") or "").strip().lower()
        rel = str(entry.get("file_path") or key)
        if digest:
            hashes[digest].append(rel)
    for paths in hashes.values():
        if len(paths) < 2:
            continue
        canonical = sorted(paths)[0]
        for duplicate in sorted(paths)[1:]:
            file_summary_manager.update_summary_metadata(duplicate, duplicate_of=canonical)

    final_rows = file_summary_manager.get_all_summaries()
    summary_states = Counter(str(row.get("summary_status") or "") for row in final_rows.values() if isinstance(row, dict))
    vector_states = Counter(str(row.get("vector_status") or "") for row in final_rows.values() if isinstance(row, dict))
    categories = Counter(str(row.get("semantic_category") or "") for row in final_rows.values() if isinstance(row, dict))
    duplicate_files = sum(max(0, len(paths) - 1) for paths in hashes.values())
    result = {
        "success": not errors,
        "files_on_disk": len(files),
        "metadata_rows": len(final_rows),
        "summary_states": dict(summary_states),
        "vector_states": dict(vector_states),
        "categories": dict(categories),
        "duplicate_files": duplicate_files,
        "duplicate_groups": sum(1 for paths in hashes.values() if len(paths) > 1),
        "errors": errors,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
