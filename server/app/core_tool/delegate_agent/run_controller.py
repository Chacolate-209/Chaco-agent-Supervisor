"""Durable lifecycle control for supervisor-owned local CLI runs.

The provider adapters stay synchronous.  This controller adds a small shared
control plane around them: status survives a restart, a live process can be
cancelled, and a user instruction can be queued for the next same-session
turn.  It deliberately does not parse or approve provider tool calls.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Callable, Dict, Iterator

from server.app.core_tool.core.global_params import DATA_PATH


TERMINAL_STATES = {"completed", "failed", "cancelled"}
ACTIVE_STATES = {"queued", "running", "recovering", "continuing", "cancelling"}
_CURRENT_RUN_ID: ContextVar[str] = ContextVar("chaco_cli_run_id", default="")


class CliRunController:
    def __init__(self) -> None:
        self.root = Path(DATA_PATH).resolve() / "cli_runs"
        self._lock = threading.RLock()
        self._processes: Dict[str, Any] = {}
        self._terminators: Dict[str, Callable[[Any], None]] = {}
        self.recover_orphaned_runs()

    def recover_orphaned_runs(self) -> int:
        """Close states whose owning server process disappeared.

        Stable task packages perform the actual retry/recovery.  The run ledger
        must not pretend an old OS process is still controllable after restart.
        """
        recovered = 0
        if not self.root.exists():
            return recovered
        for path in self.root.glob("*/state.json"):
            try:
                state = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, TypeError, ValueError):
                continue
            if not isinstance(state, dict) or str(state.get("status") or "").lower() not in ACTIVE_STATES:
                continue
            now = time.time()
            state.update(
                {
                    "status": "failed",
                    "updated_at": now,
                    "finished_at": now,
                    "failure_code": "server_restarted",
                    "blocker": {
                        "kind": "server_restarted",
                        "message": "The owning server restarted; the stable task package may resume this work.",
                        "retryable": True,
                    },
                }
            )
            try:
                self._write(str(state.get("run_id") or path.parent.name), state)
                recovered += 1
            except (OSError, ValueError):
                continue
        return recovered

    def create(
        self,
        run_id: str,
        *,
        scope: str,
        provider: str,
        metadata: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        key = self._validate(run_id)
        now = time.time()
        state = {
            "schema_version": 1,
            "run_id": key,
            "scope": str(scope or "cli"),
            "provider": str(provider or ""),
            "status": "queued",
            "created_at": now,
            "updated_at": now,
            "started_at": None,
            "finished_at": None,
            "last_activity_at": now,
            "attempt": 0,
            "auto_continuation_count": 0,
            "interruption_recovery_count": 0,
            "cancel_requested": False,
            "cancel_reason": "",
            "pending_instruction": None,
            "failure_code": "",
            "blocker": None,
            "result_capsule": None,
            "metadata": self._safe_metadata(metadata),
        }
        with self._lock:
            previous = self.get(key)
            if previous:
                state["created_at"] = previous.get("created_at") or now
            self._write(key, state)
        return state

    def get(self, run_id: str) -> Dict[str, Any]:
        key = self._validate(run_id)
        try:
            value = json.loads(self._path(key).read_text(encoding="utf-8"))
        except (OSError, TypeError, ValueError):
            return {}
        return value if isinstance(value, dict) else {}

    def update(self, run_id: str, *, status: str = "", **changes: Any) -> Dict[str, Any]:
        key = self._validate(run_id)
        with self._lock:
            state = self.get(key)
            if not state:
                state = self.create(key, scope="cli", provider="", metadata={})
            now = time.time()
            normalized_status = str(status or "").strip().lower()
            if normalized_status:
                state["status"] = normalized_status
                if normalized_status == "running" and not state.get("started_at"):
                    state["started_at"] = now
                if normalized_status in TERMINAL_STATES:
                    state["finished_at"] = now
                    self._processes.pop(key, None)
                    self._terminators.pop(key, None)
            for name, value in changes.items():
                if name in {"run_id", "created_at"}:
                    continue
                state[str(name)] = value
            state["updated_at"] = now
            if changes.get("touch", True):
                state["last_activity_at"] = now
            state.pop("touch", None)
            self._write(key, state)
            return state

    def start_attempt(self, run_id: str, *, status: str = "running") -> Dict[str, Any]:
        current = self.get(run_id)
        return self.update(
            run_id,
            status=status,
            attempt=int(current.get("attempt") or 0) + 1,
        )

    def attach_process(
        self,
        run_id: str,
        process: Any,
        *,
        terminate: Callable[[Any], None],
    ) -> None:
        key = self._validate(run_id)
        with self._lock:
            self._processes[key] = process
            self._terminators[key] = terminate
        self.update(key, status="running", pid=getattr(process, "pid", None))

    def detach_process(self, run_id: str) -> None:
        key = self._validate(run_id)
        with self._lock:
            self._processes.pop(key, None)
            self._terminators.pop(key, None)

    def request_cancel(self, run_id: str, *, reason: str = "") -> Dict[str, Any]:
        key = self._validate(run_id)
        state = self.get(key)
        if not state:
            return {}
        if str(state.get("status") or "").lower() in TERMINAL_STATES:
            return state
        state = self.update(
            key,
            status="cancelling",
            cancel_requested=True,
            cancel_reason=str(reason or "user_requested")[:500],
        )
        with self._lock:
            process = self._processes.get(key)
            terminate = self._terminators.get(key)
        if process is not None and terminate is not None:
            try:
                terminate(process)
            except Exception:
                pass
        return state

    def cancel_all(self, *, scope: str = "", reason: str = "server_shutdown") -> int:
        """Cancel every active run owned by this process (used on shutdown)."""
        cancelled = 0
        for path in self.root.glob("*/state.json"):
            try:
                state = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, TypeError, ValueError):
                continue
            if not isinstance(state, dict):
                continue
            if str(state.get("status") or "").lower() not in ACTIVE_STATES:
                continue
            if scope and str(state.get("scope") or "") != scope:
                continue
            run_id = str(state.get("run_id") or path.parent.name).strip()
            if not run_id:
                continue
            try:
                self.request_cancel(run_id, reason=reason)
                cancelled += 1
            except Exception:
                continue
        return cancelled

    def is_cancel_requested(self, run_id: str) -> bool:
        state = self.get(run_id)
        return bool(state.get("cancel_requested"))

    def queue_instruction(self, run_id: str, text: str, *, kind: str = "steer") -> Dict[str, Any]:
        instruction = str(text or "").strip()
        if not instruction:
            raise ValueError("instruction is required")
        state = self.get(run_id)
        if not state:
            return {}
        if str(state.get("status") or "").lower() in TERMINAL_STATES:
            raise ValueError("CLI run is already finished")
        return self.update(
            run_id,
            pending_instruction={
                "id": uuid.uuid4().hex,
                "kind": str(kind or "steer")[:32],
                "text": instruction[:8000],
                "created_at": time.time(),
            },
        )

    def take_instruction(self, run_id: str) -> Dict[str, Any]:
        key = self._validate(run_id)
        with self._lock:
            state = self.get(key)
            value = state.get("pending_instruction") if isinstance(state.get("pending_instruction"), dict) else {}
            if value:
                self.update(key, pending_instruction=None)
            return dict(value)

    @contextmanager
    def bind(self, run_id: str) -> Iterator[None]:
        token = _CURRENT_RUN_ID.set(self._validate(run_id))
        try:
            yield
        finally:
            _CURRENT_RUN_ID.reset(token)

    @staticmethod
    def current_run_id() -> str:
        return _CURRENT_RUN_ID.get()

    @staticmethod
    def _safe_metadata(value: Dict[str, Any] | None) -> Dict[str, Any]:
        if not isinstance(value, dict):
            return {}
        denied = {"prompt", "stdin", "command_args", "env"}
        return {str(key): item for key, item in value.items() if str(key) not in denied}

    @staticmethod
    def _validate(run_id: str) -> str:
        import re

        key = str(run_id or "").strip()
        if not key or not re.fullmatch(r"[A-Za-z0-9._:-]{1,180}", key):
            raise ValueError("invalid CLI run id")
        return key

    def _path(self, run_id: str) -> Path:
        return self.root / run_id / "state.json"

    def _write(self, run_id: str, state: Dict[str, Any]) -> None:
        path = self._path(run_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
        temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        temporary.replace(path)


cli_run_controller = CliRunController()

