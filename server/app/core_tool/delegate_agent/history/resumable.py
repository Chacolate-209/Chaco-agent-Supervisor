"""Best-effort history reader for structured, resumable third-party CLIs.

The authoritative user interface for these providers is their native TUI.
This reader exists so Chaco can also rebuild a compact transcript after a
backend run without ever rendering JSON/JSONL envelopes in the dialogue pane.
Unknown event types are deliberately ignored.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from ..adapters.session_probe import (
    cursor_agent_session_roots,
    github_copilot_session_roots,
    kiro_session_roots,
    qwen_session_roots,
)
from .base import history_message, normalize_timestamp, read_jsonl, session_id_matches_path


_ROOTS = {
    "qwen": qwen_session_roots,
    "github_copilot": github_copilot_session_roots,
    "cursor_agent": cursor_agent_session_roots,
    "kiro": kiro_session_roots,
}

_SESSION_KEYS = ("session_id", "sessionId", "conversation_id", "conversationId", "chat_id", "chatId")


def _session_id(value: Any, *, depth: int = 0) -> str:
    if depth > 6:
        return ""
    if isinstance(value, list):
        for item in value:
            found = _session_id(item, depth=depth + 1)
            if found:
                return found
        return ""
    if not isinstance(value, dict):
        return ""
    for key in _SESSION_KEYS:
        found = str(value.get(key) or "").strip()
        if found:
            return found
    for key in ("data", "payload", "message", "session", "metadata"):
        found = _session_id(value.get(key), depth=depth + 1)
        if found:
            return found
    return ""


def _paths(provider: str) -> List[Path]:
    roots = _ROOTS.get(str(provider or "").strip().lower())
    if roots is None:
        return []
    found: List[Path] = []
    seen: set[str] = set()
    for root in roots():
        if not root.is_dir():
            continue
        try:
            candidates = list(root.rglob("*.jsonl"))
        except OSError:
            continue
        for path in candidates:
            key = str(path)
            if key in seen:
                continue
            seen.add(key)
            found.append(path)
    found.sort(key=lambda path: path.stat().st_mtime if path.exists() else 0.0, reverse=True)
    return found[:2000]


def _file_session_id(provider: str, path: Path) -> str:
    if provider == "github_copilot" and path.name.lower() == "events.jsonl":
        return path.parent.name
    for event in read_jsonl(path, max_lines=40):
        found = _session_id(event)
        if found:
            return found
    return path.stem


def _find(provider: str, session_id: str) -> Optional[Path]:
    wanted = str(session_id or "").strip()
    for path in _paths(provider):
        if session_id_matches_path(wanted, path) or _file_session_id(provider, path) == wanted:
            return path
    return None


def list_session_files(
    *,
    provider: str,
    session_id: str = "",
    limit: int = 40,
) -> List[Dict[str, Any]]:
    wanted = str(session_id or "").strip()
    rows: List[Dict[str, Any]] = []
    for path in _paths(provider):
        sid = _file_session_id(provider, path)
        if wanted and sid != wanted and not session_id_matches_path(wanted, path):
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        rows.append(
            {
                "session_id": sid,
                "path": str(path),
                "mtime": stat.st_mtime,
                "size": stat.st_size,
                "provider": provider,
            }
        )
        if len(rows) >= max(1, int(limit or 40)):
            break
    return rows


def _payload(event: Dict[str, Any]) -> Dict[str, Any]:
    for key in ("data", "payload", "message"):
        value = event.get(key)
        if isinstance(value, dict):
            return value
    return event


def _dialogue_text(value: Any, *, depth: int = 0) -> str:
    """Extract human dialogue without stringifying unknown JSON objects."""
    if depth > 6 or value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        return "".join(_dialogue_text(item, depth=depth + 1) for item in value)
    if not isinstance(value, dict):
        return ""
    block_type = str(value.get("type") or "").strip().lower()
    if block_type in {"tool_use", "tool_result", "function_call", "thinking", "reasoning"}:
        return ""
    for key in ("text", "content", "result", "response", "answer", "output_text"):
        if key in value:
            text = _dialogue_text(value.get(key), depth=depth + 1)
            if text:
                return text
    return ""


def _event_message(event: Dict[str, Any]) -> tuple[str, str, str, str]:
    payload = _payload(event)
    event_type = str(event.get("type") or event.get("event") or payload.get("type") or "").strip().lower()
    role = str(event.get("role") or payload.get("role") or "").strip().lower()
    if not role:
        if event_type == "user" or "user_message" in event_type:
            role = "user"
        elif event_type == "assistant" or any(token in event_type for token in ("assistant_message", "agent_message")):
            role = "assistant"
    if role not in {"user", "human", "assistant", "agent", "model", "ai"}:
        return "", "", "", event_type
    content = (
        payload.get("content")
        or payload.get("text")
        or payload.get("result")
        or event.get("content")
        or event.get("text")
        or event.get("result")
    )
    text = _dialogue_text(content).strip()
    timestamp = normalize_timestamp(
        event.get("timestamp")
        or event.get("created_at")
        or payload.get("timestamp")
        or payload.get("created_at")
    )
    return role, text, timestamp, event_type


def fetch_messages(*, provider: str, session_id: str, limit: int = 200) -> Dict[str, Any]:
    name = str(provider or "").strip().lower()
    sid = str(session_id or "").strip()
    path = _find(name, sid)
    if path is None:
        return {"ok": True, "messages": [], "note": "未找到本机 CLI 历史文件"}

    messages: List[Dict[str, Any]] = []
    for index, event in enumerate(read_jsonl(path)):
        role, text, timestamp, event_type = _event_message(event)
        if not text:
            continue
        item = history_message(
            role=role,
            content=text,
            ts=timestamp,
            source=name,
            session_id=sid,
            external_id=str(event.get("uuid") or event.get("id") or index),
            raw_type=event_type,
        )
        if item is None:
            continue
        # Cursor's stream history may store assistant chunks separately.
        if (
            name == "cursor_agent"
            and messages
            and item.get("role") == "assistant"
            and messages[-1].get("role") == "assistant"
            and event_type == "assistant"
        ):
            messages[-1]["text"] = str(messages[-1].get("text") or "") + str(item.get("text") or "")
            continue
        messages.append(item)
    return {
        "ok": True,
        "messages": messages[-max(1, int(limit or 200)) :],
        "path": str(path),
    }

