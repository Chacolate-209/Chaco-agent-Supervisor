"""Conversation-workspace management paths.

Everything Chaco creates for itself lives under ``<workspace>/.chaco``.  The
rest of the workspace is the user's normal working tree.
"""

from __future__ import annotations

from pathlib import Path


CHACO_DIRNAME = ".chaco"
TASKS_DIRNAME = "tasks"
SYSTEM_DIRNAME = "system"
TRASH_DIRNAME = "trash"
MEETING_DIRNAME = "meeting"
SKILLS_DIRNAME = "skills"


def chaco_root(workspace_dir: Path | str) -> Path:
    return Path(workspace_dir).expanduser().resolve() / CHACO_DIRNAME


def tasks_root(workspace_dir: Path | str, *, create: bool = False) -> Path:
    root = chaco_root(workspace_dir) / TASKS_DIRNAME
    if create:
        root.mkdir(parents=True, exist_ok=True)
    return root


def system_root(workspace_dir: Path | str, *, create: bool = False) -> Path:
    root = chaco_root(workspace_dir) / SYSTEM_DIRNAME
    if create:
        root.mkdir(parents=True, exist_ok=True)
    return root


def system_skills_root(workspace_dir: Path | str, *, create: bool = False) -> Path:
    root = system_root(workspace_dir, create=create) / SKILLS_DIRNAME
    if create:
        root.mkdir(parents=True, exist_ok=True)
    return root


def native_session_fallback_path(workspace_dir: Path | str) -> Path:
    return system_root(workspace_dir, create=True) / "native_session.json"


def trash_root(workspace_dir: Path | str, *, create: bool = False) -> Path:
    root = chaco_root(workspace_dir) / TRASH_DIRNAME
    if create:
        root.mkdir(parents=True, exist_ok=True)
    return root
