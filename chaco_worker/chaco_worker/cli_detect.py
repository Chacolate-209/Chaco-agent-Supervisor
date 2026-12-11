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


def _extra_binary_dirs() -> List[Path]:
    """Directories a packaged Worker should search even with a thin PATH.

    The desktop panel spawns the Worker from Explorer, whose environment often
    lacks npm/pnpm/scoop shim directories, so ``shutil.which`` alone reports no
    local CLIs on an otherwise fully configured machine.
    """
    dirs: List[Path] = []
    if os.name == "nt":
        appdata = str(os.environ.get("APPDATA") or "")
        localappdata = str(os.environ.get("LOCALAPPDATA") or "")
        profile = str(os.environ.get("USERPROFILE") or "")
        program_files = str(os.environ.get("ProgramFiles") or "")
        for raw in (
            os.path.join(appdata, "npm") if appdata else "",
            os.path.join(localappdata, "npm") if localappdata else "",
            os.path.join(program_files, "nodejs") if program_files else "",
            os.path.join(profile, "scoop", "shims") if profile else "",
            os.path.join(profile, ".volta", "bin") if profile else "",
            os.path.join(profile, ".bun", "bin") if profile else "",
            os.path.join(profile, ".local", "bin") if profile else "",
            os.path.join(localappdata, "pnpm") if localappdata else "",
            os.path.join(program_files, "nodejs") if program_files else "",
            os.path.join(localappdata, "Programs", "nodejs") if localappdata else "",
            str(os.environ.get("NVM_HOME") or ""),
            str(os.environ.get("NVM_SYMLINK") or ""),
        ):
            if raw:
                dirs.append(Path(raw))
        # nvm-for-windows installs CLIs under `%APPDATA%\nvm\v<version>`, which
        # is not on the Explorer PATH by default.
        for nvm_root in (os.path.join(appdata, "nvm") if appdata else "", os.environ.get("NVM_HOME") or ""):
            if not nvm_root:
                continue
            try:
                root = Path(nvm_root)
                if root.is_dir():
                    dirs.extend(sorted(root.glob("v*"), reverse=True))
            except OSError:
                continue
    else:
        dirs.extend(
            Path(p)
            for p in ("/usr/local/bin", "/opt/homebrew/bin", "/usr/bin", str(Path.home() / ".local" / "bin"))
        )
    return dirs


def _shim_target_ok(path: str) -> bool:
    """Reject npm shims that point at a missing or non-PE target.

    ``opencode-ai`` (the retired package name) shipped a JavaScript file named
    ``opencode.exe``; Windows reports that as "unsupported 16-bit application".
    Detecting it up front keeps a broken CLI out of the panel list.
    """
    if os.name != "nt" or not str(path).lower().endswith((".cmd", ".bat")):
        return True
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return True
    import re

    for match in re.finditer(r'"([^"]+\.exe)"', text, re.IGNORECASE):
        target = match.group(1).replace("%dp0%", str(Path(path).parent))
        try:
            with open(target, "rb") as handle:
                head = handle.read(2)
        except OSError:
            # A missing target may still resolve through PATH (e.g. a shim that
            # falls back to `node`), so let the shell try it at launch time.
            continue
        return head == b"MZ"
    return True


def _which(name: str) -> str:
    """Resolve a CLI binary from PATH plus the usual install directories."""
    resolved = shutil.which(name)
    if resolved and _shim_target_ok(resolved):
        return resolved
    exts = [""]
    if os.name == "nt":
        # Prefer real executables: the extension-less npm shim is a bash script
        # and cannot be spawned by CreateProcess on Windows.
        pathext = str(os.environ.get("PATHEXT") or ".COM;.EXE;.BAT;.CMD")
        exts = [item.strip() for item in pathext.split(";") if item.strip()] or [".CMD", ".EXE"]
    for directory in _extra_binary_dirs():
        for ext in exts:
            candidate = directory / f"{name}{ext}"
            try:
                if candidate.is_file() and _shim_target_ok(str(candidate)):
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
            resolved = _which(name)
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

def dsh_home() -> Path:
    raw = str(os.environ.get("DSH_HOME") or "").strip()
    return Path(raw).expanduser() if raw else Path.home() / ".dsh"


def dsh_profiles() -> list[str]:
    """Profiles installed for DeepSeek Harness on this machine."""
    try:
        root = dsh_home() / "profiles"
        return sorted(item.name for item in root.iterdir() if item.is_dir())
    except OSError:
        return []


def dsh_interactive_profile() -> str:
    """Profile used to open an interactive pane, or "" when none exists.

    DSH has no shipped TUI profile; the launcher's interactive surfaces are
    ``web``/``desktop``.  ``CHACO_DSH_PROFILE`` lets a user point at a custom
    profile that does provide one.
    """
    configured = str(os.environ.get("CHACO_DSH_PROFILE") or "").strip()
    installed = dsh_profiles()
    if configured:
        return configured if configured in installed else ""
    for name in ("tui", "web"):
        if name in installed:
            return name
    return ""
