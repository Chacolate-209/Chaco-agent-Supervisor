"""Run a local coding CLI as the Worker task executor.

The Worker no longer embeds an LLM agent loop.  A task is handed to a CLI the
device owner already installed (DeepSeek Harness, Codex, Claude), which owns its
own model credentials and its own permission model.  This module only knows how
to start one run, read its final message, and stop it.

Everything here is deliberately small: one headless command per CLI, one output
parser, one timeout.  Session resume, JSON schemas and approval policies belong
to the master and are not part of the Worker execution contract.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from chaco_worker import dsh_credentials
from chaco_worker.cli_detect import detect_local_clis, dsh_interactive_profile, dsh_profiles

# Only CLIs with an explicit headless invocation can execute a task.  Other
# discovered CLIs stay available as "open a terminal" targets.
# Ids follow `cli_detect`; `dsh` is accepted as a friendly alias.
EXECUTOR_IDS = ("deepseek_harness", "codex", "claude")
ALIASES = {"dsh": "deepseek_harness", "deepseek-harness": "deepseek_harness"}

_ACTIVE: Dict[str, subprocess.Popen] = {}
_ACTIVE_LOCK = threading.Lock()


class CliError(RuntimeError):
    """A user-facing CLI execution failure."""


def canonical(cli_id: str) -> str:
    text = str(cli_id or "").strip().lower()
    return ALIASES.get(text, text)


@dataclass(frozen=True)
class CliSpec:
    id: str
    label: str
    timeout_sec: int
    note: str = ""
    env: Dict[str, str] = field(default_factory=dict)


SPECS: Dict[str, CliSpec] = {
    "deepseek_harness": CliSpec(
        id="deepseek_harness",
        label="DeepSeek Harness",
        timeout_sec=1800,
        note="dsh --profile headless · workspace-write 权限",
    ),
    "codex": CliSpec(
        id="codex",
        label="Codex",
        timeout_sec=1800,
        note="codex exec · workspace-write 沙箱",
    ),
    "claude": CliSpec(
        id="claude",
        label="Claude Code",
        timeout_sec=1800,
        note="claude -p · acceptEdits 权限",
    ),
}


def _is_windows() -> bool:
    return os.name == "nt"


def _wrap_batch(binary: str, args: List[str]) -> List[str]:
    """``.cmd``/``.bat`` launchers cannot be spawned directly on Windows."""
    suffix = Path(binary).suffix.lower()
    if _is_windows() and suffix in {".cmd", ".bat"}:
        return [os.environ.get("COMSPEC", "cmd.exe"), "/c", binary, *args]
    return [binary, *args]


def _base_env(spec: CliSpec) -> Dict[str, str]:
    # The CLI is a separate program: it gets the owner's environment but never
    # the Worker's own pairing secrets.
    env = {key: value for key, value in os.environ.items() if not key.startswith("CHACO_WORKER_")}
    # A headless CLI must never park on an interactive prompt.  Each supported
    # CLI reads its own variable; unknown variables are ignored by the others.
    if spec.id == "deepseek_harness":
        env.setdefault("DSH_PERMISSION_MODE", "workspace-write")
        # The profile resolves provider keys through apiKeyEnv; DSH's own
        # credential store is not read by a headless process we spawn.
        dsh_credentials.apply_to(env)
    env.setdefault("NO_COLOR", "1")
    env.update({key: str(value) for key, value in spec.env.items()})
    return env


def _dsh_argv(binary: str) -> Tuple[List[str], str]:
    # `dsh --profile headless --json -` reads the task from stdin and prints
    # newline-delimited run events.
    return _wrap_batch(binary, ["--profile", "headless", "--json", "-"]), "stdin"


def _codex_argv(binary: str) -> Tuple[List[str], str]:
    # The job sandbox is a plain directory, not a git checkout.
    return (
        _wrap_batch(
            binary,
            ["exec", "--json", "--sandbox", "workspace-write", "--skip-git-repo-check", "-"],
        ),
        "stdin",
    )


def _claude_argv(binary: str) -> Tuple[List[str], str]:
    return (
        _wrap_batch(
            binary,
            ["-p", "--output-format", "stream-json", "--verbose", "--permission-mode", "acceptEdits"],
        ),
        "stdin",
    )


_BUILDERS = {
    "deepseek_harness": _dsh_argv,
    "codex": _codex_argv,
    "claude": _claude_argv,
}


def _json_lines(text: str) -> List[Dict[str, Any]]:
    events: List[Dict[str, Any]] = []
    for line in str(text or "").splitlines():
        raw = line.strip()
        if not raw.startswith("{"):
            continue
        try:
            value = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if isinstance(value, dict):
            events.append(value)
    return events


def _reason_message(reason: Any) -> str:
    if not isinstance(reason, dict):
        return ""
    error = reason.get("error")
    if isinstance(error, dict):
        return str(error.get("message") or error.get("code") or "").strip()
    return str(reason.get("message") or reason.get("kind") or "").strip()


def _parse_dsh(stdout: str, stderr: str) -> Dict[str, Any]:
    session_id = ""
    final_text = ""
    error_text = ""
    reason: Any = None
    for event in _json_lines(stdout):
        kind = str(event.get("type") or "").strip().lower()
        if kind == "session":
            session_id = str(event.get("sessionId") or session_id)
        elif kind == "final":
            final_text = str(event.get("text") or "")
            reason = event.get("reason")
        elif kind == "status" and str(event.get("phase") or "").strip().lower() == "turn_end":
            reason = reason or event.get("reason")
        elif kind == "error" and not error_text:
            error_text = str(event.get("message") or event.get("text") or "").strip()
    reason_kind = str(reason.get("kind") or "").strip().lower() if isinstance(reason, dict) else ""
    message = str(reason.get("error", {}).get("message") or "") if isinstance(reason, dict) else ""
    text = final_text.strip() or error_text or message or str(stderr or "").strip()
    return {
        "text": text,
        "session_id": session_id,
        "terminal": reason_kind,
        "completed": bool(final_text.strip()) and reason_kind in {"", "completed"},
    }


def _parse_codex(stdout: str, stderr: str) -> Dict[str, Any]:
    text = ""
    session_id = ""
    saw_completed = False
    for event in _json_lines(stdout):
        kind = str(event.get("type") or "").strip().lower()
        if kind == "thread.started":
            session_id = str(event.get("thread_id") or event.get("threadId") or session_id)
        elif kind == "turn.completed":
            saw_completed = True
        elif kind == "item.completed":
            item = event.get("item") if isinstance(event.get("item"), dict) else {}
            if str(item.get("type") or "") == "agent_message" and str(item.get("text") or "").strip():
                text = str(item.get("text") or "")
        elif kind == "error":
            text = text or str(event.get("message") or "").strip()
        # Older Codex builds wrap the event in `msg`.
        msg = event.get("msg") if isinstance(event.get("msg"), dict) else {}
        if str(msg.get("type") or "") == "agent_message" and str(msg.get("message") or "").strip():
            text = str(msg.get("message") or "")
    return {
        "text": text.strip() or str(stderr or "").strip(),
        "session_id": session_id,
        "terminal": "completed" if saw_completed else "",
        "completed": bool(text.strip()) and saw_completed,
    }


def _parse_claude(stdout: str, stderr: str) -> Dict[str, Any]:
    text = ""
    session_id = ""
    is_error = False
    saw_result = False
    for event in _json_lines(stdout):
        kind = str(event.get("type") or "").strip().lower()
        if kind == "system" and str(event.get("subtype") or "") == "init":
            session_id = str(event.get("session_id") or session_id)
        elif kind == "assistant":
            message = event.get("message") if isinstance(event.get("message"), dict) else {}
            for block in message.get("content") or []:
                if isinstance(block, dict) and str(block.get("type") or "") == "text":
                    text = str(block.get("text") or text)
        elif kind == "result":
            saw_result = True
            session_id = str(event.get("session_id") or session_id)
            is_error = bool(event.get("is_error"))
            value = str(event.get("result") or "").strip()
            if value:
                text = value
    return {
        "text": text.strip() or str(stderr or "").strip(),
        "session_id": session_id,
        "terminal": "error" if is_error else ("completed" if saw_result else ""),
        "completed": saw_result and not is_error and bool(text.strip()),
    }


_PARSERS = {
    "deepseek_harness": _parse_dsh,
    "codex": _parse_codex,
    "claude": _parse_claude,
}


def detected_binaries() -> Dict[str, str]:
    """Map CLI id to the binary the Worker would actually start."""
    return {
        str(item.get("id") or ""): str(item.get("binary") or "")
        for item in detect_local_clis()
        if str(item.get("id") or "")
    }


def is_executor_available(cli_id: str) -> bool:
    resolved = canonical(cli_id)
    return resolved in EXECUTOR_IDS and bool(detected_binaries().get(resolved))


def describe_executors(*, default_cli: str = "") -> List[Dict[str, Any]]:
    """Executor list for the floating panel (all detected CLIs, not just specs)."""
    binaries = detected_binaries()
    resolved_default = canonical(default_cli)
    if resolved_default not in EXECUTOR_IDS or not binaries.get(resolved_default):
        resolved_default = next((cid for cid in EXECUTOR_IDS if binaries.get(cid)), "")
    rows: List[Dict[str, Any]] = []
    for item in detect_local_clis():
        cli_id = canonical(item.get("id"))
        spec = SPECS.get(cli_id)
        rows.append(
            {
                "id": cli_id,
                "name": spec.label if spec else cli_id,
                "kind": "cli",
                "binary": str(item.get("binary") or ""),
                "available": True,
                "executable": bool(spec),
                # DeepSeek Harness has no interactive profile by default, so
                # the terminal entry point must stay hidden until one exists.
                "launchable": cli_id != "deepseek_harness" or bool(dsh_interactive_profile()),
                "default": cli_id == resolved_default,
                "local_execution_enabled": bool(spec),
                "status": (
                    spec.note if spec else "仅可打开终端，未接入任务执行"
                ),
            }
        )
    return rows


def resolve_executor_order(preferred: List[str], *, default_cli: str = "") -> List[str]:
    """Candidate order: explicit request first, then panel default, then the rest."""
    binaries = detected_binaries()
    ordered: List[str] = []
    for value in [*preferred, default_cli, *EXECUTOR_IDS]:
        cli_id = canonical(value)
        if not cli_id or cli_id in ordered:
            continue
        if cli_id in EXECUTOR_IDS and binaries.get(cli_id):
            ordered.append(cli_id)
    return ordered


def _terminate(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    if _is_windows():
        # A `.cmd` launcher owns a child node process; kill the tree so the
        # task does not keep running after the panel reports a cancellation.
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                capture_output=True,
                timeout=15,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return
        except Exception:
            pass
    try:
        process.kill()
    except Exception:
        pass


def cancel_run(run_id: str) -> bool:
    with _ACTIVE_LOCK:
        process = _ACTIVE.get(str(run_id or ""))
    if process is None:
        return False
    _terminate(process)
    return True


def _spawn(
    *,
    cli_id: str,
    prompt: str,
    work_dir: Path,
    timeout_sec: int,
    run_id: str,
) -> Dict[str, Any]:
    spec = SPECS[cli_id]
    binary = detected_binaries().get(cli_id) or ""
    if not binary:
        return {
            "success": False,
            "cli_id": cli_id,
            "error": f"{cli_id} 不在本机 PATH 中，无法执行任务",
            "text": "",
        }
    args, _input_mode = _BUILDERS[cli_id](binary)
    command = list(args)
    started = time.time()
    creationflags = 0
    if _is_windows():
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        process = subprocess.Popen(
            command,
            cwd=str(work_dir),
            env=_base_env(spec),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=creationflags,
        )
    except OSError as exc:
        return {
            "success": False,
            "cli_id": cli_id,
            "error": f"无法启动 {cli_id}: {exc}",
            "text": "",
            "command": command,
        }

    with _ACTIVE_LOCK:
        _ACTIVE[run_id] = process
    timed_out = False
    try:
        try:
            stdout, stderr = process.communicate(input=str(prompt or ""), timeout=max(1, int(timeout_sec)))
        except subprocess.TimeoutExpired:
            timed_out = True
            _terminate(process)
            stdout, stderr = process.communicate()
    finally:
        with _ACTIVE_LOCK:
            _ACTIVE.pop(run_id, None)

    duration_ms = int((time.time() - started) * 1000)
    returncode = process.returncode
    parsed = _PARSERS[cli_id](str(stdout or ""), str(stderr or ""))
    stdout_text = str(stdout or "")
    stderr_text = str(stderr or "")
    if timed_out:
        return {
            "success": False,
            "cli_id": cli_id,
            "error": f"{cli_id} 超过 {int(timeout_sec)} 秒未完成，已终止",
            "text": parsed.get("text") or "",
            "returncode": returncode,
            "duration_ms": duration_ms,
            "command": command,
            "stdout": stdout_text[-4000:],
            "stderr": stderr_text[-2000:],
            "timed_out": True,
        }
    # A CLI that exited non-zero without a final message is a failure even if
    # the process printed partial output.
    completed = bool(parsed.get("completed")) and returncode == 0
    error = ""
    if not completed:
        if parsed.get("terminal") == "error":
            error = parsed.get("text") or f"{cli_id} 报告执行失败"
        elif returncode not in (0, None):
            error = (parsed.get("text") or "").strip() or f"{cli_id} 退出码 {returncode}"
        else:
            error = (parsed.get("text") or "").strip() or f"{cli_id} 没有返回最终消息"
    return {
        "success": completed,
        "cli_id": cli_id,
        "text": str(parsed.get("text") or ""),
        "error": "" if completed else error,
        "session_id": str(parsed.get("session_id") or ""),
        "returncode": returncode,
        "duration_ms": duration_ms,
        "command": command,
        "stdout": stdout_text[-4000:],
        "stderr": stderr_text[-2000:],
        "timed_out": False,
    }


def run_task(
    *,
    run_id: str,
    cli_id: str,
    prompt: str,
    work_dir: Path,
    timeout_sec: Optional[int] = None,
) -> Dict[str, Any]:
    """Start one CLI run in ``work_dir`` and return its parsed outcome."""
    resolved = canonical(cli_id)
    if resolved not in SPECS:
        return {
            "success": False,
            "cli_id": resolved,
            "error": "未配置该 CLI 的无头执行命令",
            "text": "",
        }
    work = Path(work_dir).expanduser()
    work.mkdir(parents=True, exist_ok=True)
    timeout = int(timeout_sec or SPECS[resolved].timeout_sec)
    return _spawn(
        cli_id=resolved,
        prompt=prompt,
        work_dir=work,
        timeout_sec=timeout,
        run_id=str(run_id or ""),
    )


def open_terminal(cli_id: str) -> Tuple[bool, str]:
    """Open an interactive terminal for a discovered CLI (owner action)."""
    cli_id = canonical(cli_id)
    binary = detected_binaries().get(cli_id) or ""
    if not binary:
        return False, f"{cli_id or '该 CLI'} 不在本机 PATH 中"
    if not _is_windows():
        try:
            subprocess.Popen([binary], start_new_session=True)
        except OSError as exc:
            return False, str(exc)
        return True, binary
    command = subprocess.list2cmdline([binary])
    try:
        # `start` needs an empty title argument before the command.
        subprocess.Popen(
            [os.environ.get("COMSPEC", "cmd.exe"), "/c", "start", "", "cmd.exe", "/K", command],
            close_fds=True,
        )
    except OSError as exc:
        return False, str(exc)
    return True, binary
