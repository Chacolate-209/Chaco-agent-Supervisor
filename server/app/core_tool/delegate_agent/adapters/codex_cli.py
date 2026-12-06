from __future__ import annotations

import ast
import re
import time
from typing import Any, Callable, Dict

from .common import (
    inject_add_dir,
    inject_after_subcommand,
    policy_block_reason,
    remove_option_with_value,
    render_command_args,
    resolve_tool_env,
    run_cli,
    unattended_mode_enabled,
    upsert_option_with_value,
)
from .session_probe import (
    codex_session_roots,
    detect_session_id_by_mtime,
    extract_uuid_session_id,
)
from server.app.core_tool.delegate_agent.native_session import capture_native_session_id
from .terminal_protocol import (
    DialogueTerminalSink,
    collect_protocol_texts,
    decode_json_values,
    uses_json_protocol,
)


CODEX_RESULT_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "actions": {"type": "array", "items": {"type": "string"}},
        "outputs": {"type": "array", "items": {"type": "string"}},
        "risks": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["summary"],
}


def detect_codex_session_id(*, after_mtime: float = 0.0, prefer_newer_than: float = 0.0) -> str:
    """Best-effort: newest ~/.codex/sessions rollout after run started."""
    threshold = max(float(after_mtime or 0.0), float(prefer_newer_than or 0.0))
    return detect_session_id_by_mtime(
        roots=codex_session_roots(),
        patterns=("rollout-*.jsonl", "*.jsonl"),
        after_mtime=threshold,
    )


def extract_session_id_from_text(text: str) -> str:
    return extract_uuid_session_id(text)


def run_codex(
    *, prompt: str, provider_cfg: Dict[str, Any], session_state: Dict[str, Any] | None = None,
    on_output: Callable[[str, str], None] | None = None,
) -> Dict[str, Any]:
    cfg = provider_cfg if isinstance(provider_cfg, dict) else {}
    state = session_state if isinstance(session_state, dict) else {}
    env_map, missing_required = resolve_tool_env(cfg)
    if missing_required:
        return {
            "success": False,
            "message": f"Codex missing env: {', '.join(missing_required)}",
            "steps": [],
            "source": "delegate_agent.codex",
            "result": {
                "missing_env": missing_required,
            },
        }

    native_session_id = str(state.get("native_session_id") or "").strip()
    # Non-interactive resume (Codex CLI):
    #   codex exec resume <SESSION_ID> "follow-up"
    #   codex exec resume --last "follow-up"
    # New run:
    #   codex exec --sandbox workspace-write --add-dir {WORKSPACE_DIR} {PROMPT_STDIN}
    if native_session_id:
        command_template = str(
            cfg.get("resumeCommandTemplate")
            or "codex exec resume {SESSION_ID} - {PROMPT_STDIN}"
        )
    else:
        command_template = str(
            cfg.get("commandTemplate")
            or "codex exec --sandbox workspace-write --add-dir {WORKSPACE_DIR} {PROMPT_STDIN}"
        )

    extra_vars = cfg.get("templateVars") if isinstance(cfg.get("templateVars"), dict) else {}
    command_args, stdin_text = render_command_args(
        command_template,
        prompt=prompt,
        schema=CODEX_RESULT_SCHEMA,
        session_id=native_session_id,
        extra_vars=extra_vars,
    )
    command_args = upsert_option_with_value(
        command_args,
        "--model",
        str(cfg.get("model") or ""),
        after="resume" if native_session_id else "exec",
    )
    # The JSONL protocol gives us an unambiguous assistant-message event.  Raw
    # events stay in the adapter result; only their dialogue is sent to the UI.
    command_args = inject_after_subcommand(command_args, "exec", ["--json"])
    # A resumed Codex session keeps the original sandbox configuration.
    if not native_session_id and bool(cfg.get("consultationMode")):
        # Consultation is advisory only.  Keep a hard read-only sandbox and
        # never inject the normal unattended workspace-write approval mode.
        command_args = remove_option_with_value(command_args, "--sandbox")
        command_args = [
            item for item in command_args if item != "--approve-for-me"
        ]
        command_args = inject_after_subcommand(
            command_args,
            "exec",
            ["--sandbox", "read-only"],
        )
    elif (
        not native_session_id
        and unattended_mode_enabled(cfg)
        and str(cfg.get("approvalPolicy") or "").strip().lower() != "never"
    ):
        # Current Codex CLI makes --approve-for-me mutually exclusive with an
        # explicit --sandbox.  The former selects its workspace-write review
        # path itself, so remove a legacy sandbox argument before injecting it.
        # A workspace-scoped execution profile sets approvalPolicy=never and
        # keeps the explicit --sandbox workspace-write flag instead.
        command_args = remove_option_with_value(command_args, "--sandbox")
        command_args = inject_after_subcommand(command_args, "exec", ["--approve-for-me"])
    thread_dir = str(state.get("thread_dir") or extra_vars.get("THREAD_DIR") or "").strip()
    workspace_dir = str(state.get("workspace_dir") or extra_vars.get("WORKSPACE_DIR") or "").strip()
    # ``codex exec resume`` does not accept ``--add-dir``.  The native session
    # already owns its cwd and workspace boundary; only new sessions receive
    # the auxiliary thread directory.
    if not native_session_id:
        command_args = inject_add_dir(command_args, thread_dir)

    started = time.time()
    terminal_sink = DialogueTerminalSink(
        "codex",
        on_output,
        protocol=uses_json_protocol(command_args, "codex"),
    )
    res = run_cli(
        command_args=command_args,
        timeout_sec=int(cfg.get("timeoutSec") or 300),
        workdir=str(cfg.get("workdir") or "PROJECT"),
        env=env_map,
        stdin_text=stdin_text,
        on_output=terminal_sink,
        # Codex 0.154 can emit its final turn and then hang while flushing a
        # rollout.  This warning is only written after the terminal event, so
        # it is safe to use as a bounded completion signal for unattended runs.
        completion_markers=(
            "turn.completed",
            "failed to flush rollout after emitting terminal turn event",
        ),
        completion_grace_sec=3.0,
    )
    terminal_sink.finish()
    stdout = str(res.get("stdout") or "")
    stderr = str(res.get("stderr") or "")
    stream_values = decode_json_values(stdout) if uses_json_protocol(command_args, "codex") else []
    stream_texts = collect_protocol_texts("codex", stream_values)
    assistant_text = next((text for text in reversed(stream_texts) if not text.startswith("错误：")), "")
    report = _parse_codex_report(assistant_text or stdout)
    message = assistant_text or (stream_texts[-1] if stream_texts else "")
    if not message:
        message = (stdout.strip() if not uses_json_protocol(command_args, "codex") else "") or str(res.get("message") or "")
    if isinstance(report.get("summary"), str) and report.get("summary"):
        message = str(report.get("summary") or "").strip()
    if "you've hit your usage limit" in message.lower():
        reset_match = re.search(r"try again at ([^.,]+(?:\s[AP]M)?)", message, re.IGNORECASE)
        reset_text = f"，可在 {reset_match.group(1).strip()} 后重试" if reset_match else ""
        message = f"Codex 使用额度已用完{reset_text}。请补充额度或等待额度重置。"
    blocked_reason = policy_block_reason(stdout, stderr)
    if blocked_reason:
        message = f"CLI blocked by unattended policy: {blocked_reason}"

    stream_session_id = ""
    usage: Dict[str, Any] = {}
    for event in stream_values:
        if not isinstance(event, dict):
            continue
        event_type = str(event.get("type") or "").strip().lower()
        if event_type == "thread.started" and not stream_session_id:
            stream_session_id = str(event.get("thread_id") or event.get("threadId") or "").strip()
        elif event_type == "turn.completed" and isinstance(event.get("usage"), dict):
            usage = dict(event.get("usage") or {})
    captured = capture_native_session_id(
        existing_id=stream_session_id or native_session_id,
        thread_dir=thread_dir,
        workspace_dir=workspace_dir,
        stdout=stdout,
        stderr=stderr,
        # Never infer a session from the global ~/.codex session directory:
        # another role (consultation/audit) may have just created the newest
        # session.  Without an owned thread.started/self-report event, the
        # native binding is intentionally left empty.
        mtime_fallback=None,
    )
    detected = str(captured.get("native_session_id") or "")

    return {
        "success": bool(res.get("success")) and not bool(blocked_reason),
        "message": message,
        "steps": [],
        "source": "delegate_agent.codex",
        "result": {
            "command_args": res.get("command_args") or command_args,
            "returncode": res.get("returncode"),
            "duration_ms": res.get("duration_ms"),
            "stdout": stdout[:6000],
            "stderr": stderr[:4000],
            "session_id": detected,
            "session_id_source": str(captured.get("source") or "none"),
            "session_id_path": str(captured.get("path") or ""),
            "report": report if report else None,
            "usage": usage,
            "status": "blocked_by_policy" if blocked_reason else ("completed" if res.get("success") else "failed"),
            "policy_reason": blocked_reason or None,
        },
    }


def _parse_codex_report(text: str) -> Dict[str, Any]:
    raw = str(text or "").strip()
    if not raw:
        return {}

    fields = {
        "completion_status",
        "summary",
        "outputs",
        "files_changed",
        "files_created",
        "commands",
        "blockers",
        "recommended_next_steps",
        "key_decisions",
        "effective_practices",
        "innovations",
        "user_preference_signals",
        "reusable_lessons",
    }
    aliases = {
        "recommended_next_steps": "recommended_next_steps",
        "next_steps": "recommended_next_steps",
        "commands_and_validation": "commands",
        "risks_or_unresolved_issues": "blockers",
    }
    pattern = re.compile(
        r"(?im)^\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*:\s*(.*?)(?=^\s*[a-zA-Z_][a-zA-Z0-9_]*\s*:|\Z)",
        re.DOTALL,
    )
    report: Dict[str, Any] = {}
    for match in pattern.finditer(raw):
        key = aliases.get(match.group(1).strip().lower(), match.group(1).strip().lower())
        if key not in fields:
            continue
        value = match.group(2).strip()
        if key in {"outputs", "files_changed", "files_created", "commands", "blockers", "recommended_next_steps", "key_decisions", "effective_practices", "innovations", "user_preference_signals", "reusable_lessons"}:
            report[key] = _parse_list_value(value)
        else:
            report[key] = value
    return report


def _parse_list_value(value: str) -> list[str]:
    raw = str(value or "").strip()
    if not raw or raw == "[]":
        return []
    try:
        parsed = ast.literal_eval(raw)
    except Exception:
        parsed = None
    if isinstance(parsed, list):
        return [str(item).strip() for item in parsed if str(item).strip()]
    lines = []
    for line in raw.splitlines():
        text = line.strip().lstrip("-*").strip()
        if text:
            lines.append(text)
    return lines
