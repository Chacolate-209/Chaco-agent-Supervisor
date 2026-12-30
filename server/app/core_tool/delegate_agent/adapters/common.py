from __future__ import annotations

import json
import os
import shlex
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Sequence, Tuple


def inject_add_dir(command_args: List[str], extra_dir: str, *, flag: str = "--add-dir") -> List[str]:
    """Ensure CLI command can write/read the Chaco thread session folder."""
    path = str(extra_dir or "").strip()
    args = [str(item) for item in (command_args or [])]
    if not path or not args:
        return args
    for index, token in enumerate(args):
        if token == flag and index + 1 < len(args) and str(args[index + 1]).strip() == path:
            return args
        if token.startswith(flag + "=") and token.split("=", 1)[-1].strip() == path:
            return args
    insert_at = None
    for index, token in enumerate(args):
        if token == flag and index + 1 < len(args):
            insert_at = index + 2
            break
    if insert_at is None and "-p" in args:
        insert_at = args.index("-p")
    if insert_at is None:
        for key in ("exec", "resume", "run"):
            if key in args:
                insert_at = args.index(key) + 1
                break
    if insert_at is None:
        insert_at = len(args)
    return args[:insert_at] + [flag, path] + args[insert_at:]


def unattended_mode_enabled(provider_cfg: Dict[str, Any]) -> bool:
    """Whether this provider must never wait for a human at its terminal."""
    value = str((provider_cfg or {}).get("unattendedMode") or "safe").strip().lower()
    return value not in {"", "off", "false", "disabled", "interactive"}


def has_option(command_args: List[str], option: str) -> bool:
    flag = str(option or "").strip()
    return bool(flag) and any(token == flag or token.startswith(flag + "=") for token in command_args or [])


def inject_after_subcommand(command_args: List[str], subcommand: str, additions: List[str]) -> List[str]:
    """Add flags immediately after a known subcommand, unless already present."""
    args = list(command_args or [])
    if not args or not additions:
        return args
    filtered = [item for item in additions if item and not has_option(args, item)]
    if not filtered:
        return args
    try:
        insert_at = args.index(subcommand) + 1
    except ValueError:
        return args + filtered
    return args[:insert_at] + filtered + args[insert_at:]


def remove_flag(command_args: List[str], flag: str) -> List[str]:
    """Remove a valueless CLI flag, including its ``--flag=value`` spelling."""
    target = str(flag or "").strip()
    if not target:
        return list(command_args or [])
    return [item for item in (command_args or []) if item != target and not item.startswith(target + "=")]


def remove_option_with_value(command_args: List[str], option: str) -> List[str]:
    """Remove an option and the following value when written separately."""
    target = str(option or "").strip()
    if not target:
        return list(command_args or [])
    out: List[str] = []
    skip_next = False
    for item in command_args or []:
        if skip_next:
            skip_next = False
            continue
        if item == target:
            skip_next = True
            continue
        if item.startswith(target + "="):
            continue
        out.append(item)
    return out


def upsert_option_with_value(
    command_args: List[str],
    option: str,
    value: str,
    *,
    after: str = "",
) -> List[str]:
    """Replace a CLI option and insert the selected value at a stable position."""
    normalized = str(value or "").strip()
    args = remove_option_with_value(command_args, option)
    if not normalized or not args:
        return args
    insert_at = 1
    marker = str(after or "").strip()
    if marker:
        try:
            insert_at = args.index(marker) + 1
        except ValueError:
            insert_at = 1
    return args[:insert_at] + [option, normalized] + args[insert_at:]


def policy_block_reason(stdout: str, stderr: str) -> str:
    """Identify a headless CLI denial without mistaking normal status output.

    Providers often exit successfully after explaining that a requested tool
    was denied.  Surface that as a scheduler-visible policy result instead of
    reporting a misleading successful task.
    """
    text = "\n".join((str(stderr or ""), str(stdout or ""))).lower()
    # Only explicit denial facts belong here.  Interactive prompt words
    # ("yes/no", "would you like", "approval required") also occur in ordinary
    # assistant prose; classifying those as a permission denial made a normal
    # model answer look like a blocked CLI.  Unanswered prompts are instead
    # caught by the process timeout.
    patterns = (
        "permission denied",
        "permission is denied",
        "permission was denied",
        "not permitted",
        "not allowed",
        "soft-denied",
        "soft denied",
        "blocked by policy",
        "permission 拒绝",
        "权限被拒绝",
        "需要批准",
        "需要确认",
    )
    for pattern in patterns:
        if pattern in text:
            return pattern
    return ""


def render_command_args(
    template: str,
    *,
    prompt: str,
    schema: Dict[str, Any],
    session_id: str = "",
    extra_vars: Dict[str, Any] | None = None,
) -> Tuple[List[str], str]:
    cmd = str(template or "").strip()
    if not cmd:
        return [], ""

    tokens = shlex.split(cmd, posix=os.name != "nt")
    if not tokens:
        return [], ""

    prompt_text = str(prompt or "")
    schema_text = json.dumps(schema or {}, ensure_ascii=False)
    prompt_json = json.dumps(prompt_text, ensure_ascii=False)
    normalized_session_id = str(session_id or "")
    replacements = {
        "{PROMPT_JSON}": prompt_json,
        "{PROMPT}": prompt_text,
        "{PROMPT_STDIN}": "",
        "{SCHEMA_JSON}": schema_text,
        "{SCHEMA}": schema_text,
        "{SESSION_ID}": normalized_session_id,
    }
    if isinstance(extra_vars, dict):
        for key, value in extra_vars.items():
            name = str(key or "").strip()
            if not name:
                continue
            placeholder = name if name.startswith("{") and name.endswith("}") else "{" + name.upper() + "}"
            replacements[placeholder] = str(value or "")
    stdin_text = ""

    rendered: List[str] = []
    for token in tokens:
        if "{PROMPT_STDIN}" in token:
            stdin_text = prompt_text
        rendered_token = token
        for placeholder, value in replacements.items():
            rendered_token = rendered_token.replace(placeholder, value)
        rendered.append(rendered_token)
    return [item for item in rendered if item != ""], stdin_text


def run_cli(
    *,
    command_args: List[str],
    timeout_sec: int,
    workdir: str,
    env: Dict[str, str] | None = None,
    stdin_text: str = "",
    on_output: Callable[[str, str], None] | None = None,
    abort_on_output: Callable[[str, str], str | None] | None = None,
    completion_markers: Sequence[str] | None = None,
    completion_grace_sec: float = 3.0,
) -> Dict[str, Any]:
    """Run one CLI without ever attaching it to Chaco's interactive stdin.

    A delegated CLI must either complete, be denied by its own policy, or time
    out.  Inheriting the server's stdin lets a provider wait indefinitely for a
    terminal confirmation that no user can answer.
    """
    from server.app.core_tool.core.supervisor_turn import current_turn

    supervisor = current_turn.get()
    if supervisor and supervisor.stopped():
        return {"success": False, "cancelled": True, "returncode": -4,
                "message": "CLI cancelled", "stdout": "", "stderr": "", "duration_ms": 0}
    started = time.time()
    cwd = _resolve_cwd(workdir)
    resolved_args = _resolve_command_executable(command_args)
    proc_env = os.environ.copy()
    # Some CLIs (opencode among them) resolve their project directory from PWD
    # instead of the process cwd.  Inheriting the server's PWD made them write
    # into the app directory instead of the conversation workspace.
    if cwd:
        proc_env["PWD"] = str(cwd)
        proc_env["INIT_CWD"] = str(cwd)
    for key, value in _utf8_env_defaults().items():
        if not proc_env.get(key):
            proc_env[key] = value
    if isinstance(env, dict):
        for key, value in env.items():
            proc_env[str(key)] = str(value)

    creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) if os.name == "nt" else 0
    try:
        proc = subprocess.Popen(
            resolved_args,
            stdin=subprocess.PIPE if stdin_text else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(cwd) if cwd else None,
            shell=False,
            env=proc_env,
            creationflags=creationflags,
            start_new_session=os.name != "nt",
        )
        active_run_id = ""
        try:
            from ..run_controller import cli_run_controller

            active_run_id = cli_run_controller.current_run_id()
            if active_run_id:
                cli_run_controller.attach_process(
                    active_run_id,
                    proc,
                    terminate=_terminate_process_tree,
                )
        except Exception:
            active_run_id = ""
        if stdin_text and proc.stdin is not None:
            try:
                proc.stdin.write(str(stdin_text))
                proc.stdin.flush()
            except (BrokenPipeError, OSError):
                pass
            finally:
                try:
                    proc.stdin.close()
                except OSError:
                    pass

        stdout_parts: List[str] = []
        stderr_parts: List[str] = []
        # Some provider releases print their terminal response but leave the
        # command process alive while a telemetry/session flush retries.  A
        # provider-specific terminal marker lets the scheduler release that
        # stuck process without guessing from ordinary response text.
        normalized_markers = tuple(
            str(marker).lower() for marker in (completion_markers or []) if str(marker).strip()
        )
        completion_seen_at: List[float] = []
        interactive_prompt_seen_at: List[float] = []
        machine_abort_reasons: List[str] = []

        prompt_markers = (
            "do you want to proceed",
            "would you like to proceed",
            "press enter to continue",
            "approval required",
            "requires approval",
            "permission prompt",
            "需要确认后才能",
            "是否继续",
            "[y/n]",
            "yes/no",
            "(y/n)",
        )

        def handle_output(channel: str, chunk: str) -> None:
            if normalized_markers and not completion_seen_at:
                lowered = str(chunk or "").lower()
                if any(marker in lowered for marker in normalized_markers):
                    completion_seen_at.append(time.time())
            # Machine protocols may legitimately contain an assistant sentence
            # such as "please confirm" inside JSON.  Only treat a plain line as
            # an interactive prompt; a headless child has no human stdin and
            # otherwise waits until the much longer task timeout.
            stripped = str(chunk or "").lstrip()
            if not interactive_prompt_seen_at and not stripped.startswith(("{", "[")):
                lowered = stripped.lower()
                if any(marker in lowered for marker in prompt_markers):
                    interactive_prompt_seen_at.append(time.time())
            if abort_on_output is not None and not machine_abort_reasons:
                try:
                    reason = str(abort_on_output(channel, chunk) or "").strip()
                except Exception:
                    reason = ""
                if reason:
                    machine_abort_reasons.append(reason)
            if on_output:
                on_output(channel, chunk)

        readers = [
            _start_output_reader(proc.stdout, "stdout", stdout_parts, handle_output),
            _start_output_reader(proc.stderr, "stderr", stderr_parts, handle_output),
        ]
        completed_after_terminal_marker = False
        try:
            deadline = started + max(1, int(timeout_sec or 1))
            while proc.poll() is None:
                now = time.time()
                stopped = bool(supervisor and supervisor.stopped())
                if active_run_id or stopped:
                    try:
                        from ..run_controller import cli_run_controller

                        if stopped or cli_run_controller.is_cancel_requested(active_run_id):
                            _terminate_process_tree(proc)
                            try:
                                proc.wait(timeout=5)
                            except subprocess.TimeoutExpired:
                                proc.kill()
                                proc.wait()
                            for reader in readers:
                                reader.join(timeout=2)
                            stdout, stderr = "".join(stdout_parts), "".join(stderr_parts)
                            if active_run_id:
                                cli_run_controller.detach_process(active_run_id)
                            return {
                                "success": False,
                                "message": "CLI cancelled",
                                "stdout": stdout.strip(),
                                "stderr": stderr.strip(),
                                "returncode": -4,
                                "cancelled": True,
                                "duration_ms": int((time.time() - started) * 1000),
                                "command_args": list(resolved_args),
                            }
                    except Exception:
                        pass
                if machine_abort_reasons:
                    _terminate_process_tree(proc)
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
                    for reader in readers:
                        reader.join(timeout=2)
                    stdout, stderr = "".join(stdout_parts), "".join(stderr_parts)
                    return {
                        "success": False,
                        "message": f"CLI stopped: {machine_abort_reasons[0]}",
                        "stdout": stdout.strip(),
                        "stderr": stderr.strip(),
                        "returncode": -3,
                        "blocked_machine_prompt": True,
                        "machine_prompt_reason": machine_abort_reasons[0],
                        "duration_ms": int((time.time() - started) * 1000),
                        "command_args": list(resolved_args),
                    }
                if completion_seen_at and now - completion_seen_at[0] >= max(0.5, float(completion_grace_sec or 0.5)):
                    completed_after_terminal_marker = True
                    _terminate_process_tree(proc)
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
                    break
                if interactive_prompt_seen_at and now - interactive_prompt_seen_at[0] >= 0.75:
                    _terminate_process_tree(proc)
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
                    for reader in readers:
                        reader.join(timeout=2)
                    stdout, stderr = "".join(stdout_parts), "".join(stderr_parts)
                    return {
                        "success": False,
                        "message": "CLI stopped: unattended interactive prompt detected",
                        "stdout": stdout.strip(),
                        "stderr": stderr.strip(),
                        "returncode": -2,
                        "blocked_interactive_prompt": True,
                        "duration_ms": int((time.time() - started) * 1000),
                        "command_args": list(resolved_args),
                    }
                remaining = deadline - now
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(resolved_args, max(1, int(timeout_sec or 1)))
                try:
                    proc.wait(timeout=min(0.25, remaining))
                except subprocess.TimeoutExpired:
                    continue
        except subprocess.TimeoutExpired:
            _terminate_process_tree(proc)
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            for reader in readers:
                reader.join(timeout=2)
            stdout, stderr = "".join(stdout_parts), "".join(stderr_parts)
            return {
                "success": False,
                "message": f"CLI timeout > {timeout_sec}s",
                "stdout": stdout.strip(),
                "stderr": stderr.strip(),
                "returncode": -1,
                "duration_ms": int((time.time() - started) * 1000),
                "command_args": list(resolved_args),
            }
        for reader in readers:
            reader.join(timeout=2)
        stdout, stderr = "".join(stdout_parts), "".join(stderr_parts)
    except subprocess.TimeoutExpired:
        return {
            "success": False,
            "message": f"CLI timeout > {timeout_sec}s",
            "stdout": "",
            "stderr": "",
            "returncode": -1,
            "duration_ms": int((time.time() - started) * 1000),
            "command_args": list(resolved_args),
        }
    except Exception as exc:
        return {
            "success": False,
            "message": f"CLI invoke failed: {exc}",
            "stdout": "",
            "stderr": "",
            "returncode": -1,
            "duration_ms": int((time.time() - started) * 1000),
            "command_args": list(resolved_args),
        }

    cancelled_by_controller = False
    if active_run_id:
        try:
            from ..run_controller import cli_run_controller

            cancelled_by_controller = cli_run_controller.is_cancel_requested(active_run_id)
        except Exception:
            cancelled_by_controller = False
    if cancelled_by_controller:
        try:
            from ..run_controller import cli_run_controller

            cli_run_controller.detach_process(active_run_id)
        except Exception:
            pass
        return {
            "success": False,
            "message": "CLI cancelled",
            "stdout": (stdout or "").strip(),
            "stderr": (stderr or "").strip(),
            "returncode": -4,
            "cancelled": True,
            "duration_ms": int((time.time() - started) * 1000),
            "command_args": list(resolved_args),
        }
    ok = proc.returncode == 0 or completed_after_terminal_marker
    if active_run_id:
        try:
            from ..run_controller import cli_run_controller

            cli_run_controller.detach_process(active_run_id)
        except Exception:
            pass
    return {
        "success": ok,
        "message": "ok (terminal completion detected)" if completed_after_terminal_marker else ("ok" if ok else f"returncode={proc.returncode}"),
        "stdout": (stdout or "").strip(),
        "stderr": (stderr or "").strip(),
        "returncode": int(proc.returncode),
        "duration_ms": int((time.time() - started) * 1000),
        "command_args": list(resolved_args),
    }


def _start_output_reader(
    stream: Any,
    channel: str,
    parts: List[str],
    on_output: Callable[[str, str], None] | None,
) -> threading.Thread:
    """Drain one pipe continuously so a chatty CLI cannot deadlock itself."""
    def consume() -> None:
        if stream is None:
            return
        try:
            for chunk in iter(stream.readline, ""):
                if not chunk:
                    break
                parts.append(chunk)
                if on_output:
                    try:
                        on_output(channel, chunk)
                    except Exception:
                        # Terminal rendering must never interrupt the actual task.
                        pass
        finally:
            try:
                stream.close()
            except OSError:
                pass

    thread = threading.Thread(target=consume, name=f"cli-{channel}-reader", daemon=True)
    thread.start()
    return thread


def _terminate_process_tree(proc: subprocess.Popen[str]) -> None:
    """Terminate the exact CLI process and descendants created for this task."""
    if proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            # ``/T`` is scoped to this known root PID; it also cleans up shells
            # or test runners the provider spawned before timing out.
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=5,
            )
        else:
            os.killpg(proc.pid, signal.SIGTERM)
    except (OSError, subprocess.SubprocessError):
        try:
            proc.kill()
        except OSError:
            pass


def _utf8_env_defaults() -> Dict[str, str]:
    return {
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "LC_CTYPE": "C.UTF-8",
    }


def _resolve_cwd(workdir: str) -> Path | None:
    value = str(workdir or "PROJECT").strip()
    if not value or value.upper() == "PROJECT":
        return Path.cwd().resolve()
    if value.upper() == "TEMP":
        return Path(os.getenv("TEMP") or os.getenv("TMP") or Path.cwd()).resolve()
    try:
        path = Path(value).expanduser().resolve()
    except Exception:
        return Path.cwd().resolve()
    return path if path.exists() else Path.cwd().resolve()


def _resolve_command_executable(command_args: List[str]) -> List[str]:
    args = list(command_args or [])
    if not args:
        return args
    executable = str(args[0] or "").strip()
    if not executable:
        return args
    resolved = shutil.which(executable)
    if resolved:
        args[0] = resolved
    return args


def try_parse_json(text: str) -> Dict[str, Any] | None:
    raw = str(text or "").strip()
    if not raw:
        return None
    try:
        payload = json.loads(raw)
    except Exception:
        payload = _extract_first_json_object(raw)
    return payload if isinstance(payload, dict) else None


def _extract_first_json_object(text: str) -> Dict[str, Any] | None:
    decoder = json.JSONDecoder()
    raw = str(text or "")
    for index, char in enumerate(raw):
        if char != "{":
            continue
        try:
            payload, _ = decoder.raw_decode(raw[index:])
        except Exception:
            continue
        if isinstance(payload, dict):
            return payload
    return None


def resolve_tool_env(tool_cfg: Dict[str, Any]) -> Tuple[Dict[str, str], List[str]]:
    env_map: Dict[str, str] = {}
    missing_required: List[str] = []
    if not isinstance(tool_cfg, dict):
        return env_map, missing_required

    env_from = tool_cfg.get("envFrom") if isinstance(tool_cfg.get("envFrom"), list) else tool_cfg.get("env_from")
    if isinstance(env_from, list):
        for key in env_from:
            env_key = str(key or "").strip()
            if not env_key:
                continue
            value = os.getenv(env_key)
            if value:
                env_map[env_key] = value

    inline_env = tool_cfg.get("env")
    if isinstance(inline_env, dict):
        for key, raw_value in inline_env.items():
            env_key = str(key or "").strip()
            if not env_key:
                continue
            value = str(raw_value or "").strip()
            if value.startswith("${") and value.endswith("}") and len(value) > 3:
                value = os.getenv(value[2:-1], "")
            if value:
                env_map[env_key] = value

    required_env = tool_cfg.get("requiredEnv") if isinstance(tool_cfg.get("requiredEnv"), list) else tool_cfg.get("required_env")
    if isinstance(required_env, list):
        for key in required_env:
            env_key = str(key or "").strip()
            if not env_key:
                continue
            if env_map.get(env_key) or os.getenv(env_key):
                continue
            missing_required.append(env_key)

    return env_map, missing_required
