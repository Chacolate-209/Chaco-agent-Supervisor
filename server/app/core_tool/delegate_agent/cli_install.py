"""Detect local CLI agent installs by their user-facing home folders."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, Dict, List

from .adapters.session_probe import (
    antigravity_binary_candidates,
    antigravity_home_dirs,
    antigravity_session_roots,
    claude_home_dirs,
    claude_session_roots,
    codex_home_dirs,
    codex_session_roots,
    deepseek_harness_home_dirs,
    deepseek_harness_binary_candidates,
    deepseek_harness_session_roots,
    opencode_home_dirs,
    opencode_session_roots,
    qwen_home_dirs,
    qwen_session_roots,
    github_copilot_home_dirs,
    github_copilot_session_roots,
    cursor_agent_home_dirs,
    cursor_agent_session_roots,
    kiro_home_dirs,
    kiro_session_roots,
    hermes_home_dirs,
    hermes_session_roots,
)
from .providers import LOCAL_CLI_PROVIDERS

DEFAULT_CLI_PROVIDERS = LOCAL_CLI_PROVIDERS

_BINARY_NAMES = {
    "codex": ("codex",),
    "claude": ("claude",),
    "opencode": ("opencode",),
    "antigravity": ("agy", "antigravity"),
    "deepseek_harness": ("dsh", "dsh.cmd", "dsh.exe"),
    "qwen": ("qwen", "qwen-code"),
    "github_copilot": ("copilot",),
    # Older releases expose ``cursor-agent``.  The current official installer
    # uses the generic name ``agent``; that name is checked only in Cursor's
    # known install folders below to avoid claiming an unrelated executable.
    "cursor_agent": ("cursor-agent",),
    "kiro": ("kiro-cli", "kiro"),
    "hermes": ("hermes", "hermes.cmd", "hermes.exe"),
}


def _first_existing(paths: List[Path]) -> str:
    for path in paths:
        try:
            if path.is_dir():
                return str(path)
        except Exception:
            continue
    return ""


def _detect_one(name: str) -> Dict[str, Any]:
    binary_names = _BINARY_NAMES.get(name) or (name,)
    binary = binary_names[0]
    binary_path = ""
    for candidate in binary_names:
        resolved = shutil.which(candidate) or ""
        if resolved:
            binary = candidate
            binary_path = resolved
            break
    if name == "antigravity" and not binary_path:
        extra = antigravity_binary_candidates()
        if extra:
            binary_path = str(extra[0])
            binary = extra[0].name
    if name == "deepseek_harness" and not binary_path:
        extra = deepseek_harness_binary_candidates()
        if extra:
            binary_path = str(extra[0])
            binary = extra[0].name
    if name == "cursor_agent" and not binary_path:
        cursor_candidates = [
            Path.home() / ".local" / "bin" / "agent.exe",
            Path.home() / ".local" / "bin" / "agent.cmd",
            Path.home() / ".cursor" / "bin" / "agent.exe",
            Path.home() / ".cursor" / "bin" / "agent.cmd",
        ]
        for candidate in cursor_candidates:
            try:
                if candidate.is_file():
                    binary_path = str(candidate)
                    binary = candidate.name
                    break
            except OSError:
                continue
    if name == "codex":
        homes = codex_home_dirs()
        sessions = codex_session_roots()
    elif name == "claude":
        homes = claude_home_dirs()
        sessions = claude_session_roots()
    elif name == "antigravity":
        homes = antigravity_home_dirs()
        sessions = antigravity_session_roots()
    elif name == "deepseek_harness":
        homes = deepseek_harness_home_dirs()
        sessions = deepseek_harness_session_roots()
    elif name == "opencode":
        homes = opencode_home_dirs()
        sessions = opencode_session_roots()
    elif name == "qwen":
        homes = qwen_home_dirs()
        sessions = qwen_session_roots()
    elif name == "github_copilot":
        homes = github_copilot_home_dirs()
        sessions = github_copilot_session_roots()
    elif name == "cursor_agent":
        homes = cursor_agent_home_dirs()
        sessions = cursor_agent_session_roots()
    elif name == "hermes":
        homes = hermes_home_dirs()
        sessions = hermes_session_roots()
    else:
        homes = kiro_home_dirs()
        sessions = kiro_session_roots()
    home_dir = _first_existing(homes)
    sessions_dir = _first_existing(sessions)
    detected = bool(home_dir or sessions_dir or binary_path)
    normalized_binary = binary_path.replace("\\", "/").lower()
    binary_source = (
        "desktop_bundle"
        if name == "deepseek_harness"
        and "/programs/deepseek harness/resources/runtime/cli/bin/dsh.cmd" in normalized_binary
        else "path"
        if binary_path
        else ""
    )
    return {
        "provider": name,
        "detected": detected,
        "home_dir": home_dir,
        "sessions_dir": sessions_dir,
        "binary": binary,
        "binary_path": binary_path,
        "binary_source": binary_source,
        "binary_available": bool(binary_path),
        "candidate_homes": [str(path) for path in homes[:8]],
        # A stale configuration/session directory proves only that the CLI was
        # used before.  Scheduling it requires a runnable binary now.
        "callable": bool(binary_path),
    }


def _migrate_antigravity_provider(cfg: Dict[str, Any], defaults: Dict[str, Any]) -> Dict[str, Any]:
    """Replace the mistaken `gemini -p` template with official `agy` headless flags."""
    out = dict(cfg or {})
    template = str(out.get("commandTemplate") or "")
    resume = str(out.get("resumeCommandTemplate") or "")
    stale = ("gemini -p" in template) or template.strip() in {"gemini -p {PROMPT}", "gemini -p {PROMPT_STDIN}"}
    stale = stale or ("gemini -p" in resume)
    if not stale:
        return out
    for key in ("commandTemplate", "resumeCommandTemplate", "output", "sessionStrategy"):
        if defaults.get(key):
            out[key] = defaults.get(key)
    try:
        out["timeoutSec"] = max(int(out.get("timeoutSec") or 0), int(defaults.get("timeoutSec") or 900))
    except Exception:
        out["timeoutSec"] = 900
    return out


def detect_cli_installs() -> Dict[str, Dict[str, Any]]:
    return {name: _detect_one(name) for name in DEFAULT_CLI_PROVIDERS}


def apply_configured_binaries(
    installs: Dict[str, Dict[str, Any]],
    providers: Dict[str, Any] | None,
) -> Dict[str, Dict[str, Any]]:
    """Make an explicitly registered executable participate in readiness.

    The scanner intentionally does not load the delegate config.  Callers that
    already have it can merge validated absolute launchers through this helper.
    """
    result = {str(name): dict(info or {}) for name, info in (installs or {}).items()}
    for name, cfg in (providers or {}).items():
        if not isinstance(cfg, dict):
            continue
        key = str(name or "").strip().lower()
        path_text = str(cfg.get("binaryPath") or cfg.get("binary_path") or "").strip()
        if not key or not path_text:
            continue
        try:
            binary = Path(path_text).expanduser()
            available = binary.is_file()
        except OSError:
            available = False
        info = result.setdefault(key, {"provider": key, "detected": False})
        if available:
            info["binary_path"] = str(binary)
            info["binary_available"] = True
            info["binary_source"] = "configured"
            info["callable"] = True
            info["detected"] = True
    return result


def register_cli_home(name: str, home_dir: str, *, binary_path: str = "") -> Dict[str, Any]:
    key = str(name or "").strip().lower()
    if key not in DEFAULT_CLI_PROVIDERS:
        raise ValueError("不支持的 CLI")
    path = Path(str(home_dir or "")).expanduser()
    if not path.is_dir():
        raise ValueError("目录不存在")
    info = _detect_one(key)
    info["home_dir"] = str(path)
    info["detected"] = True
    if binary_path:
        executable = Path(str(binary_path)).expanduser()
        if not executable.is_file():
            raise ValueError("CLI 可执行文件不存在")
        info["binary_path"] = str(executable)
        info["binary_available"] = True
        info["callable"] = True
    if not info.get("callable"):
        raise ValueError("只找到了配置目录，未找到可调用的 CLI；请同时选择可执行文件")
    return info


def ensure_default_providers(providers: Dict[str, Any] | None, *, defaults: Dict[str, Any] | None = None) -> Dict[str, Any]:
    """Keep every supported CLI visible even if a saved config dropped one."""
    out: Dict[str, Any] = {}
    incoming = providers if isinstance(providers, dict) else {}
    base = defaults if isinstance(defaults, dict) else {}
    for name in DEFAULT_CLI_PROVIDERS:
        cfg = incoming.get(name) if isinstance(incoming.get(name), dict) else {}
        fallback = base.get(name) if isinstance(base.get(name), dict) else {}
        merged = dict(fallback)
        merged.update(cfg)
        if name == "antigravity":
            merged = _migrate_antigravity_provider(merged, fallback)
        out[name] = merged
    for name, cfg in incoming.items():
        key = str(name or "").strip()
        if not key or key in out or not isinstance(cfg, dict):
            continue
        out[key] = dict(cfg)
    return out
