"""Launch and authorize the local Tauri desktop panel in main-system mode."""

from __future__ import annotations

import hmac
import os
import secrets
import subprocess
import threading
import time
from pathlib import Path
from typing import Any


_TTL_SECONDS = 8 * 60 * 60
_lock = threading.Lock()
_token = ""
_expires_at = 0.0
_process: subprocess.Popen | None = None


def _root() -> Path:
    return Path(__file__).resolve().parents[4]


def _executable() -> Path:
    configured = str(os.environ.get("CHACO_DESKTOP_PANEL_EXECUTABLE") or "").strip()
    candidates = [Path(configured).expanduser()] if configured else []
    desktop = _root() / "chaco_worker" / "desktop" / "src-tauri" / "target"
    candidates.extend(
        [
            desktop / "release" / "chaco-panel-host.exe",
            desktop / "debug" / "chaco-panel-host.exe",
            _root() / "worker-panel" / "chaco-panel-host.exe",
            _root() / "resources" / "worker-panel" / "chaco-panel-host.exe",
        ]
    )
    for item in candidates:
        if item.is_file():
            return item.resolve()
    raise FileNotFoundError("未找到 Chaco 主系统面板；请先运行 worker 的 bundle:host 构建")


def _issue_token() -> str:
    global _token, _expires_at
    now = time.monotonic()
    if not _token or now >= _expires_at:
        _token = secrets.token_urlsafe(32)
        _expires_at = now + _TTL_SECONDS
    return _token


def authorize(authorization: str) -> bool:
    header = str(authorization or "").strip()
    if not header.lower().startswith("bearer "):
        return False
    supplied = header.split(" ", 1)[1].strip()
    with _lock:
        return bool(_token and time.monotonic() < _expires_at and supplied) and hmac.compare_digest(
            supplied.encode("utf-8"), _token.encode("utf-8")
        )


def launch(*, base_url: str) -> dict[str, Any]:
    """Start the local main-system companion; it is never a registered Worker."""
    global _process
    with _lock:
        token = _issue_token()
        if _process is not None and _process.poll() is None:
            return {
                "ok": True,
                "already_running": True,
                "pid": _process.pid,
                "mode": "host",
                "role": "main_system_companion",
                "worker_registration_required": False,
            }
        executable = _executable()
        env = dict(os.environ)
        env.update(
            {
                "CHACO_DESKTOP_PANEL_URL": str(base_url).rstrip("/"),
                "CHACO_DESKTOP_PANEL_TOKEN": token,
                "CHACO_VOICE_OPEN_URL": f"{str(base_url).rstrip('/')}/intact?homeConversation=1",
            }
        )
        _process = subprocess.Popen(
            [str(executable)],
            cwd=str(executable.parent),
            env=env,
            start_new_session=True,
        )
        return {
            "ok": True,
            "already_running": False,
            "pid": _process.pid,
            "mode": "host",
            "role": "main_system_companion",
            "worker_registration_required": False,
        }
