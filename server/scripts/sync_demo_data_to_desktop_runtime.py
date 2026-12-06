from __future__ import annotations

import argparse
import os
import shutil
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
SOURCE_DATA_ROOT = PROJECT_ROOT / "data"

FILE_NAMES = [
    "account_data.db",
    "daily_reports.json",
    "schedules.json",
    "schedules_history.json",
    "file_summaries.json",
    "kb_registry.json",
    "agents.json",
    "sticker_registry.json",
]

DIR_NAMES = [
    "diet",
    "memory",
    "graphbase",
    "knowledge_bases",
    "chaco",
    "periodic_reports",
]


def detect_default_runtime_data_root() -> Path:
    appdata = os.getenv("APPDATA", "").strip()
    if not appdata:
        raise RuntimeError("APPDATA is not set; please pass --runtime-data-root explicitly.")
    return (Path(appdata) / "chat-vue" / "runtime" / "data").resolve()


def copy_file(src: Path, dst: Path) -> bool:
    if not src.exists():
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return True


def copy_dir(src: Path, dst: Path) -> bool:
    if not src.exists():
        return False
    dst.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dst, dirs_exist_ok=True)
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync demo data into the desktop runtime data directory.")
    parser.add_argument(
        "--runtime-data-root",
        default="",
        help="Target desktop runtime data directory. Defaults to %APPDATA%/chat-vue/runtime/data",
    )
    args = parser.parse_args()

    runtime_data_root = (
        Path(args.runtime_data_root).expanduser().resolve()
        if str(args.runtime_data_root).strip()
        else detect_default_runtime_data_root()
    )

    runtime_data_root.mkdir(parents=True, exist_ok=True)

    copied_files: list[str] = []
    copied_dirs: list[str] = []
    missing: list[str] = []

    for name in FILE_NAMES:
        src = SOURCE_DATA_ROOT / name
        dst = runtime_data_root / name
        if copy_file(src, dst):
            copied_files.append(name)
        else:
            missing.append(name)

    for name in DIR_NAMES:
        src = SOURCE_DATA_ROOT / name
        dst = runtime_data_root / name
        if copy_dir(src, dst):
            copied_dirs.append(name)
        else:
            missing.append(name)

    print(f"source_data_root={SOURCE_DATA_ROOT}")
    print(f"runtime_data_root={runtime_data_root}")
    print(f"copied_files={copied_files}")
    print(f"copied_dirs={copied_dirs}")
    print(f"missing={missing}")
    print("note=For graph and semantic-memory changes, restart the desktop app or backend after syncing.")


if __name__ == "__main__":
    main()
