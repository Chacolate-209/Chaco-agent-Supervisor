from __future__ import annotations

import os
from pathlib import Path
from typing import List

from server.app.core_tool.file.file_agent.tools.path_utils import normalize_path


def list_files(directory: str, project_dir: Path, use_gitignore: bool = False) -> List[str]:
    """
    List files under a directory (relative to project_dir).
    Note: use_gitignore is kept for API compatibility; it is currently ignored.
    """
    abs_dir, _ = normalize_path(directory or ".", project_dir)
    if not abs_dir.exists():
        raise FileNotFoundError(f"Directory not found: {directory}")
    if not abs_dir.is_dir():
        raise NotADirectoryError(f"Not a directory: {directory}")

    files: List[str] = []
    # ``Path.rglob`` followed by ``is_file`` performs an extra stat/realpath
    # round trip for every entry on Windows.  The workspace list can contain
    # hundreds of files, so use ``os.walk``'s already-separated filenames.
    for dir_path, _dir_names, file_names in os.walk(abs_dir):
        parent = Path(dir_path)
        for file_name in file_names:
            files.append((parent / file_name).relative_to(project_dir).as_posix())
    files.sort()
    return files
