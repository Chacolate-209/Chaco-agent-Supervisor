"""Small, non-secret Worker-side preferences for the floating panel.

Only values the Worker itself needs at execution time live here.  The panel
keeps pairing secrets in the desktop credential store; these values are plain
configuration and belong beside Worker data so a restarted service still knows
which CLI should run a job and whether the device owner allowed master work.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any, Dict

PANEL_CONFIG_FILE = "panel-config.json"


def panel_config_path(data_root: Path) -> Path:
    return (Path(data_root).expanduser() / PANEL_CONFIG_FILE).resolve()


def load_panel_config(data_root: Path) -> Dict[str, Any]:
    path = panel_config_path(data_root)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def default_cli(data_root: Path) -> str:
    return str(load_panel_config(data_root).get("default_cli") or "").strip().lower()


def save_panel_config(data_root: Path, patch: Dict[str, Any]) -> Dict[str, Any]:
    path = panel_config_path(data_root)
    payload = load_panel_config(data_root)
    payload.update({str(key): value for key, value in (patch or {}).items()})
    path.parent.mkdir(parents=True, exist_ok=True)
    # Write-then-rename keeps a crash from leaving a truncated config behind.
    handle = tempfile.NamedTemporaryFile(
        "w",
        encoding="utf-8",
        dir=str(path.parent),
        prefix=f".{PANEL_CONFIG_FILE}.",
        delete=False,
    )
    try:
        with handle:
            handle.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        os.replace(handle.name, path)
    except OSError:
        try:
            os.unlink(handle.name)
        except OSError:
            pass
        raise
    return payload


def save_default_cli(data_root: Path, cli_id: str) -> Dict[str, Any]:
    return save_panel_config(data_root, {"default_cli": str(cli_id or "").strip().lower()})
