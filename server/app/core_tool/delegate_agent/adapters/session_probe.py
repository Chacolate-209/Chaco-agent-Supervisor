"""Filesystem / text probes for CLI native session ids (mtime-window fallback)."""

from __future__ import annotations

import json
import os
import re
import time
import shutil
from pathlib import Path
from typing import Iterable, List, Optional, Sequence

_SESSION_ID_RE = re.compile(
    r"\b([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})\b"
)


def extract_uuid_session_id(text: str) -> str:
    raw = str(text or "")
    labeled = re.search(r"(?i)session(?:[_\s-]*id)?\s*[:=]\s*([0-9a-fA-F\-]{20,})", raw)
    if labeled:
        cand = labeled.group(1).strip().rstrip(".,;")
        if _SESSION_ID_RE.fullmatch(cand):
            return cand
    m = _SESSION_ID_RE.search(raw)
    return m.group(1) if m else ""


def _mtime(path: Path) -> float:
    try:
        return float(path.stat().st_mtime)
    except Exception:
        return 0.0


def _collect_files(roots: Sequence[Path], patterns: Sequence[str]) -> List[Path]:
    out: List[Path] = []
    for root in roots:
        if not root or not root.exists():
            continue
        for pattern in patterns:
            try:
                for path in root.rglob(pattern):
                    if path.is_file():
                        out.append(path)
            except Exception:
                continue
    out.sort(key=_mtime, reverse=True)
    return out


def _id_from_name(path: Path) -> str:
    m = _SESSION_ID_RE.search(path.name)
    return m.group(1) if m else ""


def _id_from_jsonl(path: Path, *, max_lines: int = 50) -> str:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for idx, line in enumerate(fh):
                if idx >= max_lines:
                    break
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except Exception:
                    sid = extract_uuid_session_id(line)
                    if sid:
                        return sid
                    continue
                if not isinstance(obj, dict):
                    continue
                for key in (
                    "session_id",
                    "sessionId",
                    "id",
                    "thread_id",
                    "threadId",
                    "conversation_id",
                    "uuid",
                ):
                    val = str(obj.get(key) or "").strip()
                    if val and _SESSION_ID_RE.fullmatch(val):
                        return val
                nested = obj.get("session") if isinstance(obj.get("session"), dict) else {}
                for key in ("id", "session_id", "sessionId"):
                    val = str(nested.get(key) or "").strip()
                    if val and _SESSION_ID_RE.fullmatch(val):
                        return val
                sid = extract_uuid_session_id(json.dumps(obj, ensure_ascii=False))
                if sid:
                    return sid
    except Exception:
        return ""
    return ""


def _id_from_json_file(path: Path) -> str:
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
        obj = json.loads(raw)
    except Exception:
        return extract_uuid_session_id(path.name) or ""
    if isinstance(obj, dict):
        for key in ("session_id", "sessionId", "id", "uuid"):
            val = str(obj.get(key) or "").strip()
            if val and _SESSION_ID_RE.fullmatch(val):
                return val
        return extract_uuid_session_id(json.dumps(obj, ensure_ascii=False))
    return extract_uuid_session_id(raw)


def detect_session_id_by_mtime(
    *,
    roots: Sequence[Path],
    patterns: Sequence[str] = ("*.jsonl", "*.json"),
    after_mtime: float = 0.0,
    skew_sec: float = 2.0,
) -> str:
    """Pick newest matching file with mtime >= after_mtime - skew and extract session id."""
    files = _collect_files(list(roots), list(patterns))
    threshold = float(after_mtime or 0.0) - float(skew_sec or 0.0)
    candidates = files
    if threshold > 0:
        filtered = [p for p in files if _mtime(p) >= threshold]
        if filtered:
            candidates = filtered
    for path in candidates[:12]:
        sid = _id_from_name(path)
        if not sid:
            if path.suffix.lower() == ".jsonl":
                sid = _id_from_jsonl(path)
            else:
                sid = _id_from_json_file(path)
        if sid:
            return sid
    return ""


def windows_user_homes() -> List[Path]:
    """When running under WSL, also scan /mnt/c/Users/<name>."""
    homes: List[Path] = []
    env = os.environ.get("CHACO_WIN_HOME") or os.environ.get("WIN_HOME") or os.environ.get("USERPROFILE")
    if env:
        try:
            homes.append(Path(env).expanduser())
        except Exception:
            pass
    mnt = Path("/mnt/c/Users")
    skip = {"Public", "Default", "Default User", "All Users", "desktop.ini", "CodexSandboxOffline"}
    if mnt.is_dir():
        try:
            entries = list(mnt.iterdir())
        except Exception:
            entries = []
        for path in entries:
            if path.name in skip or path.name.startswith("."):
                continue
            try:
                if path.is_dir():
                    homes.append(path)
            except Exception:
                continue
    return homes


def existing_dirs(paths: Iterable[Path]) -> List[Path]:
    out: List[Path] = []
    seen: set[str] = set()
    for path in paths:
        if path is None:
            continue
        try:
            resolved = Path(path).expanduser()
        except Exception:
            continue
        key = str(resolved)
        if key in seen:
            continue
        seen.add(key)
        try:
            if resolved.is_dir():
                out.append(resolved)
        except Exception:
            continue
    return out


def linux_and_windows_homes() -> List[Path]:
    homes = [Path.home()]
    homes.extend(windows_user_homes())
    return existing_dirs(homes) or [Path.home()]


def codex_home_dirs() -> List[Path]:
    roots: List[Path] = []
    env = str(os.environ.get("CODEX_HOME") or "").strip()
    if env:
        roots.append(Path(env).expanduser())
    for home in linux_and_windows_homes():
        roots.append(home / ".codex")
    return existing_dirs(roots)


def claude_home_dirs() -> List[Path]:
    roots: List[Path] = []
    env = str(os.environ.get("CLAUDE_CONFIG_DIR") or "").strip()
    if env:
        roots.append(Path(env).expanduser())
    for home in linux_and_windows_homes():
        roots.append(home / ".claude")
        roots.append(home / ".config" / "claude")
        roots.append(home / ".config" / "claude-code")
    return existing_dirs(roots)


def deepseek_harness_home_dirs() -> List[Path]:
    roots: List[Path] = []
    env = str(os.environ.get("DSH_HOME") or "").strip()
    if env:
        roots.append(Path(env).expanduser())
    for home in linux_and_windows_homes():
        roots.append(home / ".dsh")
    return existing_dirs(roots)


def deepseek_harness_session_roots() -> List[Path]:
    roots: List[Path] = []
    for home in deepseek_harness_home_dirs():
        roots.append(home / "sessions")
    return existing_dirs(roots) or [Path.home() / ".dsh" / "sessions"]


def deepseek_harness_binary_candidates() -> List[Path]:
    """Return runnable DSH launchers, including the Windows desktop bundle.

    DeepSeek Harness Desktop ships its supported headless CLI as ``dsh.cmd``
    under the Electron runtime, but the installer currently does not add that
    directory to PATH.  Treat the bundled launcher exactly like a PATH install
    so detection and execution cannot disagree.
    """
    roots: List[Path] = []
    which = shutil.which("dsh") or shutil.which("dsh.cmd") or shutil.which("dsh.exe")
    if which:
        roots.append(Path(which))
    for home in linux_and_windows_homes():
        roots.extend(
            [
                home
                / "AppData"
                / "Local"
                / "Programs"
                / "DeepSeek Harness"
                / "resources"
                / "runtime"
                / "cli"
                / "bin"
                / "dsh.cmd",
                home / ".local" / "bin" / "dsh",
                home / ".local" / "bin" / "dsh.exe",
            ]
        )
    out: List[Path] = []
    seen: set[str] = set()
    for path in roots:
        try:
            resolved = path.expanduser()
        except Exception:
            continue
        key = str(resolved).lower() if os.name == "nt" else str(resolved)
        if key in seen:
            continue
        seen.add(key)
        try:
            if resolved.is_file():
                out.append(resolved)
        except Exception:
            continue
    return out


def antigravity_home_dirs() -> List[Path]:
    """Antigravity CLI lives under ~/.gemini/antigravity-cli, not ~/.antigravity.

    Official config: ~/.gemini/antigravity-cli/settings.json
    """
    roots: List[Path] = []
    env = str(
        os.environ.get("ANTIGRAVITY_HOME")
        or os.environ.get("AGY_HOME")
        or os.environ.get("GEMINI_CONFIG_DIR")
        or ""
    ).strip()
    if env:
        path = Path(env).expanduser()
        roots.append(path)
        roots.append(path / "antigravity-cli")
    for home in linux_and_windows_homes():
        roots.append(home / ".gemini" / "antigravity-cli")
        roots.append(home / "AppData" / "Roaming" / "gemini" / "antigravity-cli")
    return existing_dirs(roots)


def antigravity_session_roots() -> List[Path]:
    roots: List[Path] = []
    for home in antigravity_home_dirs():
        roots.extend(
            [
                home / "conversations",
                home / "cache",
                home / "log",
                home,
            ]
        )
    return existing_dirs(roots) or [Path.home() / ".gemini" / "antigravity-cli"]


def antigravity_binary_candidates() -> List[Path]:
    """agy is the official binary; some distros also ship `antigravity`."""
    roots: List[Path] = []
    which = shutil.which("agy") or shutil.which("antigravity")
    if which:
        roots.append(Path(which))
    for home in linux_and_windows_homes():
        roots.append(home / ".local" / "bin" / "agy")
        roots.append(home / "AppData" / "Local" / "agy" / "bin" / "agy.exe")
        roots.append(home / "AppData" / "Local" / "agy" / "bin" / "agy.cmd")
        roots.append(home / "AppData" / "Local" / "agy" / "bin" / "agy")
    out: List[Path] = []
    seen: set[str] = set()
    for path in roots:
        try:
            resolved = path.expanduser()
        except Exception:
            continue
        key = str(resolved)
        if key in seen:
            continue
        seen.add(key)
        try:
            if resolved.is_file():
                out.append(resolved)
        except Exception:
            continue
    return out


def opencode_home_dirs() -> List[Path]:
    roots: List[Path] = []
    env = str(os.environ.get("OPENCODE_DATA_DIR") or "").strip()
    if env:
        roots.append(Path(env).expanduser())
    for home in linux_and_windows_homes():
        roots.append(home / ".opencode")
        roots.append(home / ".config" / "opencode")
        roots.append(home / ".local" / "share" / "opencode")
        roots.append(home / "AppData" / "Roaming" / "opencode")
    return existing_dirs(roots)


def qwen_home_dirs() -> List[Path]:
    roots: List[Path] = []
    env = str(os.environ.get("QWEN_HOME") or "").strip()
    if env:
        roots.append(Path(env).expanduser())
    for home in linux_and_windows_homes():
        roots.append(home / ".qwen")
    return existing_dirs(roots)


def github_copilot_home_dirs() -> List[Path]:
    roots: List[Path] = []
    env = str(os.environ.get("COPILOT_HOME") or "").strip()
    if env:
        roots.append(Path(env).expanduser())
    for home in linux_and_windows_homes():
        roots.append(home / ".copilot")
    return existing_dirs(roots)


def cursor_agent_home_dirs() -> List[Path]:
    roots: List[Path] = []
    env = str(os.environ.get("CURSOR_HOME") or "").strip()
    if env:
        roots.append(Path(env).expanduser())
    for home in linux_and_windows_homes():
        roots.append(home / ".cursor")
        roots.append(home / "AppData" / "Roaming" / "Cursor")
    return existing_dirs(roots)


def hermes_home_dirs() -> List[Path]:
    roots: List[Path] = []
    env = str(os.environ.get("HERMES_HOME") or "").strip()
    if env:
        roots.append(Path(env).expanduser())
    for home in linux_and_windows_homes():
        roots.append(home / ".hermes")
    return existing_dirs(roots)


def hermes_session_roots() -> List[Path]:
    return hermes_home_dirs() or [Path.home() / ".hermes"]


def kiro_home_dirs() -> List[Path]:
    roots: List[Path] = []
    env = str(os.environ.get("KIRO_HOME") or "").strip()
    if env:
        roots.append(Path(env).expanduser())
    for home in linux_and_windows_homes():
        roots.append(home / ".kiro")
    return existing_dirs(roots)


def codex_session_roots() -> List[Path]:
    roots: List[Path] = []
    for home in codex_home_dirs():
        roots.append(home / "sessions")
        roots.append(home)
    return existing_dirs(roots) or [Path.home() / ".codex" / "sessions"]


def claude_session_roots() -> List[Path]:
    """Best-effort Claude Code / CLI local state locations."""
    roots: List[Path] = []
    for home in claude_home_dirs():
        roots.extend(
            [
                home / "projects",
                home / "sessions",
                home,
            ]
        )
    return existing_dirs(roots) or [Path.home() / ".claude" / "projects"]


def opencode_session_roots() -> List[Path]:
    roots = list(opencode_home_dirs())
    return roots or [Path.home() / ".local" / "share" / "opencode"]


def qwen_session_roots() -> List[Path]:
    roots: List[Path] = []
    for home in qwen_home_dirs():
        roots.extend([home / "projects", home / "sessions"])
    return existing_dirs(roots) or [Path.home() / ".qwen" / "projects"]


def github_copilot_session_roots() -> List[Path]:
    roots: List[Path] = []
    for home in github_copilot_home_dirs():
        roots.append(home / "session-state")
    return existing_dirs(roots) or [Path.home() / ".copilot" / "session-state"]


def cursor_agent_session_roots() -> List[Path]:
    roots: List[Path] = []
    for home in cursor_agent_home_dirs():
        roots.extend([home / "chats", home / "sessions"])
    return existing_dirs(roots) or [Path.home() / ".cursor" / "chats"]


def kiro_session_roots() -> List[Path]:
    roots = list(kiro_home_dirs())
    return roots or [Path.home() / ".kiro"]
