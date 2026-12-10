"""Resolve DeepSeek Harness credentials for CLI processes we spawn.

DSH stores its provider secrets in ``$DSH_HOME/.credentials.yaml`` under a
``refs`` map (env-var name → value).  The profile's ``apiKeyEnv`` contract means
a CLI started outside the DSH desktop app only sees those variables when they
are exported, so a headless run started by the Worker must inject them itself.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Dict


def dsh_home() -> Path:
    raw = str(os.environ.get("DSH_HOME") or "").strip()
    return Path(raw).expanduser() if raw else Path.home() / ".dsh"


def _parse_refs(text: str) -> Dict[str, str]:
    """Read the ``refs:`` block without pulling in a YAML dependency."""
    refs: Dict[str, str] = {}
    in_refs = False
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not line.startswith((" ", "\t")):
            in_refs = stripped == "refs:"
            continue
        if not in_refs or ":" not in stripped:
            continue
        name, _, value = stripped.partition(":")
        name = name.strip().strip("'\"")
        value = value.strip().strip("'\"")
        if name and value:
            refs[name] = value
    return refs


def dsh_env() -> Dict[str, str]:
    """Provider env vars DSH already has on disk, minus ones already set."""
    path = dsh_home() / ".credentials.yaml"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    resolved: Dict[str, str] = {}
    for name, value in _parse_refs(text).items():
        if not name.replace("_", "").isalnum():
            continue
        if os.environ.get(name):
            continue
        resolved[name] = value
    return resolved


def apply_to(env: Dict[str, str]) -> Dict[str, str]:
    """Return ``env`` with DSH credentials filled in where missing."""
    for name, value in dsh_env().items():
        env.setdefault(name, value)
    return env
