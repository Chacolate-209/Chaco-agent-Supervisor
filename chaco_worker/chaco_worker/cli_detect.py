from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any, Dict, List


# Binary name → logical CLI id used in tools_policy.allow_cli
_CLI_CANDIDATES = (
    ("codex", ("codex",)),
    ("claude", ("claude",)),
    ("opencode", ("opencode",)),
    ("deepseek_harness", ("dsh",)),
    ("gemini", ("gemini",)),
    ("antigravity", ("antigravity",)),
)


def _deepseek_harness_desktop_cli() -> str:
    """Locate the CLI bundled with DeepSeek Harness Desktop on Windows."""
    homes = [Path.home()]
    profile = str(os.environ.get("USERPROFILE") or "").strip()
    if profile:
        homes.append(Path(profile))
    seen: set[str] = set()
    for home in homes:
        candidate = (
            home
            / "AppData"
            / "Local"
            / "Programs"
            / "DeepSeek Harness"
            / "resources"
            / "runtime"
            / "cli"
            / "bin"
            / "dsh.cmd"
        )
        key = str(candidate).lower()
        if key in seen:
            continue
        seen.add(key)
        try:
            if candidate.is_file():
                return str(candidate)
        except OSError:
            continue
    return ""


def detect_local_clis() -> List[Dict[str, Any]]:
    """Return available local coding CLIs that worker may expose as tools."""
    found: List[Dict[str, Any]] = []
    for cli_id, names in _CLI_CANDIDATES:
        path = ""
        for name in names:
            resolved = shutil.which(name)
            if resolved:
                path = resolved
                break
        if not path and cli_id == "deepseek_harness":
            path = _deepseek_harness_desktop_cli()
        if not path:
            continue
        found.append(
            {
                "id": cli_id,
                "name": cli_id,
                "binary": path,
                "available": True,
            }
        )
    return found


def summarize_cli_ids(clis: List[Dict[str, Any]] | None = None) -> List[str]:
    rows = clis if clis is not None else detect_local_clis()
    return [str(item.get("id") or "").strip() for item in rows if str(item.get("id") or "").strip()]
