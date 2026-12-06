from __future__ import annotations

import time
from typing import Any, Callable, Dict, List

from .common import (
    has_option,
    inject_add_dir,
    render_command_args,
    policy_block_reason,
    resolve_tool_env,
    run_cli,
    try_parse_json,
    unattended_mode_enabled,
    upsert_option_with_value,
)
from server.app.core_tool.delegate_agent.native_session import capture_native_session_id
from .session_probe import (
    claude_session_roots,
    detect_session_id_by_mtime,
    extract_uuid_session_id,
)
from .terminal_protocol import (
    DialogueTerminalSink,
    collect_protocol_texts,
    decode_json_values,
    uses_json_protocol,
)

_REPORT_SECTION_FIELDS = [
    "completion_status",
    "task_summary",
    "actions_taken",
    "files_read",
    "files_changed",
    "files_created",
    "deliverables",
    "commands_and_validation",
    "risks_or_unresolved_issues",
    "recommended_next_steps",
    "key_decisions",
    "effective_practices",
    "innovations",
    "user_preference_signals",
    "reusable_lessons",
]

CLAUDE_RESULT_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "completion_status": {
            "type": "string",
            "description": "One of: completed, partial, failed",
        },
        "task_summary": {
            "type": "string",
            "description": "What was requested and what was actually completed.",
        },
        "actions_taken": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Key analysis, commands, code changes, or execution steps.",
        },
        "files_read": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Exact file paths the agent read.",
        },
        "files_changed": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Exact file paths the agent modified.",
        },
        "files_created": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Exact file paths the agent created.",
        },
        "deliverables": {
            "type": "array",
            "maxItems": 2,
            "items": {"type": "string"},
            "description": "Only key results worth finding or reusing later. Each item includes the real path or result name and its purpose; omit temporary files.",
        },
        "commands_and_validation": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Commands run, tests executed, and their outcome.",
        },
        "risks_or_unresolved_issues": {
            "type": "array",
            "maxItems": 2,
            "items": {"type": "string"},
            "description": "Only observed material risks or blockers. State trigger, impact, and mitigation or current status; omit harmless warnings.",
        },
        "recommended_next_steps": {
            "type": "array",
            "maxItems": 2,
            "items": {"type": "string"},
            "description": "Only unfinished project items. State the next action and the condition for starting it; omit generic suggestions.",
        },
        "key_decisions": {
            "type": "array", "maxItems": 2, "items": {"type": "string"},
            "description": "Only material choices. Each item states the choice, reason, and impact or tradeoff; omit routine implementation steps.",
        },
        "effective_practices": {
            "type": "array", "maxItems": 2, "items": {"type": "string"},
            "description": "Only methods proven effective in this task. State method, verification evidence, and applicable conditions.",
        },
        "innovations": {
            "type": "array", "maxItems": 2, "items": {"type": "string"},
            "description": "Only non-obvious reusable solutions. State the solution, problem solved, and demonstrated benefit.",
        },
        "user_preference_signals": {
            "type": "array", "maxItems": 2, "items": {"type": "string"},
            "description": "Only preferences or evaluations explicitly stated by the user, including their scope. Never infer a preference.",
        },
        "reusable_lessons": {
            "type": "array", "maxItems": 2, "items": {"type": "string"},
            "description": "Only transferable lessons. State the situation and what should be done next time; omit logs, status, and generic advice.",
        },
    },
    "required": ["completion_status", "task_summary"],
}


def run_claude(
    *,
    prompt: str,
    provider_cfg: Dict[str, Any],
    session_state: Dict[str, Any] | None = None,
    result_schema: Dict[str, Any] | None = None,
    report_fields: List[str] | None = None,
    on_output: Callable[[str, str], None] | None = None,
) -> Dict[str, Any]:
    cfg = provider_cfg if isinstance(provider_cfg, dict) else {}
    state = session_state if isinstance(session_state, dict) else {}
    env_map, missing_required = resolve_tool_env(cfg)
    if missing_required:
        return {
            "success": False,
            "message": f"Claude missing env: {', '.join(missing_required)}",
            "steps": [],
            "source": "delegate_agent.claude",
            "result": {
                "missing_env": missing_required,
            },
        }

    selected_model = str(cfg.get("model") or "").strip()
    base_url = str(env_map.get("ANTHROPIC_BASE_URL") or "").strip().lower()
    if base_url and "anthropic.com" not in base_url:
        # Third-party Claude-compatible endpoints (including CC Switch) expect
        # Claude Code's public aliases.  Translate a configured upstream model
        # back to the alias whose ANTHROPIC_DEFAULT_* variable points to it.
        aliases = ("sonnet", "opus", "haiku")
        mapped_aliases = {
            str(env_map.get(f"ANTHROPIC_DEFAULT_{alias.upper()}_MODEL") or "").strip(): alias
            for alias in aliases
            if str(env_map.get(f"ANTHROPIC_DEFAULT_{alias.upper()}_MODEL") or "").strip()
        }
        active_model = selected_model or str(env_map.get("ANTHROPIC_MODEL") or "").strip()
        if not active_model:
            # Let Claude Code honor its own settings.json alias when Chaco has
            # no explicit model and the process environment has no override.
            selected_model = ""
        elif active_model not in aliases:
            selected_model = mapped_aliases.get(active_model, "sonnet")
        else:
            selected_model = active_model

    native_session_id = str(state.get("native_session_id") or "").strip()
    command_template = str(
        cfg.get("resumeCommandTemplate") if native_session_id else cfg.get("commandTemplate")
        or ("claude -r {SESSION_ID} -p {PROMPT_STDIN} --output-format json" if native_session_id else "claude -p {PROMPT_STDIN} --output-format json --json-schema {SCHEMA}")
    )
    schema = result_schema if isinstance(result_schema, dict) else CLAUDE_RESULT_SCHEMA
    fields = report_fields if isinstance(report_fields, list) and report_fields else _REPORT_SECTION_FIELDS
    extra_vars = cfg.get("templateVars") if isinstance(cfg.get("templateVars"), dict) else {}
    command_args, stdin_text = render_command_args(
        command_template,
        prompt=prompt,
        schema=schema,
        session_id=native_session_id,
        extra_vars=extra_vars,
    )
    command_args = upsert_option_with_value(command_args, "--model", selected_model)
    command_args = upsert_option_with_value(command_args, "--output-format", "stream-json")
    if not has_option(command_args, "--verbose"):
        command_args.append("--verbose")
    if unattended_mode_enabled(cfg):
        # No provider prompt may be left waiting for a user that the scheduler
        # cannot present.  Allowed tools below still cover normal edit/test
        # work; anything else is denied by Claude rather than blocking.
        if not has_option(command_args, "--permission-prompts"):
            command_args.extend(["--permission-prompts", "none"])
        if bool(cfg.get("restrictedMode", True)) and not has_option(command_args, "--restricted"):
            command_args.append("--restricted")
        if not has_option(command_args, "--allowedTools"):
            allowed_tools = cfg.get("unattendedAllowedTools")
            if isinstance(allowed_tools, list):
                for tool in allowed_tools:
                    value = str(tool or "").strip()
                    if value:
                        command_args.extend(["--allowedTools", value])
    thread_dir = str(state.get("thread_dir") or extra_vars.get("THREAD_DIR") or "").strip()
    workspace_dir = str(state.get("workspace_dir") or extra_vars.get("WORKSPACE_DIR") or "").strip()
    command_args = inject_add_dir(command_args, thread_dir)
    started = time.time()
    terminal_sink = DialogueTerminalSink(
        "claude",
        on_output,
        protocol=uses_json_protocol(command_args, "claude"),
    )
    res = run_cli(
        command_args=command_args,
        timeout_sec=int(cfg.get("timeoutSec") or 300),
        workdir=str(cfg.get("workdir") or "PROJECT"),
        env=env_map,
        stdin_text=stdin_text,
        on_output=terminal_sink,
        # Claude stream-json emits one terminal ``result`` event, then may keep
        # the process alive for telemetry/session flush.  That event is the
        # completion handshake; do not wait for process exit.
        completion_markers=('"type":"result"',),
        completion_grace_sec=3.0,
    )
    terminal_sink.finish()
    stdout = str(res.get("stdout") or "")
    stderr = str(res.get("stderr") or "")
    stream_values = decode_json_values(stdout) if uses_json_protocol(command_args, "claude") else []
    parsed = next(
        (
            item for item in reversed(stream_values)
            if isinstance(item, dict) and str(item.get("type") or "").strip().lower() == "result"
        ),
        None,
    ) or try_parse_json(stdout)
    parsed_session_id = str(parsed.get("session_id") or parsed.get("sessionId") or "").strip() if isinstance(parsed, dict) else ""
    for item in stream_values:
        if isinstance(item, dict) and not parsed_session_id:
            parsed_session_id = str(item.get("session_id") or item.get("sessionId") or "").strip()

    report: Dict[str, Any] = {}
    if isinstance(parsed, dict):
        structured_output = parsed.get("structured_output")
        report_source = structured_output if isinstance(structured_output, dict) else parsed
        for field in fields:
            value = report_source.get(field)
            if value is not None:
                report[field] = value
        parsed_session_id = parsed_session_id or str(parsed.get("session_id") or parsed.get("sessionId") or "").strip()

    stream_texts = collect_protocol_texts("claude", stream_values)
    assistant_text = next((text for text in reversed(stream_texts) if not text.startswith("错误：")), "")
    if report.get("task_summary") and isinstance(report["task_summary"], str):
        message = report["task_summary"].strip()
    elif parsed and isinstance(parsed.get("summary"), str):
        message = parsed.get("summary", "").strip()
    elif parsed and isinstance(parsed.get("result"), str):
        message = parsed.get("result", "").strip()
    elif assistant_text:
        message = assistant_text
    else:
        message = stream_texts[-1] if stream_texts else ""
        if not message:
            message = (stdout.strip() if not uses_json_protocol(command_args, "claude") else "") or str(res.get("message") or "")
    terminal_result = bool(
        isinstance(parsed, dict)
        and str(parsed.get("type") or "").strip().lower() == "result"
        and str(parsed.get("subtype") or "").strip().lower() not in {"error", "failed"}
    )
    blocked_reason = policy_block_reason(stdout, stderr)
    # A successful terminal result is authoritative.  Tool output earlier in
    # the stream may contain a denied command; that does not invalidate a
    # completed task whose result event says success.
    if terminal_result:
        blocked_reason = ""
    if blocked_reason:
        message = f"CLI blocked by unattended policy: {blocked_reason}"

    captured = capture_native_session_id(
        existing_id=parsed_session_id or native_session_id,
        thread_dir=thread_dir,
        workspace_dir=workspace_dir,
        stdout=stdout,
        stderr=stderr,
        # Never infer a session from the global provider session directory:
        # another role may own the newest session.
        mtime_fallback=None,
    )
    parsed_session_id = str(captured.get("native_session_id") or parsed_session_id or native_session_id)

    return {
        "success": (bool(res.get("success")) or terminal_result) and not bool(blocked_reason),
        "message": message,
        "steps": [],
        "source": "delegate_agent.claude",
        "result": {
            "command_args": res.get("command_args") or command_args,
            "returncode": res.get("returncode"),
            "duration_ms": res.get("duration_ms"),
            "parsed_json": parsed if isinstance(parsed, dict) else {},
            "stdout": stdout[:6000],
            "stderr": stderr[:4000],
            "session_id": parsed_session_id,
            "session_id_source": str(captured.get("source") or "none"),
            "session_id_path": str(captured.get("path") or ""),
            "report": report if report else None,
            "usage": dict(parsed.get("usage") or {}) if isinstance(parsed, dict) and isinstance(parsed.get("usage"), dict) else {},
            "status": "blocked_by_policy" if blocked_reason else ("completed" if res.get("success") else "failed"),
            "policy_reason": blocked_reason or None,
        },
    }
