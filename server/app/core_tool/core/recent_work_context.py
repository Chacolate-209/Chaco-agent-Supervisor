"""Conversation-scoped Block continuity state for supervisor turns."""

from __future__ import annotations

import threading
import time
import hashlib
import json
import os
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from server.app.core_tool.core.global_params import DATA_PATH


def _normalize_text_list(values: Any, limit: int = 20) -> List[str]:
    if values is None:
        return []
    raw_values = [values] if isinstance(values, str) else (
        list(values) if isinstance(values, (list, tuple, set)) else [values]
    )
    normalized: List[str] = []
    for item in raw_values:
        text = str(item or "").strip()
        if text and text not in normalized:
            normalized.append(text)
        if len(normalized) >= limit:
            break
    return normalized


def _scope_key(conversation_id: str, session_id: str) -> str:
    conversation = str(conversation_id or "").strip()
    session = str(session_id or "").strip()
    if conversation:
        return "conversation:" + conversation
    if session:
        return "session:" + session
    return "global"


@dataclass
class ConversationBlockState:
    scope_key: str
    data_state: Dict[str, Any]
    selected_block_ids: List[int] = field(default_factory=list)
    file_names: List[str] = field(default_factory=list)
    turn_seq: int = 0
    updated_at: float = field(default_factory=time.time)


class ConversationBlockStateStore:
    """Conversation-scoped Block registry used across supervisor turns.

    Full Block bodies remain in this registry, while a new turn only promotes
    their compact briefs into the supervisor prompt. Checked bodies are
    deliberately turn-local and are not stored here.
    """

    def __init__(
        self,
        *,
        ttl_seconds: int = 7 * 24 * 60 * 60,
        max_scopes: int = 100,
        root: Path | None = None,
    ) -> None:
        self.ttl_seconds = max(60, int(ttl_seconds))
        self.max_scopes = max(1, int(max_scopes))
        self.root = (root or (Path(DATA_PATH).resolve() / "conversation_blocks")).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._states: Dict[str, ConversationBlockState] = {}
        self._lock = threading.RLock()

    def _state_path(self, key: str) -> Path:
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        return self.root / f"{digest}.json"

    @staticmethod
    def _decode_state(payload: Any) -> Optional[ConversationBlockState]:
        if not isinstance(payload, dict):
            return None
        try:
            return ConversationBlockState(
                scope_key=str(payload.get("scope_key") or ""),
                data_state=dict(payload.get("data_state") or {}),
                selected_block_ids=[int(item) for item in payload.get("selected_block_ids") or []],
                file_names=_normalize_text_list(payload.get("file_names")),
                turn_seq=max(0, int(payload.get("turn_seq") or 0)),
                updated_at=float(payload.get("updated_at") or time.time()),
            )
        except (TypeError, ValueError):
            return None

    def _load_disk(self, key: str) -> Optional[ConversationBlockState]:
        try:
            payload = json.loads(self._state_path(key).read_text(encoding="utf-8"))
        except Exception:
            return None
        state = self._decode_state(payload)
        if state is None or state.scope_key != key:
            return None
        return state

    def _save_disk(self, state: ConversationBlockState) -> None:
        path = self._state_path(state.scope_key)
        temp = path.with_suffix(path.suffix + ".tmp")
        payload = {
            "scope_key": state.scope_key,
            "data_state": state.data_state,
            "selected_block_ids": state.selected_block_ids,
            "file_names": state.file_names,
            "turn_seq": state.turn_seq,
            "updated_at": state.updated_at,
        }
        with temp.open("w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"), default=str)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)

    def load(self, *, conversation_id: str, session_id: str) -> Optional[ConversationBlockState]:
        key = _scope_key(conversation_id, session_id)
        now = time.time()
        with self._lock:
            self._prune_locked(now)
            state = self._states.get(key)
            if state is None:
                state = self._load_disk(key)
                if state is not None:
                    self._states[key] = state
            return deepcopy(state) if state is not None else None

    def save(
        self,
        *,
        conversation_id: str,
        session_id: str,
        data_state: Dict[str, Any],
        selected_block_ids: List[int],
        file_names: List[str],
        turn_seq: int = 0,
    ) -> None:
        key = _scope_key(conversation_id, session_id)
        if key == "global":
            return
        now = time.time()
        state = ConversationBlockState(
            scope_key=key,
            data_state=deepcopy(data_state if isinstance(data_state, dict) else {}),
            selected_block_ids=[int(item) for item in selected_block_ids[:96]],
            file_names=_normalize_text_list(file_names),
            turn_seq=max(0, int(turn_seq or 0)),
            updated_at=now,
        )
        with self._lock:
            self._prune_locked(now)
            self._states[key] = state
            self._save_disk(state)
            if len(self._states) > self.max_scopes:
                oldest = sorted(self._states.values(), key=lambda item: item.updated_at)
                for item in oldest[: len(self._states) - self.max_scopes]:
                    self._states.pop(item.scope_key, None)

    def delete(self, *, conversation_id: str, session_id: str) -> bool:
        """Drop a conversation's Block state (used by "clear context")."""
        key = _scope_key(conversation_id, session_id)
        if key == "global":
            return False
        with self._lock:
            self._states.pop(key, None)
            try:
                self._state_path(key).unlink()
                return True
            except FileNotFoundError:
                return False
            except OSError:
                return False

    def _prune_locked(self, now: float) -> None:
        cutoff = now - self.ttl_seconds
        # This TTL only bounds the in-process cache. Disk state belongs to the
        # conversation and survives restarts and long pauses.
        stale = [key for key, state in self._states.items() if state.updated_at < cutoff]
        for key in stale:
            self._states.pop(key, None)


conversation_block_state_store = ConversationBlockStateStore()
