"""Canonical execution workspaces for supervisor and role modes."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict

from server.app.core_tool.core.global_params import CHACO_SUPERVISOR_DIR, DATA_PATH
from server.app.core_tool.core.chaco_workspace import tasks_root


def _safe_segment(value: Any, *, fallback: str = "task") -> str:
    text = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(value or "").strip()).strip(".-")
    return text[:120] or fallback


def ensure_workspace(root: Path | str) -> Path:
    """Create/return a workspace root with the standard task subdirectories."""
    workspace = Path(root).expanduser().resolve()
    for path in (
        workspace,
        workspace / "materials",
        workspace / "work",
        workspace / "results",
    ):
        path.mkdir(parents=True, exist_ok=True)
    tasks_root(workspace, create=True)
    return workspace


def ensure_supervisor_workspace(root: Path | str | None = None) -> Path:
    """Return the supervisor's fixed material area root.

    Only ``materials`` is created.  The old ``work`` / ``results`` / task
    subdirectories were leftovers from the old layout and must not exist here:
    this directory holds reference
    material for the supervisor/Toolkit, never task output.
    """
    workspace = Path(root or CHACO_SUPERVISOR_DIR).expanduser().resolve()
    (workspace / "materials").mkdir(parents=True, exist_ok=True)
    return workspace


def ensure_runtime_workspace(name: str) -> Path:
    """Return a dedicated non-supervisor working directory for runtime sessions."""
    segment = _safe_segment(name, fallback="runtime")
    workspace = (Path(DATA_PATH).expanduser().resolve() / segment).resolve()
    return ensure_workspace(workspace)


def ensure_supervisor_materials_dir(root: Path | str | None = None) -> Path:
    """Return the supervisor's fixed material library, not a CLI project workspace."""
    workspace = Path(root or CHACO_SUPERVISOR_DIR).expanduser().resolve()
    materials = (workspace / "materials").resolve()
    materials.relative_to(workspace)
    materials.mkdir(parents=True, exist_ok=True)
    return materials


def bind_providers_to_workspace(
    providers: Dict[str, Any] | None,
    workspace: Path | str | None = None,
) -> Dict[str, Any]:
    """Clone provider configs and pin cwd/template variables to one workspace."""
    root = ensure_workspace(workspace or ensure_runtime_workspace("unassigned"))
    root_text = str(root)
    prepared: Dict[str, Any] = {}
    for name, value in (providers or {}).items():
        if not isinstance(value, dict):
            continue
        cfg = dict(value)
        cfg["workdir"] = root_text
        existing = cfg.get("templateVars") if isinstance(cfg.get("templateVars"), dict) else {}
        cfg["templateVars"] = {**existing, "WORKSPACE_DIR": root_text}
        prepared[str(name)] = cfg
    return prepared


def same_workspace(left: Any, right: Any) -> bool:
    """Compare persisted workspace values without requiring either path to exist."""
    if not str(left or "").strip() or not str(right or "").strip():
        return False
    try:
        return Path(str(left)).expanduser().resolve() == Path(str(right)).expanduser().resolve()
    except (OSError, RuntimeError, ValueError):
        return False
