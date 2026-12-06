from __future__ import annotations

"""Launch FloatMD against data/chaco/notes with system LLM env."""

import logging
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, Optional

from server.app.core_tool.file.chaco_file_manager import chaco_manager
from server.app.core_tool.file.library_layout import NOTES_ROOT

logger = logging.getLogger(__name__)

_FLOATMD_REPO_CANDIDATES = (
    Path("/home/Chaco/chaco_worker/apps/floatmd"),
    # .../Chaco/chaco_worker/apps/floatmd from server/app/...
    Path(__file__).resolve().parents[4] / "chaco_worker" / "apps" / "floatmd",
    # Transitional fallback for a checkout not yet migrated.
    Path("/home/Chaco/FloatMD"),
    Path(__file__).resolve().parents[4] / "FloatMD",
)


def _floatmd_root() -> Path:
    for cand in _FLOATMD_REPO_CANDIDATES:
        try:
            if (cand / "floatmd" / "app.py").is_file():
                return cand.resolve()
        except Exception:
            continue
    raise FileNotFoundError("FloatMD package not found (expected chaco_worker/apps/floatmd)")


def _notes_dir() -> Path:
    path = Path(chaco_manager.chaco_folder).resolve() / NOTES_ROOT
    path.mkdir(parents=True, exist_ok=True)
    (path / ".trash").mkdir(exist_ok=True)
    return path


def _first_env(*names: str) -> str:
    for name in names:
        value = str(os.environ.get(name) or "").strip()
        if value:
            return value
    return ""


def resolve_open_path(path_text: str = "") -> Optional[Path]:
    raw = str(path_text or "").strip()
    if not raw:
        return None
    root = Path(chaco_manager.chaco_folder).resolve()
    candidate = Path(raw).expanduser()
    if not candidate.is_absolute():
        candidate = (root / raw).resolve()
    else:
        candidate = candidate.resolve()
    try:
        candidate.relative_to(root)
    except Exception as exc:
        raise ValueError("path must be inside the system file warehouse") from exc
    if not candidate.is_file():
        raise FileNotFoundError(f"path not found: {candidate}")
    return candidate


def launch_floatmd(*, open_path: str = "") -> Dict[str, Any]:
    """
    Spawn the standalone FloatMD Markdown window (or report already-running).
    The legacy FloatMD orb is intentionally never started from the main system;
    the Worker desktop panel is the shared floating control surface.
    Optional open_path: relative/absolute path under chaco to open in-place.
    """
    notes = _notes_dir()
    floatmd_root = _floatmd_root()
    target = resolve_open_path(open_path) if open_path else None

    env = os.environ.copy()
    env["FLOATMD_NOTES_DIR"] = str(notes)
    env["FLOATMD_WAREHOUSE_DIR"] = str(Path(chaco_manager.chaco_folder).resolve())
    base_url = _first_env("SYSTEM_LLM_BASE_URL", "LLM_BASE_URL", "TOOL_LLM_BASE_URL")
    model = _first_env("SYSTEM_LLM_MODEL_NAME", "LLM_MODEL_NAME", "TOOL_LLM_MODEL_NAME")
    api_key = _first_env("SYSTEM_LLM_API_KEY", "LLM_API_KEY", "TOOL_LLM_API_KEY")
    if base_url:
        env["FLOATMD_BASE_URL"] = base_url
    if model:
        env["FLOATMD_MODEL"] = model
    if api_key:
        env["FLOATMD_API_KEY"] = api_key

    py_path = str(env.get("PYTHONPATH") or "").strip()
    env["PYTHONPATH"] = (
        f"{floatmd_root}{os.pathsep}{py_path}" if py_path else str(floatmd_root)
    )

    cmd = [
        sys.executable,
        "-m",
        "floatmd",
        "--notes-dir",
        str(notes),
    ]
    if target is not None:
        cmd.extend(["--open-path", str(target)])

    log_dir = Path(chaco_manager.chaco_folder).resolve() / "_internal" / "floatmd"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "launch.log"
    try:
        log_fh = open(log_path, "a", encoding="utf-8")
        log_fh.write(f"\n--- launch {time.strftime('%Y-%m-%d %H:%M:%S')} ---\n")
        log_fh.write(" ".join(cmd) + "\n")
        log_fh.flush()
    except Exception:
        log_fh = subprocess.DEVNULL

    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(floatmd_root),
            env=env,
            stdout=log_fh,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    except Exception as exc:
        logger.exception("Failed to launch FloatMD")
        if hasattr(log_fh, "close"):
            try:
                log_fh.close()
            except Exception:
                pass
        return {"ok": False, "error": str(exc), "message": f"启动 FloatMD 失败：{exc}"}

    return {
        "ok": True,
        "already_running": False,
        "pid": proc.pid,
        "notes_dir": str(notes),
        "open_path": str(target) if target is not None else "",
        "log_path": str(log_path),
        "message": "已打开 Markdown 笔记窗口" if target is None else f"已用 FloatMD 打开 {target.name}",
    }
