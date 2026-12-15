"""Interactive PTY sessions for conversation-scoped CLI agents.

Background dispatch keeps using the providers' machine-readable protocol.  This
module is only the human-facing side: it resumes the same native CLI session in
its normal TUI and exposes the PTY through a short-lived, server-issued ticket.

The browser never supplies a command line or working directory.  Both are
resolved from the scheduled-agent thread and a provider whitelist here.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import secrets
import shlex
import shutil
import sqlite3
import subprocess
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional

from .agent_threads import conversation_agent_store
from .config import DelegateAgentConfigStore
from .adapters.session_probe import deepseek_harness_binary_candidates

logger = logging.getLogger(__name__)


_DEFAULT_INTERACTIVE_COMMANDS = {
    "codex": "codex resume {SESSION_ID}",
    "claude": "claude --resume {SESSION_ID}",
    "antigravity": "agy --conversation {SESSION_ID}",
    "opencode": "opencode --session {SESSION_ID}",
    "deepseek_harness": "dsh tui --resume {SESSION_ID}",
    "qwen": "qwen --resume {SESSION_ID}",
    "github_copilot": "copilot --session-id {SESSION_ID}",
    "cursor_agent": "cursor-agent --resume {SESSION_ID}",
    "kiro": "kiro-cli chat --resume-id {SESSION_ID}",
    "hermes": "hermes --tui --resume {SESSION_ID}",
}


def _provider_name(value: Any) -> str:
    return str(value or "").strip().lower()


#: Flags that take the native session id as their value.
_SESSION_FLAGS = ("--session", "-s", "--resume", "-r", "--continue", "resume", "-c")


def _split_trusted_command(template: str, *, session_id: str) -> list[str]:
    """Expand only the native session id in a server-owned command template."""
    rendered = str(template or "").replace("{SESSION_ID}", str(session_id or "").strip())
    # posix=False preserves ordinary Windows paths and quoted arguments.  The
    # result is passed to pywinpty as argv, never through PowerShell.
    parts = [part.strip('"') for part in shlex.split(rendered, posix=False) if part.strip()]
    if session_id:
        return parts
    # Without a bound session the template would leave a dangling flag
    # (``opencode --session``) and the TUI exits immediately.  Drop such flags
    # so the CLI opens a fresh interactive session instead.
    cleaned: list[str] = []
    for index, part in enumerate(parts):
        if part in _SESSION_FLAGS:
            following = parts[index + 1] if index + 1 < len(parts) else ""
            if not following or following.startswith("-"):
                continue
        cleaned.append(part)
    return cleaned


_ANSI_CSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_ANSI_OSC_RE = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)?")


def _has_real_user_input(data: str) -> bool:
    """Distinguish typed input from xterm.js terminal query replies.

    Terminal emulators auto-answer TUI queries (DA1/OSC/CPR) through the same
    input socket.  Those escape-only replies must not count as user input or
    create a direct-session package.
    """
    text = str(data or "")
    if not text:
        return False
    cleaned = _ANSI_CSI_RE.sub("", text)
    cleaned = _ANSI_OSC_RE.sub("", cleaned)
    cleaned = "".join(ch for ch in cleaned if ch in "\r\n\t" or ord(ch) >= 32)
    return bool(cleaned.strip()) or "\r" in cleaned or "\n" in cleaned


def _workspace_key(value: Any) -> str:
    try:
        text = str(Path(str(value or "")).resolve())
    except Exception:
        text = str(value or "")
    return text.replace("\\", "/").rstrip("/").lower()


def _claude_project_dirs(workspace_dir: str):
    """Claude Code stores projects under ~/.claude/projects/<cwd-slug>."""
    from .adapters import session_probe as sp

    raw = str(Path(str(workspace_dir or "")).resolve())
    slug = re.sub(r"[^A-Za-z0-9]", "-", raw)
    dirs = []
    for home in sp.claude_home_dirs():
        candidate = Path(home) / "projects" / slug
        if candidate.is_dir():
            dirs.append(candidate)
    return dirs


def _detect_codex_session(workspace_dir: str, after_mtime: float) -> str:
    from .adapters import session_probe as sp

    files = sp._collect_files(
        list(sp.codex_session_roots()), ["rollout-*.jsonl", "*.jsonl"]
    )
    threshold = float(after_mtime or 0.0) - 2.0
    wanted = _workspace_key(workspace_dir)
    for path in files[:24]:
        try:
            if sp._mtime(path) < threshold:
                continue
        except Exception:
            continue
        sid = sp._id_from_name(path) or sp._id_from_jsonl(path)
        if not sid:
            continue
        cwd = ""
        try:
            with path.open("r", encoding="utf-8", errors="replace") as fh:
                first = json.loads(fh.readline())
            if isinstance(first, dict):
                payload = first.get("payload") if isinstance(first.get("payload"), dict) else {}
                cwd = str(payload.get("cwd") or first.get("cwd") or "")
        except Exception:
            cwd = ""
        # A session in another working directory belongs to a different
        # instance; never steal it by mtime alone.
        if cwd and wanted and _workspace_key(cwd) != wanted:
            continue
        return sid
    return ""


def _strict_session_ids(roots, patterns, after_mtime: float) -> list[str]:
    """Candidate ids from files modified at/after the session start.

    ``detect_session_id_by_mtime`` falls back to all files when none match the
    time window, which would bind an older session from the same project.
    """
    from .adapters import session_probe as sp

    files = sp._collect_files(list(roots or []), list(patterns))
    threshold = float(after_mtime or 0.0) - 2.0
    found: list[str] = []
    for path in files[:32]:
        try:
            if sp._mtime(path) < threshold:
                break
        except Exception:
            continue
        if path.suffix.lower() == ".jsonl":
            sid = sp._id_from_name(path) or sp._id_from_jsonl(path)
        else:
            sid = sp._id_from_name(path) or sp._id_from_json_file(path)
        if sid and sid not in found:
            found.append(sid)
    return found


def _detect_claude_session(workspace_dir: str, after_mtime: float) -> str:
    roots = _claude_project_dirs(workspace_dir)
    if not roots:
        return ""
    ids = _strict_session_ids(roots, ("*.jsonl", "*.json"), after_mtime)
    return ids[0] if ids else ""


def _detect_opencode_session(workspace_dir: str, after_mtime: float) -> str:
    from .adapters import session_probe as sp

    wanted = _workspace_key(workspace_dir)
    threshold = (float(after_mtime or 0.0) - 5.0) * 1000.0
    for root in sp.opencode_home_dirs() or sp.opencode_session_roots():
        db = Path(root) / "opencode.db"
        if not db.is_file():
            continue
        try:
            conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            try:
                cur = conn.cursor()
                cur.execute(
                    "select id, directory, time_created from session_v2 "
                    "order by time_created desc limit 40"
                )
                rows = cur.fetchall()
            finally:
                conn.close()
        except Exception:
            continue
        for sid, directory, created in rows:
            sid_text = str(sid or "").strip()
            if not sid_text:
                continue
            if directory and wanted and _workspace_key(directory) != wanted:
                continue
            try:
                if created and float(created) < threshold:
                    continue
            except (TypeError, ValueError):
                pass
            return sid_text
    return ""


def _detect_native_session_id(provider: str, workspace_dir: str, after_mtime: float) -> str:
    prov = _provider_name(provider)
    try:
        if prov == "codex":
            return _detect_codex_session(workspace_dir, after_mtime)
        if prov == "claude":
            return _detect_claude_session(workspace_dir, after_mtime)
        if prov == "opencode":
            sid = _detect_opencode_session(workspace_dir, after_mtime)
            if sid:
                return sid
        from .adapters import session_probe as sp

        roots_getter = {
            "deepseek_harness": sp.deepseek_harness_session_roots,
            "antigravity": sp.antigravity_session_roots,
            "qwen": sp.qwen_session_roots,
            "github_copilot": sp.github_copilot_session_roots,
            "cursor_agent": sp.cursor_agent_session_roots,
            "kiro": sp.kiro_session_roots,
            "hermes": sp.hermes_session_roots,
        }.get(prov)
        if roots_getter:
            ids = _strict_session_ids(roots_getter() or [], ("*.jsonl", "*.json"), after_mtime)
            return ids[0] if ids else ""
    except Exception:
        logger.debug("native session probe failed for %s", provider, exc_info=True)
    return ""


@dataclass
class InteractiveTerminalSession:
    terminal_id: str
    conversation_id: str
    agent_slot_id: str
    provider: str
    native_session_id: str
    command: list[str]
    cwd: str
    process: Any
    created_at: float = field(default_factory=time.time)
    exit_code: Optional[int] = None
    closed: bool = False
    attached: bool = False
    backlog: str = ""
    queue: asyncio.Queue = field(default_factory=asyncio.Queue)
    pump_task: Optional[asyncio.Task] = None
    sync_status: bool = True
    package_id: str = ""
    input_seen: bool = False
    capture_task: Optional[asyncio.Task] = None

    @property
    def alive(self) -> bool:
        if self.closed:
            return False
        try:
            return bool(self.process.isalive())
        except Exception:
            return False


class InteractiveTerminalManager:
    """One native TUI per (conversation, agent slot), with explicit states."""

    def __init__(self) -> None:
        self._sessions: Dict[str, InteractiveTerminalSession] = {}
        self._session_by_thread: Dict[tuple[str, str], str] = {}
        self._tickets: Dict[str, tuple[str, float]] = {}
        self._lock = asyncio.Lock()

    @staticmethod
    def _thread_key(conversation_id: str, agent_slot_id: str) -> tuple[str, str]:
        return (str(conversation_id or "").strip(), str(agent_slot_id or "").strip())

    def is_interactive(self, conversation_id: str, agent_slot_id: str) -> bool:
        terminal_id = self._session_by_thread.get(self._thread_key(conversation_id, agent_slot_id), "")
        session = self._sessions.get(terminal_id)
        return bool(session and session.alive)

    def state(self, conversation_id: str, agent_slot_id: str) -> Dict[str, Any]:
        thread = conversation_agent_store.get_thread(conversation_id, agent_slot_id)
        if thread is None:
            return {"state": "missing", "writable": False, "message": "调度会话不存在"}
        if str(thread.get("status") or "").lower() == "running":
            return {
                "state": "background_running",
                "writable": False,
                "message": "主管正在后台调度该智能体；完成后将自动接入原生终端。",
            }
        terminal_id = self._session_by_thread.get(self._thread_key(conversation_id, agent_slot_id), "")
        session = self._sessions.get(terminal_id)
        if session and session.alive:
            return {
                "state": "interactive_attached" if session.attached else "interactive_ready",
                "writable": bool(session.attached),
                "terminal_id": session.terminal_id,
                "provider": session.provider,
            }
        return {
            "state": "idle",
            "writable": False,
            "native_bound": bool(str(thread.get("native_session_id") or "").strip()),
        }

    def _resolve_workdir(self, thread: Dict[str, Any]) -> str:
        # The path was selected and persisted by the backend scheduler; the
        # browser never supplies it.  Resume in that same cwd because several
        # CLIs bind a native session to its original working directory.
        stored = str(thread.get("workspace_dir") or "").strip()
        if stored:
            workspace = Path(stored).expanduser().resolve()
        else:
            from server.app.core_tool.core.workspace_layout import ensure_runtime_workspace

            # Never fall back to the supervisor material area: this is a CLI cwd.
            workspace = ensure_runtime_workspace("local_sessions")
        workspace.mkdir(parents=True, exist_ok=True)
        return str(workspace)

    def _resolve_command(self, thread: Dict[str, Any]) -> tuple[str, str, list[str]]:
        provider = _provider_name(thread.get("provider_name") or thread.get("agent_slot_id"))
        native_session_id = str(thread.get("native_session_id") or "").strip()
        # Empty session is allowed: the terminal opens a fresh interactive CLI
        # and binds its native session after the first exchange.
        config = DelegateAgentConfigStore().load()
        providers = config.get("providers") if isinstance(config.get("providers"), dict) else {}
        provider_cfg = providers.get(provider) if isinstance(providers.get(provider), dict) else {}
        template = str(
            provider_cfg.get("interactiveCommandTemplate")
            or _DEFAULT_INTERACTIVE_COMMANDS.get(provider)
            or ""
        ).strip()
        if not template:
            raise ValueError(f"{provider or 'unknown'} 尚未配置交互终端命令")
        command = _split_trusted_command(template, session_id=native_session_id)
        if not command:
            raise ValueError("交互终端命令为空")
        executable = command[0]
        configured_binary = str(provider_cfg.get("binaryPath") or "").strip()
        resolved_executable = shutil.which(executable) or ""
        if not resolved_executable and configured_binary:
            try:
                configured_path = Path(configured_binary).expanduser()
                if configured_path.is_file():
                    resolved_executable = str(configured_path)
            except OSError:
                resolved_executable = ""
        if not resolved_executable and provider == "deepseek_harness":
            candidates = deepseek_harness_binary_candidates()
            if candidates:
                resolved_executable = str(candidates[0])
        if not resolved_executable:
            raise FileNotFoundError(f"本机未找到 {executable} CLI")
        command[0] = resolved_executable
        return provider, native_session_id, command

    async def open(
        self,
        *,
        conversation_id: str,
        agent_slot_id: str,
        rows: int = 30,
        cols: int = 100,
        expected_task_id: str = "",
    ) -> Dict[str, Any]:
        cid, slot = self._thread_key(conversation_id, agent_slot_id)
        if not cid or not slot:
            raise ValueError("conversation_id and agent_slot_id required")
        thread = conversation_agent_store.get_thread(cid, slot)
        if thread is None:
            raise LookupError("thread not found")
        if expected_task_id and str(thread.get("last_task_id") or "") != expected_task_id:
            raise ValueError("该 CLI 已切换任务，请重新选择当前任务。")
        if str(thread.get("kind") or "").lower() != "cli":
            raise ValueError("内置 Toolkit 暂无原生 CLI TUI")
        if str(thread.get("status") or "").lower() == "running":
            return {
                "success": True,
                "ready": False,
                **self.state(cid, slot),
            }
        return await self._open_thread(cid, slot, thread, rows, cols, sync_status=True)

    async def open_role(
        self,
        *,
        conversation_id: str,
        provider: str,
        native_session_id: str,
        workspace_dir: str,
        rows: int = 30,
        cols: int = 100,
    ) -> Dict[str, Any]:
        """Open the role's fixed CLI conversation as a native TUI.

        Roles are keyed by their bound conversation (one session per role), so
        no separate role-target abstraction is needed.
        """
        cid = str(conversation_id or "").strip()
        if not cid:
            raise ValueError("conversation_id required")
        native = str(native_session_id or "").strip()
        if not native:
            raise ValueError("角色尚未绑定可恢复的 CLI 会话，请先发送一条消息建立会话")
        thread = {
            "kind": "cli",
            "provider_name": str(provider or ""),
            "native_session_id": native,
            "workspace_dir": str(workspace_dir or ""),
            "status": "idle",
        }
        return await self._open_thread(cid, "role", thread, rows, cols, sync_status=False)

    async def _open_thread(
        self,
        cid: str,
        slot: str,
        thread: Dict[str, Any],
        rows: int,
        cols: int,
        *,
        sync_status: bool,
    ) -> Dict[str, Any]:
        async with self._lock:
            existing_id = self._session_by_thread.get((cid, slot), "")
            existing = self._sessions.get(existing_id)
            if existing and existing.alive:
                session = existing
                thread_native = str(thread.get("native_session_id") or "").strip()
                if thread_native and not session.native_session_id:
                    session.native_session_id = thread_native
            else:
                provider, native_session_id, command = self._resolve_command(thread)
                try:
                    from winpty import PtyProcess
                except ImportError as exc:
                    raise RuntimeError("桌面运行环境缺少 pywinpty，无法启动原生终端") from exc
                cwd = self._resolve_workdir(thread)
                env = dict(os.environ)
                # The server can inherit TERM=dumb from a non-interactive
                # launcher.  A real PTY-backed xterm must override it or CLIs
                # such as Codex stop at a "Continue anyway?" warning.
                env["TERM"] = "xterm-256color"
                env["COLORTERM"] = "truecolor"
                process = PtyProcess.spawn(
                    command,
                    cwd=cwd,
                    env=env,
                    dimensions=(max(8, min(int(rows), 120)), max(30, min(int(cols), 240))),
                )
                session = InteractiveTerminalSession(
                    terminal_id=f"pty-{uuid.uuid4().hex}",
                    conversation_id=cid,
                    agent_slot_id=slot,
                    provider=provider,
                    native_session_id=native_session_id,
                    command=command,
                    cwd=cwd,
                    process=process,
                    sync_status=sync_status,
                )
                self._sessions[session.terminal_id] = session
                self._session_by_thread[(cid, slot)] = session.terminal_id
                if sync_status:
                    conversation_agent_store.update_thread_status(cid, slot, "interactive_ready")
                session.pump_task = asyncio.create_task(self._pump_output(session))

            ticket = secrets.token_urlsafe(32)
            self._tickets[ticket] = (session.terminal_id, time.time() + 45.0)
            return {
                "success": True,
                "ready": True,
                "state": "interactive_ready",
                "writable": True,
                "terminal_id": session.terminal_id,
                "ticket": ticket,
                "provider": session.provider,
                "native_session_id": session.native_session_id,
            }

    async def _capture_native_session(
        self,
        session: InteractiveTerminalSession,
        *,
        attempts: int = 1,
        delay: float = 0.0,
    ) -> None:
        """Bind the CLI's native session id so a later open resumes it."""
        if session.native_session_id:
            return
        thread = conversation_agent_store.get_thread(
            session.conversation_id, session.agent_slot_id
        )
        if isinstance(thread, dict):
            existing = str(thread.get("native_session_id") or "").strip()
            if existing:
                session.native_session_id = existing
                return
        total = max(1, int(attempts or 1))
        for index in range(total):
            sid = await asyncio.to_thread(
                _detect_native_session_id,
                session.provider,
                session.cwd,
                session.created_at,
            )
            if sid:
                try:
                    conversation_agent_store.update_native_session_id(
                        session.conversation_id,
                        session.agent_slot_id,
                        sid,
                        source="interactive_tui",
                    )
                except ValueError:
                    return
                except Exception:
                    pass
                session.native_session_id = sid
                return
            if index + 1 < total:
                await asyncio.sleep(max(0.05, float(delay or 0.0)))

    async def _capture_session_loop(self, session: InteractiveTerminalSession) -> None:
        try:
            for _ in range(24):
                if not session.alive or session.closed or session.native_session_id:
                    return
                await self._capture_native_session(session)
                if session.native_session_id:
                    return
                await asyncio.sleep(0.8)
        except asyncio.CancelledError:
            pass
        except Exception:
            logger.debug("interactive session id capture failed", exc_info=True)

    def _ensure_capture_loop(self, session: InteractiveTerminalSession) -> None:
        if not session.input_seen or session.native_session_id:
            return
        if session.capture_task is not None and not session.capture_task.done():
            return
        try:
            session.capture_task = asyncio.create_task(self._capture_session_loop(session))
        except Exception:
            session.capture_task = None

    async def _pump_output(self, session: InteractiveTerminalSession) -> None:
        try:
            while session.alive:
                try:
                    chunk = await asyncio.to_thread(session.process.read, 4096)
                except EOFError:
                    break
                except Exception as exc:
                    chunk = f"\r\n[PTY read error: {exc}]\r\n"
                    session.closed = True
                if not chunk:
                    await asyncio.sleep(0.02)
                    continue
                session.backlog = (session.backlog + str(chunk))[-1_000_000:]
                await session.queue.put({"type": "output", "data": str(chunk)})
        finally:
            try:
                session.exit_code = await asyncio.to_thread(session.process.wait)
            except Exception:
                session.exit_code = None
            session.closed = True
            session.attached = False
            await session.queue.put({"type": "exit", "code": session.exit_code})
            if session.input_seen and not session.native_session_id:
                try:
                    await self._capture_native_session(session, attempts=3, delay=0.2)
                except Exception:
                    pass
            thread = conversation_agent_store.get_thread(session.conversation_id, session.agent_slot_id) if session.sync_status else None
            if thread and str(thread.get("status") or "").startswith("interactive"):
                conversation_agent_store.update_thread_status(
                    session.conversation_id, session.agent_slot_id, "completed"
                )
            if session.package_id:
                try:
                    from server.app.core_tool.delegate_agent.direct_agents import (
                        finalize_user_session,
                    )

                    await asyncio.to_thread(
                        finalize_user_session,
                        session.conversation_id,
                        session.agent_slot_id,
                        session.package_id,
                    )
                except Exception:
                    pass

    async def attach(self, terminal_id: str, ticket: str) -> InteractiveTerminalSession:
        async with self._lock:
            record = self._tickets.pop(str(ticket or ""), None)
            if not record or record[0] != terminal_id or record[1] < time.time():
                raise PermissionError("terminal ticket is invalid or expired")
            session = self._sessions.get(terminal_id)
            if not session or not session.alive:
                raise LookupError("terminal session is no longer running")
            if session.attached:
                raise RuntimeError("terminal already has an attached client")
            session.attached = True
            if session.sync_status:
                conversation_agent_store.update_thread_status(
                    session.conversation_id, session.agent_slot_id, "interactive_attached"
                )
            return session

    async def detach(self, session: InteractiveTerminalSession) -> None:
        if session.input_seen and not session.native_session_id:
            try:
                await self._capture_native_session(session, attempts=2, delay=0.2)
            except Exception:
                pass
        session.attached = False
        if session.alive and session.sync_status:
            conversation_agent_store.update_thread_status(
                session.conversation_id, session.agent_slot_id, "interactive_ready"
            )

    async def write(self, session: InteractiveTerminalSession, data: str) -> None:
        if session.alive and data:
            if not _has_real_user_input(data):
                await asyncio.to_thread(session.process.write, str(data))
                return
            session.input_seen = True
            if not session.package_id and ".u" in str(session.agent_slot_id or ""):
                try:
                    from server.app.core_tool.delegate_agent.direct_agents import (
                        ensure_user_session_package,
                    )

                    session.package_id = await asyncio.to_thread(
                        ensure_user_session_package,
                        session.conversation_id,
                        session.agent_slot_id,
                    )
                    if session.package_id:
                        try:
                            conversation_agent_store.update_thread_metadata(
                                session.conversation_id,
                                session.agent_slot_id,
                                last_package_id=session.package_id,
                            )
                        except Exception:
                            pass
                except Exception:
                    session.package_id = ""
            self._ensure_capture_loop(session)
            await asyncio.to_thread(session.process.write, str(data))

    async def resize(self, session: InteractiveTerminalSession, rows: int, cols: int) -> None:
        if session.alive:
            await asyncio.to_thread(
                session.process.setwinsize,
                max(8, min(int(rows), 120)),
                max(30, min(int(cols), 240)),
            )

    @staticmethod
    async def _terminate_process_tree(session: InteractiveTerminalSession) -> None:
        """Stop the PTY launcher and every CLI child it created.

        On Windows, ``PtyProcess.terminate()`` can stop only the wrapper
        ``cmd.exe`` while leaving ``node.exe``/the native CLI alive.  That
        orphan keeps the provider session locked and makes the next
        ``resume`` report that it is open in another app.
        """
        pid = int(getattr(session.process, "pid", 0) or 0)
        if os.name == "nt" and pid > 0:
            creationflags = int(getattr(subprocess, "CREATE_NO_WINDOW", 0) or 0)
            try:
                result = await asyncio.to_thread(
                    subprocess.run,
                    ["taskkill", "/PID", str(pid), "/T", "/F"],
                    capture_output=True,
                    text=True,
                    timeout=8,
                    check=False,
                    creationflags=creationflags,
                )
                if result.returncode == 0:
                    return
            except Exception:
                pass
        try:
            await asyncio.to_thread(session.process.terminate, True)
        except Exception:
            try:
                await asyncio.to_thread(session.process.close)
            except Exception:
                pass

    async def close(self, conversation_id: str, agent_slot_id: str, *, expected_terminal_id: str = "") -> bool:
        terminal_id = self._session_by_thread.get(self._thread_key(conversation_id, agent_slot_id), "")
        if expected_terminal_id and terminal_id != expected_terminal_id:
            return False
        session = self._sessions.get(terminal_id)
        if not session:
            return False
        if session.capture_task is not None and not session.capture_task.done():
            session.capture_task.cancel()
        if session.alive and session.input_seen and not session.native_session_id:
            try:
                await self._capture_native_session(session, attempts=4, delay=0.3)
            except Exception:
                pass
        if session.alive:
            await self._terminate_process_tree(session)
        if session.sync_status:
            try:
                from server.app.core_tool.delegate_agent.direct_agents import (
                    direct_agent_has_history,
                    is_direct_agent_slot,
                )

                if is_direct_agent_slot(session.agent_slot_id):
                    thread = conversation_agent_store.get_thread(
                        session.conversation_id, session.agent_slot_id
                    )
                    if thread is not None and not direct_agent_has_history(thread):
                        conversation_agent_store.delete_thread(
                            session.conversation_id, session.agent_slot_id
                        )
            except Exception:
                pass
        return True

    async def close_all(self) -> None:
        for session in list(self._sessions.values()):
            if not session.alive:
                continue
            await self._terminate_process_tree(session)


interactive_terminal_manager = InteractiveTerminalManager()
