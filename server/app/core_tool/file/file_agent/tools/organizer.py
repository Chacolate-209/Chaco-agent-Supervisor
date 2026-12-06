from __future__ import annotations

import shutil
from pathlib import Path
from typing import Dict, List

from server.app.core_tool.file.file_agent.tools.path_utils import normalize_path
from server.app.core_tool.file.library_layout import LIBRARY_ROOT


class FileOrganizer:
    """Extension → category label for indexes. Physical archive folder is always library/."""

    def __init__(self, project_dir: Path):
        self.project_dir = project_dir
        # Values keep legacy folder names only for category metadata / old callers;
        # get_folder_name_for_file now returns LIBRARY_ROOT.
        self._categories = {
            "文档": ("documents", {".txt", ".md", ".doc", ".docx", ".pdf", ".ppt", ".pptx"}),
            "图片": ("images", {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".svg", ".webp"}),
            "表格": ("tables", {".csv", ".xls", ".xlsx"}),
            "代码文件": (
                "code",
                {
                    ".py",
                    ".js",
                    ".ts",
                    ".java",
                    ".cpp",
                    ".c",
                    ".h",
                    ".go",
                    ".rs",
                    ".json",
                    ".yaml",
                    ".yml",
                    ".html",
                    ".css",
                    ".sql",
                    ".sh",
                    ".bat",
                },
            ),
            "音频": ("audio", {".mp3", ".wav", ".flac", ".m4a", ".ogg"}),
            "视频": ("video", {".mp4", ".mkv", ".mov", ".avi"}),
            "压缩包": ("archives", {".zip", ".rar", ".7z", ".tar", ".gz"}),
        }

    def get_category_folder_name(self, category: str) -> str:
        """Deprecated for layout: archive target is always library/. Kept for label mapping."""
        _ = category
        return LIBRARY_ROOT

    def get_folder_name_for_file(self, file_path: str) -> str:
        """Physical folder for uploads/archives — semantic library root, not by extension."""
        _ = file_path
        return LIBRARY_ROOT

    def get_file_category(self, file_path: str) -> str:
        # Category is determined solely by extension. Resolving the path here
        # turns a 500-item workspace response into 500 unnecessary filesystem
        # round trips on Windows.
        suffix = Path(str(file_path or "")).suffix.lower()
        for category, (_, extensions) in self._categories.items():
            if suffix in extensions:
                return category
        return "其他"

    def organize_files_by_type(
        self,
        source_dir: str = ".",
        create_subfolders: bool = True,
        dry_run: bool = False,
    ) -> Dict[str, List[str]]:
        """Legacy API: move loose files under source_dir into library/ (flat)."""
        abs_dir, _ = normalize_path(source_dir or ".", self.project_dir)
        if not abs_dir.exists():
            raise FileNotFoundError(f"Directory not found: {source_dir}")
        if not abs_dir.is_dir():
            raise NotADirectoryError(f"Not a directory: {source_dir}")
        result: Dict[str, List[str]] = {}
        library_dir = self.project_dir / LIBRARY_ROOT
        if create_subfolders and not dry_run:
            library_dir.mkdir(parents=True, exist_ok=True)
        for path in abs_dir.iterdir():
            if not path.is_file():
                continue

            category = self.get_file_category(str(path))
            result.setdefault(category, [])
            target_path = library_dir / path.name
            if dry_run:
                result[category].append(target_path.relative_to(self.project_dir).as_posix())
                continue

            if path.resolve() == target_path.resolve():
                result[category].append(target_path.relative_to(self.project_dir).as_posix())
                continue

            if target_path.exists():
                stem = path.stem
                suffix = path.suffix
                n = 1
                while True:
                    candidate = library_dir / f"{stem}_{n}{suffix}"
                    if not candidate.exists():
                        target_path = candidate
                        break
                    n += 1

            shutil.move(str(path), str(target_path))
            result[category].append(target_path.relative_to(self.project_dir).as_posix())

        return result
