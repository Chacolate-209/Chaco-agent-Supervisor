"""Adapters for resumable structured-output agent CLIs.

These providers share the same product contract:

* background runs use JSON/JSONL and never expose protocol envelopes to users;
* a successful first run must yield a durable native session id;
* the native TUI resumes that exact id through ``interactive_terminal``.

Provider-specific command syntax remains in ``config.DEFAULT_CONFIG`` so it can
be upgraded without changing the parser and lifecycle rules in this module.
"""

from __future__ import annotations

import json
import re
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Set

from .common import (
    policy_block_reason,
    render_command_args,
    resolve_tool_env,
    run_cli,
    upsert_option_with_value,
)
from .session_probe import (
    cursor_agent_session_roots,
    github_copilot_session_roots,
    kiro_session_roots,
    qwen_session_roots,
)
from .terminal_protocol import (
    DialogueTerminalSink,
    collect_protocol_texts,
    decode_json_values,
    uses_json_protocol,
)


_DISPLAY_NAMES = {
    "qwen": "Qwen Code",
    "github_copilot": "GitHub Copilot",
    "cursor_agent": "Cursor Agent",
    "kiro": "Kiro",
    "hermes": "Hermes",
}

_SESSION_KEYS = (
    "session_id",
    "sessionId",
    "sessionID",
    "conversation_id",
    "conversationId",
    "chat_id",
    "chatId",
)

_RESUME_HINT_RE = re.compile(
    r"(?:--resume(?:-id)?(?:=|\s+)|session(?:[_ -]?id)?\s*[:=]\s*)"
    r"([A-Za-z0-9][A-Za-z0-9._:@/-]{3,199})",
    re.IGNORECASE,
)


def _session_roots(provider: str) -> List[Path]:
    return {
        "qwen": qwen_session_roots,
        "github_copilot": github_copilot_session_roots,
        "cursor_agent": cursor_agent_session_roots,
        "kiro": kiro_session_roots,
    }[provider]()


def _walk_session_ids(value: Any, *, depth: int = 0) -> Iterable[str]:
    if depth > 7:
        return
    if isinstance(value, list):
        for item in value:
            yield from _walk_session_ids(item, depth=depth + 1)
        return
    if not isinstance(value, dict):
        return
    for key in _SESSION_KEYS:
        candidate = str(value.get(key) or "").strip()
        if candidate:
            yield candidate
    event_type = str(value.get("type") or value.get("event") or value.get("subtype") or "").lower()
    if any(marker in event_type for marker in ("session", "conversation", "init")):
        candidate = str(value.get("id") or "").strip()
        if candidate:
            yield candidate
    for key in ("data", "session", "metadata", "result", "payload", "message"):
        nested = value.get(key)
        if isinstance(nested, (dict, list)):
            yield from _walk_session_ids(nested, depth=depth + 1)


def _structured_session_id(values: Iterable[Any], stdout: str, stderr: str) -> str:
    for value in values:
        for candidate in _walk_session_ids(value):
            if candidate:
                return candidate
    match = _RESUME_HINT_RE.search(f"{stdout}\n{stderr}")
    return str(match.group(1) if match else "").strip().rstrip(".,;)")


def _configured_binary(command_args: List[str], cfg: Dict[str, Any]) -> List[str]:
    args = list(command_args or [])
    configured = str(cfg.get("binaryPath") or "").strip()
    if not args or not configured:
        return args
    try:
        path = Path(configured).expanduser()
        if path.is_file():
            args[0] = str(path)
    except OSError:
        pass
    return args


def _parse_session_list(text: str) -> List[str]:
    values = decode_json_values(text)
    found: List[str] = []
    seen: Set[str] = set()

    def walk_listing(value: Any) -> None:
        if isinstance(value, list):
            for item in value:
                walk_listing(item)
            return
        if not isinstance(value, dict):
            return
        candidate = str(
            value.get("session_id")
            or value.get("sessionId")
            or value.get("conversation_id")
            or value.get("conversationId")
            or value.get("id")
            or ""
        ).strip()
        if candidate and candidate not in seen:
            seen.add(candidate)
            found.append(candidate)
        for nested in value.values():
            if isinstance(nested, (dict, list)):
                walk_listing(nested)

    for value in values:
        walk_listing(value)
    return found


def _list_provider_sessions(provider: str, cfg: Dict[str, Any], env_map: Dict[str, str]) -> List[str]:
    # Copilot documents a stable per-session directory; reading directory names
    # is more reliable and cheaper than launching an interactive picker.
    if provider == "github_copilot":
        found: List[tuple[float, str]] = []
        for root in _session_roots(provider):
            if not root.is_dir():
                continue
            try:
                children = list(root.iterdir())
            except OSError:
                continue
            for child in children:
                try:
                    if child.is_dir():
                        found.append((child.stat().st_mtime, child.name))
                except OSError:
                    continue
        found.sort(reverse=True)
        return [item[1] for item in found]

    template = str(cfg.get("sessionListCommandTemplate") or "").strip()
    if not template:
        return []
    command_args, stdin_text = render_command_args(template, prompt="", schema={})
    command_args = _configured_binary(command_args, cfg)
    result = run_cli(
        command_args=command_args,
        timeout_sec=min(30, max(5, int(cfg.get("timeoutSec") or 30))),
        workdir=str(cfg.get("workdir") or "PROJECT"),
        env=env_map,
        stdin_text=stdin_text,
    )
    return _parse_session_list(str(result.get("stdout") or "")) if result.get("success") else []


def _message_from_values(provider: str, values: List[Any], stdout: str, protocol: bool) -> str:
    texts = collect_protocol_texts(provider, values)
    normal = [text for text in texts if not text.startswith("错误：")]
    if normal:
        return normal[-1]
    if texts:
        return texts[-1]
    return "" if protocol else stdout.strip()


def run_resumable_cli(
    provider: str,
    *,
    prompt: str,
    provider_cfg: Dict[str, Any],
    session_state: Dict[str, Any] | None = None,
    on_output: Callable[[str, str], None] | None = None,
) -> Dict[str, Any]:
    cfg = provider_cfg if isinstance(provider_cfg, dict) else {}
    state = session_state if isinstance(session_state, dict) else {}
    label = _DISPLAY_NAMES.get(provider, provider)
    env_map, missing_required = resolve_tool_env(cfg)
    if missing_required:
        return {
            "success": False,
            "message": f"{label} missing env: {', '.join(missing_required)}",
            "steps": [],
            "source": f"delegate_agent.{provider}",
            "result": {"missing_env": missing_required},
        }

    native_session_id = str(state.get("native_session_id") or "").strip()
    planned_session_id = str(uuid.uuid4()) if provider == "github_copilot" and not native_session_id else ""
    template_key = "resumeCommandTemplate" if native_session_id else "commandTemplate"
    template = str(cfg.get(template_key) or "").strip()
    if not template:
        return {
            "success": False,
            "message": f"{label} command template is not configured.",
            "steps": [],
            "source": f"delegate_agent.{provider}",
            "result": {"returncode": -1},
        }

    thread_dir = str(state.get("thread_dir") or "").strip()
    workspace_dir = str(state.get("workspace_dir") or "").strip()
    extra_vars = dict(cfg.get("templateVars") or {}) if isinstance(cfg.get("templateVars"), dict) else {}
    if thread_dir:
        extra_vars["THREAD_DIR"] = thread_dir
    if workspace_dir:
        extra_vars["WORKSPACE_DIR"] = workspace_dir
    command_args, stdin_text = render_command_args(
        template,
        prompt=prompt,
        schema={},
        session_id=native_session_id or planned_session_id,
        extra_vars=extra_vars,
    )
    command_args = _configured_binary(command_args, cfg)
    if cfg.get("model"):
        command_args = upsert_option_with_value(
            command_args,
            "--model",
            str(cfg.get("model") or ""),
            after="chat" if provider == "kiro" else "",
        )

    protocol = uses_json_protocol(command_args, provider)
    before_ids: Set[str] = set()
    if not native_session_id and provider == "kiro":
        before_ids = set(_list_provider_sessions(provider, cfg, env_map))
    terminal_sink = DialogueTerminalSink(provider, on_output, protocol=protocol)
    result = run_cli(
        command_args=command_args,
        timeout_sec=int(cfg.get("timeoutSec") or 900),
        workdir=workspace_dir or str(cfg.get("workdir") or "PROJECT"),
        env=env_map,
        stdin_text=stdin_text,
        on_output=terminal_sink,
    )
    terminal_sink.finish()
    stdout = str(result.get("stdout") or "")
    stderr = str(result.get("stderr") or "")
    values = decode_json_values(stdout) if protocol else []
    blocked_reason = policy_block_reason(stdout, stderr)
    ok = bool(result.get("success")) and not blocked_reason

    structured_id = _structured_session_id(values, stdout, stderr)
    list_id = ""
    if provider == "kiro" and not native_session_id and not structured_id:
        after_ids = _list_provider_sessions(provider, cfg, env_map)
        list_id = next((sid for sid in after_ids if sid not in before_ids), "")
    authoritative_id = structured_id or (planned_session_id if ok else "") or list_id or native_session_id
    if authoritative_id:
        # Do not run a generic UUID regex over the full protocol stream here:
        # Qwen/Cursor events also contain message/request UUIDs.  A named
        # session field or an explicit resume id is the authoritative value.
        captured = {
            "native_session_id": authoritative_id,
            "source": (
                "protocol" if structured_id
                else "planned" if planned_session_id and authoritative_id == planned_session_id
                else "session_list" if list_id
                else "native"
            ),
            "path": "",
        }
    else:
        # Never guess from an arbitrary UUID or newest file.  A missing ID is a
        # binding failure, which is safer than opening the wrong conversation.
        captured = {"native_session_id": "", "source": "none", "path": ""}
    session_id = str(captured.get("native_session_id") or "").strip()
    message = _message_from_values(provider, values, stdout, protocol)
    binding_required = bool(cfg.get("requireSessionBinding", True))
    binding_failed = ok and binding_required and not session_id
    if blocked_reason:
        message = f"CLI blocked by unattended policy: {blocked_reason}"
    elif binding_failed:
        message = (
            f"{label} 已结束后台执行，但没有返回可恢复的 session ID；"
            "为避免把无法进入 TUI 的任务标成成功，本次按会话绑定失败处理。"
        )
    elif not message:
        message = str(result.get("message") or f"{label} completed")

    return {
        "success": ok and not binding_failed,
        "message": message,
        "steps": [],
        "source": f"delegate_agent.{provider}",
        "result": {
            "command_args": result.get("command_args") or command_args,
            "returncode": result.get("returncode"),
            "duration_ms": result.get("duration_ms"),
            "stdout": stdout[:6000],
            "stderr": stderr[:4000],
            "session_id": session_id,
            "session_id_source": str(captured.get("source") or ("protocol" if structured_id else "session_list" if list_id else "none")),
            "session_id_path": str(captured.get("path") or ""),
            "status": (
                "session_binding_failed" if binding_failed
                else "blocked_by_policy" if blocked_reason
                else "completed" if ok
                else "failed"
            ),
            "policy_reason": blocked_reason or None,
        },
    }


def run_qwen(**kwargs: Any) -> Dict[str, Any]:
    return run_resumable_cli("qwen", **kwargs)


def run_github_copilot(**kwargs: Any) -> Dict[str, Any]:
    return run_resumable_cli("github_copilot", **kwargs)


def run_cursor_agent(**kwargs: Any) -> Dict[str, Any]:
    return run_resumable_cli("cursor_agent", **kwargs)


def run_kiro(**kwargs: Any) -> Dict[str, Any]:
    return run_resumable_cli("kiro", **kwargs)


def run_hermes(**kwargs: Any) -> Dict[str, Any]:
    return run_resumable_cli("hermes", **kwargs)
