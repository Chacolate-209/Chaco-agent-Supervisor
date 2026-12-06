from __future__ import annotations

import json
import time
from typing import Any, Callable, Dict, List, Set

from .common import inject_add_dir, inject_after_subcommand, policy_block_reason, render_command_args, resolve_tool_env, run_cli, unattended_mode_enabled, upsert_option_with_value
from .session_probe import detect_session_id_by_mtime, extract_uuid_session_id, opencode_session_roots
from server.app.core_tool.delegate_agent.native_session import capture_native_session_id
from .terminal_protocol import (
    DialogueTerminalSink,
    collect_protocol_texts,
    decode_json_values,
    uses_json_protocol,
)


def _list_opencode_session_ids(*, cfg: Dict[str, Any], env_map: Dict[str, str]) -> List[str]:
    session_list_template = str(
        cfg.get("sessionListCommandTemplate")
        or "opencode session list --format json --max-count 10"
    ).strip()
    if not session_list_template:
        return []
    command_args, stdin_text = render_command_args(
        session_list_template,
        prompt="",
        schema={},
        extra_vars=cfg.get("templateVars") if isinstance(cfg.get("templateVars"), dict) else {},
    )
    probe = run_cli(
        command_args=command_args,
        timeout_sec=max(5, int(cfg.get("timeoutSec") or 300)),
        workdir=str(cfg.get("workdir") or "PROJECT"),
        env=env_map,
        stdin_text=stdin_text,
    )
    if not probe.get("success"):
        return []
    raw = str(probe.get("stdout") or "").strip()
    # The Windows npm shim prints "Active code page: 65001" before the JSON.
    # Parse from the first bracket instead of assuming a pure JSON document.
    start = raw.find("[")
    try:
        parsed = json.loads(raw[start:] if start >= 0 else (raw or "[]"))
    except Exception:
        parsed = []
    if isinstance(parsed, list):
        items = parsed
    elif isinstance(parsed, dict) and isinstance(parsed.get("sessions"), list):
        items = parsed.get("sessions")
    else:
        items = []
    out: List[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        for key in ("id", "session_id", "sessionId"):
            value = str(item.get(key) or "").strip()
            if value:
                out.append(value)
                break
    return out


def _detect_latest_opencode_session(
    *,
    cfg: Dict[str, Any],
    env_map: Dict[str, str],
    before_ids: Set[str] | None = None,
    after_mtime: float = 0.0,
) -> str:
    """Prefer newly appeared list ids; fallback to mtime filesystem probe."""
    before = before_ids if isinstance(before_ids, set) else set()
    after_ids = _list_opencode_session_ids(cfg=cfg, env_map=env_map)
    for sid in after_ids:
        if sid and sid not in before:
            return sid
    # mtime window on local opencode data dirs
    fs_id = detect_session_id_by_mtime(
        roots=opencode_session_roots(),
        patterns=("*.jsonl", "*.json"),
        after_mtime=float(after_mtime or 0.0),
    )
    if fs_id:
        return fs_id
    return after_ids[0] if after_ids else ""


def run_opencode(
    *, prompt: str, provider_cfg: Dict[str, Any], session_state: Dict[str, Any] | None = None,
    on_output: Callable[[str, str], None] | None = None,
) -> Dict[str, Any]:
    cfg = provider_cfg if isinstance(provider_cfg, dict) else {}
    state = session_state if isinstance(session_state, dict) else {}
    env_map, missing_required = resolve_tool_env(cfg)
    if missing_required:
        return {
            "success": False,
            "message": f"OpenCode missing env: {', '.join(missing_required)}",
            "steps": [],
            "source": "delegate_agent.opencode",
            "result": {
                "missing_env": missing_required,
            },
        }

    native_session_id = str(state.get("native_session_id") or "").strip()
    command_template = str(cfg.get("commandTemplate") or "opencode run {PROMPT}")
    if native_session_id:
        command_template = str(cfg.get("resumeCommandTemplate") or "opencode run --session {SESSION_ID} {PROMPT}")
    extra_vars = cfg.get("templateVars") if isinstance(cfg.get("templateVars"), dict) else {}
    command_args, stdin_text = render_command_args(
        command_template,
        prompt=prompt,
        schema={},
        session_id=native_session_id,
        extra_vars=extra_vars,
    )
    command_args = upsert_option_with_value(command_args, "--model", str(cfg.get("model") or ""), after="run")
    command_args = upsert_option_with_value(command_args, "--format", "json", after="run")
    # OpenCode's --auto auto-approves only requests not covered by an
    # explicit deny rule.  Keep deny rules in its permission configuration so
    # unattended scheduling remains useful without turning into full access.
    if unattended_mode_enabled(cfg):
        command_args = inject_after_subcommand(command_args, "run", ["--auto"])
    thread_dir = str(state.get("thread_dir") or extra_vars.get("THREAD_DIR") or "").strip()
    workspace_dir = str(state.get("workspace_dir") or extra_vars.get("WORKSPACE_DIR") or "").strip()
    # opencode has no --add-dir flag (v2.4.x), so its cwd *is* the only place it
    # will naturally write.  Run it inside the conversation workspace instead of
    # the server's own directory.
    configured_workdir = str(cfg.get("workdir") or "").strip()
    run_workdir = (
        configured_workdir
        if configured_workdir and configured_workdir.upper() != "PROJECT"
        else (workspace_dir or "PROJECT")
    )
    cfg = {**cfg, "workdir": run_workdir}
    before_ids: Set[str] = set()
    if not native_session_id:
        before_ids = set(_list_opencode_session_ids(cfg=cfg, env_map=env_map))
    started = time.time()
    terminal_sink = DialogueTerminalSink(
        "opencode",
        on_output,
        protocol=uses_json_protocol(command_args, "opencode"),
    )
    res = run_cli(
        command_args=command_args,
        timeout_sec=int(cfg.get("timeoutSec") or 300),
        workdir=str(cfg.get("workdir") or "PROJECT"),
        env=env_map,
        stdin_text=stdin_text,
        on_output=terminal_sink,
    )
    terminal_sink.finish()
    stdout = str(res.get("stdout") or "")
    stderr = str(res.get("stderr") or "")
    stream_values = decode_json_values(stdout) if uses_json_protocol(command_args, "opencode") else []
    stream_texts = collect_protocol_texts("opencode", stream_values)
    assistant_text = next((text for text in reversed(stream_texts) if not text.startswith("错误：")), "")
    message = assistant_text or (stream_texts[-1] if stream_texts else "")
    if not message:
        message = (stdout.strip() if not uses_json_protocol(command_args, "opencode") else "") or str(res.get("message") or "")
    blocked_reason = policy_block_reason(stdout, stderr)
    if blocked_reason:
        message = f"CLI blocked by unattended policy: {blocked_reason}"
    stream_session_id = ""
    usage: Dict[str, Any] = {}
    for event in stream_values:
        if not isinstance(event, dict):
            continue
        stream_session_id = stream_session_id or str(event.get("sessionID") or event.get("session_id") or "").strip()
        if str(event.get("type") or "").strip().lower() == "step_finish":
            part = event.get("part") if isinstance(event.get("part"), dict) else {}
            if isinstance(part.get("tokens"), dict):
                tokens = dict(part.get("tokens") or {})
                cache = tokens.get("cache") if isinstance(tokens.get("cache"), dict) else {}
                usage = {
                    "input_tokens": tokens.get("input") or 0,
                    "output_tokens": tokens.get("output") or 0,
                    "reasoning_output_tokens": tokens.get("reasoning") or 0,
                    "cached_input_tokens": cache.get("read") or 0,
                    "cache_write_input_tokens": cache.get("write") or 0,
                }
    captured = capture_native_session_id(
        existing_id=stream_session_id or native_session_id,
        thread_dir=thread_dir,
        workspace_dir=workspace_dir,
        stdout=stdout,
        stderr=stderr,
        # Never infer a session from the global provider session directory:
        # another role may own the newest session.
        mtime_fallback=None,
    )
    detected_session_id = str(captured.get("native_session_id") or native_session_id)
    return {
        "success": bool(res.get("success")) and not bool(blocked_reason),
        "message": message,
        "steps": [],
        "source": "delegate_agent.opencode",
        "result": {
            "command_args": res.get("command_args") or command_args,
            "returncode": res.get("returncode"),
            "duration_ms": res.get("duration_ms"),
            "stdout": stdout[:6000],
            "stderr": stderr[:4000],
            "session_id": detected_session_id,
            "model": str(cfg.get("model") or ""),
            "session_id_source": str(captured.get("source") or "none"),
            "session_id_path": str(captured.get("path") or ""),
            "usage": usage,
            "status": "blocked_by_policy" if blocked_reason else ("completed" if res.get("success") else "failed"),
            "policy_reason": blocked_reason or None,
        },
    }
