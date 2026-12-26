"""Durable, replayable output events for unattended CLI runs.

This deliberately models a terminal *transcript*, not a pseudo-terminal.  The
child never receives a user's stdin, while its stdout and stderr remain useful
to both the compact Intact preview and the full Workbench terminal.
"""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Callable, Dict, List

from server.app.core_tool.core.global_params import DATA_PATH


_MAX_EVENT_TEXT = 12_000
_DESKTOP_PET_SCOPES = {"intact_delegate", "intact_consult", "intact_audit"}
_pet_turn = ContextVar("desktop_pet_turn", default=None)
_SECRET_RE = re.compile(
    r"(?i)\b(api[_-]?key|access[_-]?token|auth(?:orization)?|secret|password)\b(\s*[:=]\s*)([^\s'\"`]+)"
)


class CliRunEventStore:
    """Append-only JSONL transcripts, addressed by a caller-owned run id."""

    def __init__(self) -> None:
        self.root = Path(DATA_PATH).resolve() / "cli_runs"
        self._lock = threading.RLock()
        self._next_seq: Dict[str, int] = {}
        # stdout arrives in arbitrary chunks; keep a per-channel tail so a JSON
        # line is emitted whole instead of being split across transcript events.
        self._tail: Dict[tuple, str] = {}
        self._celebrations: Dict[str, Dict[str, Any]] = {}

    def begin_pet_turn(self, conversation_id: str):
        return _pet_turn.set({"conversation_id": conversation_id, "runs": {}})

    def end_pet_turn(self, token, *, completed: bool) -> None:
        turn = _pet_turn.get()
        _pet_turn.reset(token)
        if not completed or not turn:
            return
        with self._lock:
            runs = list(turn["runs"].values())
            providers = sorted({run["provider"] for run in runs})
            if len(providers) < 2 or any(run["status"] != "completed" for run in runs):
                return
            now = time.time()
            self._celebrations = {
                key: notice for key, notice in self._celebrations.items()
                if notice["timestamp"] >= now - 60
            }
            self._celebrations[turn["conversation_id"]] = {
                "id": uuid.uuid4().hex, "providers": providers, "timestamp": now,
            }

    def recent_pet_celebration(self, conversation_id: str) -> Dict[str, Any]:
        with self._lock:
            notice = self._celebrations.get(conversation_id)
            return dict(notice) if notice and notice["timestamp"] >= time.time() - 60 else {}

    def start(self, run_id: str, *, scope: str, provider: str = "", metadata: Dict[str, Any] | None = None) -> None:
        key = self._validate_run_id(run_id)
        with self._lock:
            turn = _pet_turn.get()
            if turn and scope in _DESKTOP_PET_SCOPES and provider:
                if (metadata or {}).get("conversation_id") == turn["conversation_id"]:
                    turn["runs"][key] = {"provider": provider, "status": "running"}
            self._events_path(key).parent.mkdir(parents=True, exist_ok=True)
            meta_path = self._meta_path(key)
            if not meta_path.exists():
                payload = {
                    "run_id": key,
                    "scope": str(scope or "cli"),
                    "provider": str(provider or ""),
                    "created_at": time.time(),
                    "metadata": self._safe_metadata(metadata),
                }
                meta_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            self._next_seq.setdefault(key, self._read_last_seq(key) + 1)
        self.append(key, event_type="status", text="CLI run started", status="running")

    def sink(self, run_id: str) -> Callable[[str, str], None]:
        key = self._validate_run_id(run_id)

        def emit(channel: str, text: str) -> None:
            channel_name = str(channel or "stdout")
            buffer_key = (key, channel_name)
            with self._lock:
                pending = self._tail.get(buffer_key, "") + str(text or "")
                parts = pending.split("\n")
                self._tail[buffer_key] = parts.pop() if parts else ""
            # Keep complete lines only; the tail is flushed on lifecycle/final.
            for line in parts:
                if not line.strip():
                    continue
                normalized_type = "error" if channel_name.lower() == "stderr" else "text"
                self.append(
                    key,
                    event_type="output",
                    channel=channel_name,
                    text=line + "\n",
                    extra={"normalized_type": normalized_type},
                )
            try:
                from .run_controller import cli_run_controller

                if cli_run_controller.get(key):
                    cli_run_controller.update(key)
            except Exception:
                # Transcript delivery must never interrupt the delegated task.
                pass

        return emit

    def lifecycle(
        self,
        run_id: str,
        kind: str,
        *,
        text: str = "",
        status: str = "",
        extra: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        """Append one provider-neutral lifecycle event.

        Raw terminal output remains available as ``output`` events.  Consumers
        that need control state can rely on the bounded normalized kinds.
        """
        allowed = {
            "status",
            "tool_start",
            "tool_end",
            "approval_required",
            "question_required",
            "artifact",
            "final",
            "error",
        }
        normalized = str(kind or "status").strip().lower()
        if normalized not in allowed:
            normalized = "status"
        payload = dict(extra or {})
        payload["normalized_type"] = normalized
        if normalized in {"final", "error", "status"}:
            self._flush_tail(run_id)
        event = self.append(
            run_id,
            event_type="lifecycle",
            channel="system",
            text=text,
            status=status,
            extra=payload,
        )
        turn = _pet_turn.get()
        if turn and status in {"completed", "failed", "cancelled"}:
            with self._lock:
                if run_id in turn["runs"]:
                    turn["runs"][run_id]["status"] = status
        return event

    def _flush_tail(self, run_id: str) -> None:
        key = self._validate_run_id(run_id)
        with self._lock:
            tails = {k: v for k, v in self._tail.items() if k[0] == key and v.strip()}
            for k in list(tails):
                self._tail.pop(k, None)
        for (_, channel), text in tails.items():
            self.append(
                key,
                event_type="output",
                channel=channel,
                text=text,
                extra={"normalized_type": "error" if channel.lower() == "stderr" else "text"},
            )

    def append(
        self,
        run_id: str,
        *,
        event_type: str,
        text: str = "",
        channel: str = "system",
        status: str = "",
        extra: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        key = self._validate_run_id(run_id)
        with self._lock:
            path = self._events_path(key)
            path.parent.mkdir(parents=True, exist_ok=True)
            seq = self._next_seq.setdefault(key, self._read_last_seq(key) + 1)
            event: Dict[str, Any] = {
                "run_id": key,
                "seq": seq,
                "timestamp": time.time(),
                "type": str(event_type or "output"),
                "channel": str(channel or "system"),
                "text": self._redact(text),
            }
            if status:
                event["status"] = str(status)
            if isinstance(extra, dict):
                event.update(self._safe_metadata(extra))
            with path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n")
            self._next_seq[key] = seq + 1
            return event

    def read(self, run_id: str, *, after: int = 0, limit: int = 500) -> List[Dict[str, Any]]:
        key = self._validate_run_id(run_id)
        max_items = min(max(int(limit or 500), 1), 2_000)
        path = self._events_path(key)
        if not path.exists():
            return []
        items: List[Dict[str, Any]] = []
        with self._lock:
            try:
                with path.open("r", encoding="utf-8") as handle:
                    for line in handle:
                        try:
                            item = json.loads(line)
                        except (TypeError, ValueError):
                            continue
                        if not isinstance(item, dict) or int(item.get("seq") or 0) <= after:
                            continue
                        items.append(item)
                        if len(items) >= max_items:
                            break
            except OSError:
                return []
        return items

    def metadata(self, run_id: str) -> Dict[str, Any]:
        key = self._validate_run_id(run_id)
        try:
            payload = json.loads(self._meta_path(key).read_text(encoding="utf-8"))
        except (OSError, TypeError, ValueError):
            return {}
        return payload if isinstance(payload, dict) else {}

    def recent_completion(self, run_id: str, *, since: float) -> Dict[str, Any]:
        """Read the tail of a transcript for desktop notifications."""
        try:
            path = self._events_path(self._validate_run_id(run_id))
            with path.open("rb") as handle:
                handle.seek(0, 2)
                offset = max(0, handle.tell() - 128 * 1024)
                handle.seek(offset)
                if offset:
                    handle.readline()
                lines = handle.read(128 * 1024).splitlines()
            for line in reversed(lines):
                try:
                    event = json.loads(line)
                except (ValueError, UnicodeError):
                    continue
                if not isinstance(event, dict):
                    continue
                if float(event.get("timestamp") or 0) < since:
                    break
                if event.get("normalized_type") == "final" and event.get("status") == "completed":
                    return event
                if event.get("status") in {"failed", "cancelled"}:
                    break
        except (OSError, ValueError):
            pass
        return {}

    @staticmethod
    def _validate_run_id(run_id: str) -> str:
        key = str(run_id or "").strip()
        if not key or not re.fullmatch(r"[A-Za-z0-9._:-]{1,180}", key):
            raise ValueError("invalid CLI run id")
        return key

    def _events_path(self, run_id: str) -> Path:
        return self.root / run_id / "events.jsonl"

    def _meta_path(self, run_id: str) -> Path:
        return self.root / run_id / "meta.json"

    def _read_last_seq(self, run_id: str) -> int:
        path = self._events_path(run_id)
        if not path.exists():
            return 0
        last = 0
        try:
            with path.open("r", encoding="utf-8") as handle:
                for line in handle:
                    try:
                        last = max(last, int((json.loads(line) or {}).get("seq") or 0))
                    except (TypeError, ValueError):
                        continue
        except OSError:
            return last
        return last

    @staticmethod
    def _safe_metadata(value: Dict[str, Any] | None) -> Dict[str, Any]:
        if not isinstance(value, dict):
            return {}
        return {str(key): value for key, value in value.items() if str(key) not in {"prompt", "stdin", "command_args", "env"}}

    @staticmethod
    def _redact(value: object) -> str:
        text = str(value or "")
        if len(text) > _MAX_EVENT_TEXT:
            text = text[:_MAX_EVENT_TEXT] + "\n… output truncated by Chaco …"
        return _SECRET_RE.sub(r"\1\2[REDACTED]", text)


cli_run_event_store = CliRunEventStore()
