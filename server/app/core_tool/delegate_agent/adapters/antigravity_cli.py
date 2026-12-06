from __future__ import annotations

import json
from typing import Any, Callable, Dict

from .common import (
    has_option,
    inject_add_dir,
    render_command_args,
    remove_flag,
    policy_block_reason,
    resolve_tool_env,
    run_cli,
    upsert_option_with_value,
    try_parse_json,
    unattended_mode_enabled,
)
from .session_probe import antigravity_binary_candidates
from server.app.core_tool.delegate_agent.native_session import capture_native_session_id
from .terminal_protocol import (
    DialogueTerminalSink,
    collect_protocol_texts,
    decode_json_values,
    uses_json_protocol,
)


_DEFAULT_NEW = (
    "agy --output-format stream-json --add-dir {WORKSPACE_DIR} "
    "--sandbox --print-timeout 15m -p {PROMPT}"
)
_DEFAULT_RESUME = (
    "agy --conversation {SESSION_ID} --output-format stream-json --add-dir {WORKSPACE_DIR} "
    "--sandbox --print-timeout 15m -p {PROMPT}"
)


def _resolve_agy_bin(command_args: list[str]) -> list[str]:
    args = list(command_args or [])
    if not args:
        return args
    name = str(args[0] or "").strip()
    if name not in {"agy", "antigravity"}:
        return args
    candidates = antigravity_binary_candidates()
    if candidates:
        args[0] = str(candidates[0])
    return args


def _parse_envelope(stdout: str) -> Dict[str, Any]:
    payload = try_parse_json(stdout) or {}
    if payload:
        return payload
    # Last JSON object in mixed stdout.
    raw = str(stdout or "").strip()
    if "{" in raw:
        try:
            return json.loads(raw[raw.rfind("{") :])
        except Exception:
            return {}
    return {}


def run_antigravity(
    *, prompt: str, provider_cfg: Dict[str, Any], session_state: Dict[str, Any] | None = None,
    on_output: Callable[[str, str], None] | None = None,
) -> Dict[str, Any]:
    cfg = provider_cfg if isinstance(provider_cfg, dict) else {}
    state = session_state if isinstance(session_state, dict) else {}
    env_map, missing_required = resolve_tool_env(cfg)
    if missing_required:
        return {
            "success": False,
            "message": f"Antigravity missing env: {', '.join(missing_required)}",
            "steps": [],
            "source": "delegate_agent.antigravity",
            "result": {"missing_env": missing_required},
        }

    native_session_id = str(state.get("native_session_id") or "").strip()
    command_template = str(cfg.get("commandTemplate") or _DEFAULT_NEW)
    if native_session_id:
        command_template = str(cfg.get("resumeCommandTemplate") or _DEFAULT_RESUME)
    extra_vars = dict(cfg.get("templateVars") or {}) if isinstance(cfg.get("templateVars"), dict) else {}
    workspace_dir = str(state.get("workspace_dir") or extra_vars.get("WORKSPACE_DIR") or "").strip()
    thread_dir = str(state.get("thread_dir") or extra_vars.get("THREAD_DIR") or workspace_dir).strip()
    if workspace_dir:
        extra_vars.setdefault("WORKSPACE_DIR", workspace_dir)
    if thread_dir:
        extra_vars.setdefault("THREAD_DIR", thread_dir)

    command_args, stdin_text = render_command_args(
        command_template,
        prompt=prompt,
        schema={},
        session_id=native_session_id,
        extra_vars=extra_vars,
    )
    command_args = upsert_option_with_value(command_args, "--model", str(cfg.get("model") or ""))
    command_args = upsert_option_with_value(command_args, "--output-format", "stream-json")
    command_args = _resolve_agy_bin(command_args)
    if unattended_mode_enabled(cfg) and not bool(cfg.get("allowFullAutoPermissions")):
        # In headless mode an unapproved tool is soft-denied instead of
        # prompting.  Keep terminal sandboxing enabled and rely on the user's
        # scoped settings.json allow/deny rules for normal build commands.
        command_args = remove_flag(command_args, "--dangerously-skip-permissions")
        if not has_option(command_args, "--sandbox"):
            command_args.append("--sandbox")
    if workspace_dir:
        command_args = inject_add_dir(command_args, workspace_dir)
    if thread_dir and thread_dir != workspace_dir:
        command_args = inject_add_dir(command_args, thread_dir)

    timeout_sec = int(cfg.get("timeoutSec") or 900)
    terminal_sink = DialogueTerminalSink(
        "antigravity",
        on_output,
        protocol=uses_json_protocol(command_args, "antigravity"),
    )
    res = run_cli(
        command_args=command_args,
        timeout_sec=timeout_sec,
        workdir=str(cfg.get("workdir") or workspace_dir or "PROJECT"),
        env=env_map,
        stdin_text=stdin_text,
        on_output=terminal_sink,
    )
    terminal_sink.finish()
    stdout = str(res.get("stdout") or "")
    stderr = str(res.get("stderr") or "")
    stream_values = decode_json_values(stdout) if uses_json_protocol(command_args, "antigravity") else []
    envelope = next(
        (
            item for item in reversed(stream_values)
            if isinstance(item, dict) and (
                str(item.get("type") or "").strip().lower() == "result" or "response" in item
            )
        ),
        None,
    ) or _parse_envelope(stdout)
    conversation_id = ""
    for item in stream_values:
        if not isinstance(item, dict):
            continue
        conversation_id = conversation_id or str(
            item.get("conversation_id") or item.get("session_id") or item.get("sessionId") or ""
        ).strip()
    conversation_id = conversation_id or str(envelope.get("conversation_id") or envelope.get("session_id") or "").strip()
    stream_texts = [text for text in collect_protocol_texts("antigravity", stream_values) if not text.startswith("错误：")]
    delta_parts = [
        str(item.get("content") or item.get("text") or "")
        for item in stream_values
        if isinstance(item, dict)
        and str(item.get("type") or "").strip().lower() == "message"
        and str(item.get("role") or "").strip().lower() == "assistant"
        and bool(item.get("delta"))
    ]
    has_delta_messages = any(
        isinstance(item, dict)
        and str(item.get("type") or "").strip().lower() == "message"
        and str(item.get("role") or "").strip().lower() == "assistant"
        and bool(item.get("delta"))
        for item in stream_values
    )
    response_text = ("".join(delta_parts) if has_delta_messages else (stream_texts[-1] if stream_texts else "")).strip()
    response_text = response_text or str(envelope.get("response") or "").strip()
    status = str(envelope.get("status") or "").strip().upper()
    captured = capture_native_session_id(
        existing_id=native_session_id or conversation_id,
        thread_dir=thread_dir,
        workspace_dir=workspace_dir,
        stdout=stdout,
        stderr=stderr,
    )
    session_id = conversation_id or str(captured.get("native_session_id") or native_session_id)
    ok = bool(res.get("success"))
    if envelope:
        ok = status in {"", "SUCCESS"} and ok
    protocol_texts = collect_protocol_texts("antigravity", stream_values)
    message = response_text or (protocol_texts[-1] if protocol_texts else "")
    if not message:
        message = (stdout.strip() if not uses_json_protocol(command_args, "antigravity") else "") or str(res.get("message") or "")
    if envelope.get("error"):
        message = str(envelope.get("error"))
        ok = False
    blocked_reason = policy_block_reason(stdout, stderr)
    if blocked_reason:
        message = f"CLI blocked by unattended policy: {blocked_reason}"
        ok = False
    return {
        "success": ok,
        "message": message,
        "steps": [],
        "source": "delegate_agent.antigravity",
        "result": {
            "command_args": res.get("command_args") or command_args,
            "returncode": res.get("returncode"),
            "duration_ms": res.get("duration_ms"),
            "stdout": stdout[:6000],
            "stderr": stderr[:4000],
            "session_id": session_id,
            "session_id_source": "conversation_id" if conversation_id else str(captured.get("source") or "none"),
            "status": "BLOCKED_BY_POLICY" if blocked_reason else (status or ("SUCCESS" if ok else "ERROR")),
            "num_turns": envelope.get("num_turns"),
            "usage": dict(envelope.get("stats") or envelope.get("usage") or {}) if isinstance(envelope.get("stats") or envelope.get("usage"), dict) else {},
            "policy_reason": blocked_reason or None,
        },
    }
