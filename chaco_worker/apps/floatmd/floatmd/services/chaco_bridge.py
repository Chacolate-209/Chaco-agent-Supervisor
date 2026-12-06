"""Optional Chaco host integration: notes dir + system LLM via env."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from floatmd.services.config import AppConfig


def env_notes_dir() -> Path | None:
    raw = (
        os.environ.get("FLOATMD_NOTES_DIR")
        or os.environ.get("CHACO_NOTES_DIR")
        or ""
    ).strip()
    if not raw:
        return None
    path = Path(raw).expanduser()
    try:
        path.mkdir(parents=True, exist_ok=True)
        (path / ".trash").mkdir(exist_ok=True)
    except OSError:
        return None
    return path.resolve()


def env_warehouse_dir() -> Path | None:
    raw = (os.environ.get("FLOATMD_WAREHOUSE_DIR") or os.environ.get("CHACO_WAREHOUSE_DIR") or "").strip()
    if not raw:
        return None
    path = Path(raw).expanduser()
    try:
        resolved = path.resolve()
    except OSError:
        return None
    return resolved if resolved.is_dir() else None


def _first_env(*names: str) -> str:
    for name in names:
        value = str(os.environ.get(name) or "").strip()
        if value:
            return value
    return ""


def apply_host_env(config: "AppConfig") -> dict[str, str]:
    """
    Overlay Chaco / host environment onto in-memory config + session API key.
    Does not force-persist API key into OS keyring.
    """
    from floatmd.services import secrets

    applied: dict[str, str] = {}

    notes = env_notes_dir()
    if notes is not None:
        config.data["notes_dir"] = str(notes)
        applied["notes_dir"] = str(notes)

    base_url = _first_env(
        "FLOATMD_BASE_URL",
        "SYSTEM_LLM_BASE_URL",
        "LLM_BASE_URL",
        "TOOL_LLM_BASE_URL",
    )
    model = _first_env(
        "FLOATMD_MODEL",
        "SYSTEM_LLM_MODEL_NAME",
        "LLM_MODEL_NAME",
        "TOOL_LLM_MODEL_NAME",
    )
    api_key = _first_env(
        "FLOATMD_API_KEY",
        "SYSTEM_LLM_API_KEY",
        "LLM_API_KEY",
        "TOOL_LLM_API_KEY",
    )

    ai = config.data.setdefault("ai", {})
    if base_url:
        ai["base_url"] = base_url.rstrip("/")
        applied["base_url"] = ai["base_url"]
    if model:
        ai["model"] = model
        applied["model"] = model
    if api_key:
        secrets.set_api_key(api_key, persist=False)
        applied["api_key"] = "session"

    return applied
