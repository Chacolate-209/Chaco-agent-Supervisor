"""Interactive PTY sessions for the Worker.

The master system can drive a local CLI on this machine through the same
"open a ticket over HTTP, then stream over WebSocket" shape the main app uses
for its own terminals.  Only binaries the Worker discovered itself are allowed;
the caller never supplies a command line.
"""

from __future__ import annotations

import asyncio
import os
import secrets
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional

from chaco_worker import local_cli

TICKET_TTL_SECONDS = 120
MAX_BACKLOG_CHARS = 400_000
IDLE_TTL_SECONDS = 6 * 60 * 60


def _spawn_pty(argv: list[str], *, cwd: str, rows: int, cols: int):
    if os.name == "nt":
        from winpty import PtyProcess  # type: ignore

        return PtyProcess.spawn(argv, dimensions=(rows, cols), cwd=cwd)
    import pty

    pid, fd = pty.fork()
    if pid == 0:  # child
        os.chdir(cwd)
        os.execvp(argv[0], argv)
    return _PosixPty(pid, fd)


class _PosixPty:
    """Minimal pty wrapper with the subset of the winpty API we use."""

    def __init__(self, pid: int, fd: int) -> None:
        self.pid = pid
        self.fd = fd

    def read(self, size: int = 4096) -> str:
        return os.read(self.fd, size).decode("utf-8", errors="replace")

    def write(self, data: str) -> None:
        os.write(self.fd, data.encode("utf-8", errors="replace"))

    def setwinsize(self, rows: int, cols: int) -> None:
        import fcntl
        import struct
        import termios

        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    def isalive(self) -> bool:
        try:
            pid, _ = os.waitpid(self.pid, os.WNOHANG)
            return pid == 0
        except ChildProcessError:
            return False

    def terminate(self) -> None:
        try:
            os.kill(self.pid, 9)
        except OSError:
            pass


@dataclass
class TerminalSession:
    terminal_id: str
    folder: str
    cli_id: str
    binary: str
    process: Any
    cwd: str
    ticket: str = ""
    ticket_expires_at: float = 0.0
    attached: bool = False
    alive: bool = True
    backlog: str = ""
    created_at: float = field(default_factory=time.time)
    last_used_at: float = field(default_factory=time.time)
    queue: "asyncio.Queue[Dict[str, Any]]" = field(default_factory=asyncio.Queue)

    def append(self, chunk: str) -> None:
        self.backlog = (self.backlog + chunk)[-MAX_BACKLOG_CHARS:]


def _chaco_dir(workspace: Path) -> Path:
    path = workspace / ".chaco"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _load_cli_sessions(workspace: Path) -> dict:
    path = _chaco_dir(workspace) / "cli_sessions.json"
    try:
        import json as _json

        data = _json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_cli_session(workspace: Path, cli_id: str, session_id: str) -> None:
    if not cli_id or not session_id:
        return
    import json as _json

    data = _load_cli_sessions(workspace)
    data[cli_id] = {
        "session_id": session_id,
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    (_chaco_dir(workspace) / "cli_sessions.json").write_text(
        _json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _resume_argv(cli_id: str, binary: str, session_id: str) -> list[str]:
    """Build the launch argv, resuming the CLI's own session when we have one."""
    if not session_id:
        return [binary]
    if cli_id == "claude":
        return [binary, "--resume", session_id]
    if cli_id == "codex":
        return [binary, "resume", session_id]
    if cli_id == "opencode":
        return [binary, "--session", session_id]
    if cli_id == "deepseek_harness":
        return [binary, "tui", "--resume", session_id]
    return [binary]


def _detect_cli_session(cli_id: str, workspace: Path) -> str:
    """Best-effort discovery of the session id the CLI just used."""
    import json as _json
    import subprocess

    if cli_id == "claude":
        encoded = str(workspace).replace(":", "-").replace("\\", "-").replace("/", "-")
        project = Path.home() / ".claude" / "projects" / encoded
        if project.is_dir():
            files = sorted(project.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
            if files:
                return files[0].stem
        return ""
    if cli_id == "codex":
        root = Path.home() / ".codex" / "sessions"
        if root.is_dir():
            files = sorted(root.rglob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
            for path in files[:50]:
                try:
                    with path.open(encoding="utf-8") as handle:
                        first = _json.loads(handle.readline())
                    payload = first.get("payload") or {}
                    if str(payload.get("cwd") or "") == str(workspace):
                        return str(payload.get("session_id") or payload.get("id") or "")
                except Exception:
                    continue
        return ""
    if cli_id == "deepseek_harness":
        import re as _re

        text = str(workspace).replace(":", "-").replace("\\", "-").replace("/", "-").replace(".", "-")
        encoded = "--" + _re.sub(r"-+", "-", text).strip("-") + "--"
        root = Path.home() / ".dsh" / "sessions" / encoded
        if root.is_dir():
            dirs = sorted(root.glob("session-*"), key=lambda p: p.stat().st_mtime, reverse=True)
            if dirs:
                return dirs[0].name[len("session-"):]
        return ""
    if cli_id == "opencode":
        try:
            binary = local_cli.detected_binaries().get("opencode") or "opencode"
            if binary.lower().endswith((".cmd", ".bat")):
                argv = ["cmd.exe", "/c", binary, "session", "list", "--format", "json", "--max-count", "20"]
            else:
                argv = [binary, "session", "list", "--format", "json", "--max-count", "20"]
            out = subprocess.run(argv, capture_output=True, text=True, timeout=20).stdout
            start = out.find("[")
            rows = _json.loads(out[start:]) if start >= 0 else []
            for row in rows:
                if str(row.get("directory") or "") == str(workspace):
                    return str(row.get("id") or "")
        except Exception:
            return ""
        return ""
    return ""


class TerminalManager:
    def __init__(self) -> None:
        self._sessions: Dict[str, TerminalSession] = {}
        self._lock = threading.Lock()
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    # ---------------------------------------------------------------- helpers
    def _ensure_loop(self) -> asyncio.AbstractEventLoop:
        if self._loop is None:
            # Must be the loop that owns the websocket queue; capturing it from
            # the pump thread raises "no current event loop".
            self._loop = asyncio.get_running_loop()
        return self._loop

    def _pump(self, session: TerminalSession) -> None:
        loop = self._loop
        if loop is None:
            session.alive = False
            return

        def push(payload: Dict[str, Any]) -> None:
            try:
                loop.call_soon_threadsafe(session.queue.put_nowait, payload)
            except Exception:
                pass

        while session.alive:
            try:
                chunk = session.process.read(4096)
            except EOFError:
                break
            except Exception as exc:  # pty read failure ends the session
                push({"type": "error", "message": str(exc)})
                break
            if not chunk:
                time.sleep(0.02)
                continue
            text = str(chunk)
            session.append(text)
            push({"type": "output", "data": text})
        session.alive = False
        try:
            exit_code = session.process.wait() if hasattr(session.process, "wait") else None
        except Exception:
            exit_code = None
        push({"type": "exit", "code": exit_code})

    def prune(self) -> None:
        now = time.time()
        with self._lock:
            stale = [
                tid
                for tid, session in self._sessions.items()
                if (not session.alive and not session.attached)
                or now - session.last_used_at > IDLE_TTL_SECONDS
            ]
            for tid in stale:
                session = self._sessions.pop(tid, None)
                if session and session.alive:
                    try:
                        session.process.terminate()
                    except Exception:
                        pass

    # ---------------------------------------------------------------- actions
    def open(
        self,
        *,
        cli_id: str,
        cwd: str,
        rows: int = 30,
        cols: int = 100,
    ) -> Dict[str, Any]:
        self.prune()
        canonical = local_cli.canonical(cli_id)
        binary = local_cli.detected_binaries().get(canonical) or ""
        if not binary:
            return {"success": False, "error": f"{canonical or cli_id!r} 不在本机 PATH 中"}
        # A TUI session needs no result parser, so any discovered CLI qualifies;
        # the safety boundary is "we resolve the binary ourselves".
        base = Path(cwd).expanduser().resolve()
        base.mkdir(parents=True, exist_ok=True)
        (base / "inbox").mkdir(exist_ok=True)
        # One shared workspace for every CLI; each CLI keeps its own session id
        # in .chaco/cli_sessions.json so the next open can resume it.
        workspace = base
        sessions = _load_cli_sessions(workspace)
        resume_id = str((sessions.get(canonical) or {}).get("session_id") or "")
        argv = _resume_argv(canonical, binary, resume_id)
        try:
            process = _spawn_pty(
                argv,
                cwd=str(workspace),
                rows=max(8, min(int(rows), 120)),
                cols=max(30, min(int(cols), 240)),
            )
        except Exception as exc:
            return {"success": False, "error": f"启动终端失败：{exc}"}
        try:
            # Queue delivery happens from the pump thread; remember the loop
            # that the websocket handlers run on.
            self._loop = asyncio.get_running_loop()
        except RuntimeError:
            pass
        session = TerminalSession(
            terminal_id=f"wpty-{uuid.uuid4().hex[:16]}",
            folder=str(workspace),
            cli_id=canonical,
            binary=binary,
            process=process,
            cwd=str(workspace),
        )
        session.ticket = secrets.token_urlsafe(24)
        session.ticket_expires_at = time.time() + TICKET_TTL_SECONDS
        with self._lock:
            self._sessions[session.terminal_id] = session
        threading.Thread(
            target=self._pump,
            args=(session,),
            name=f"worker-pty-{session.terminal_id}",
            daemon=True,
        ).start()
        threading.Thread(
            target=self._capture_session_id,
            args=(canonical, workspace, resume_id),
            name=f"worker-session-id-{canonical}",
            daemon=True,
        ).start()
        return {
            "success": True,
            "terminal_id": session.terminal_id,
            "ticket": session.ticket,
            "cli_id": canonical,
            "binary": binary,
            "cwd": session.cwd,
            "folder": session.folder,
        }

    def attach(self, terminal_id: str, ticket: str) -> TerminalSession:
        with self._lock:
            session = self._sessions.get(str(terminal_id or ""))
            if not session or not session.alive:
                raise LookupError("终端会话不存在或已结束")
            if not session.ticket or session.ticket != str(ticket or ""):
                raise PermissionError("终端票据无效")
            if session.ticket_expires_at and session.ticket_expires_at < time.time():
                raise PermissionError("终端票据已过期")
            if session.attached:
                raise RuntimeError("终端已有连接的客户端")
            session.attached = True
            session.last_used_at = time.time()
            return session

    def detach(self, session: TerminalSession) -> None:
        session.attached = False
        session.last_used_at = time.time()

    def write(self, session: TerminalSession, data: str) -> None:
        if session.alive and data:
            try:
                session.process.write(str(data))
            except Exception:
                session.alive = False

    def resize(self, session: TerminalSession, rows: int, cols: int) -> None:
        if not session.alive:
            return
        try:
            session.process.setwinsize(max(8, min(int(rows), 120)), max(30, min(int(cols), 240)))
        except Exception:
            pass

    def get(self, terminal_id: str) -> Optional[TerminalSession]:
        with self._lock:
            return self._sessions.get(str(terminal_id or ""))

    def resolve(self, key: str, cwd: str) -> Optional[TerminalSession]:
        """Live session, or the shared workspace folder for file operations."""
        live = self.get(key)
        if live is not None:
            return live
        workspace = Path(cwd).expanduser().resolve()
        if not workspace.is_dir():
            return None
        return TerminalSession(
            terminal_id=str(key or "workspace"),
            folder=str(workspace),
            cli_id="",
            binary="",
            process=None,
            cwd=str(workspace),
            alive=False,
        )

    def _capture_session_id(self, cli_id: str, workspace: Path, previous: str) -> None:
        time.sleep(6)
        detected = _detect_cli_session(cli_id, workspace)
        if detected and detected != previous:
            try:
                _save_cli_session(workspace, cli_id, detected)
            except Exception:
                pass

    def list_history(self, cwd: str, limit: int = 100) -> list[dict]:
        """CLI sessions remembered in the shared workspace, newest first."""
        workspace = Path(cwd).expanduser().resolve()
        data = _load_cli_sessions(workspace)
        items = [
            {
                "cli_id": cli_id,
                "session_id": str(info.get("session_id") or ""),
                "updated_at": str(info.get("updated_at") or ""),
                "folder": str(workspace),
            }
            for cli_id, info in data.items()
            if isinstance(info, dict)
        ]
        items.sort(key=lambda item: item["updated_at"], reverse=True)
        return items[:limit]

    def close(self, terminal_id: str) -> None:
        with self._lock:
            session = self._sessions.pop(str(terminal_id or ""), None)
        if session and session.alive:
            try:
                session.process.terminate()
            except Exception:
                pass


terminal_manager = TerminalManager()
