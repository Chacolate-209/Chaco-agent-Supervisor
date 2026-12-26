"""Bounded context assembled for the independent schedule manager.

A planned wake is only useful if it can see *what changed since the last time
it looked*.  The context therefore has three layers:

1. the current moment and the wake's own envelope (goal / allow / chain depth);
2. the previous run of the same chain, including what it promised to check next;
3. a bounded "since last run" diff of the things this system actually owns:
   workspace files, conversations, memory facts and calendar changes.

Everything here fails open and is size-bounded: a broken source must never stop
a wake from running.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from .history_manager import history_manager
from .memory_identity import get_memory_owner_session_id
from .schedule_manager import schedule_manager
from .schedule_runs import chain_summary, last_wake_run
from .schedule_time_parser import schedule_now

_SKIP_DIRS = {"node_modules", ".git", "__pycache__", "dist", "dist-electron", ".venv", "venv"}
_MAX_FILES = 12
_MAX_CONVERSATIONS = 6
_MAX_MEMORY = 6
_MAX_SCHEDULES = 8


def _compact(value: Any, limit: int = 320) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[: max(1, limit - 1)].rstrip() + "…"


def _parse_ts(value: Any) -> Optional[datetime]:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "").replace("+00:00", ""))
    except ValueError:
        pass
    for fmt, size in (
        ("%Y-%m-%d %H:%M:%S", 19),
        ("%Y-%m-%d %H:%M", 16),
        ("%Y-%m-%d", 10),
    ):
        try:
            return datetime.strptime(raw[:size], fmt)
        except ValueError:
            continue
    return None


def _timeline_nodes() -> List[Dict[str, Any]]:
    try:
        from server.app.core_tool.services.life_events.service import list_timeline

        payload = list_timeline(schedule_now().date().isoformat())
        rows = payload.get("nodes") if isinstance(payload, dict) else []
    except Exception:
        rows = []
    result: List[Dict[str, Any]] = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        result.append(
            {
                "id": str(row.get("id") or ""),
                "time_start": str(row.get("time_start") or ""),
                "time_end": str(row.get("time_end") or ""),
                "kind": str(row.get("kind") or ""),
                "status": str(row.get("schedule_status") or ""),
                "text": _compact(row.get("text") or row.get("affairs") or row.get("text_preview"), 240),
            }
        )
    return result[:40]


def _related_memory(query: str) -> List[Dict[str, Any]]:
    if not str(query or "").strip():
        return []
    try:
        from server.app.core_tool.core.tinydb_util import db_manager

        rows = db_manager.query_semantic_facts(str(query), top_k=6)
    except Exception:
        rows = []
    result: List[Dict[str, Any]] = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        text = _compact(row.get("text") or row.get("value") or row.get("content"), 260)
        if not text:
            continue
        result.append(
            {
                "memory_id": str(row.get("memory_id") or row.get("id") or ""),
                "status": str(row.get("status") or ""),
                "text": text,
            }
        )
    return result


def _recent_conversations(
    target_conversation_id: str = "", limit: int = 5
) -> List[Dict[str, Any]]:
    session_id = get_memory_owner_session_id()
    if target_conversation_id:
        records = history_manager.get_conversation_records(
            target_conversation_id,
            session_id=session_id,
            limit=limit,
        )
        return [
            {
                "conversation_id": target_conversation_id,
                "timestamp": str(row.get("timestamp") or ""),
                "user": _compact(row.get("user_input"), 260),
                "assistant": _compact(row.get("assistant_response"), 320),
            }
            for row in records
        ]

    rows = history_manager.get_recent_records(limit=max(10, limit), session_id=session_id)
    return [
        {
            "conversation_id": str(row.get("conversation_id") or ""),
            "timestamp": str(row.get("timestamp") or ""),
            "user": _compact(row.get("user_input"), 220),
            "assistant": _compact(row.get("assistant_response"), 280),
        }
        for row in rows
    ]


def _conversations_since(target_conversation_id: str, since: datetime) -> List[Dict[str, Any]]:
    """New turns since the last look, not the last five turns overall."""
    try:
        session_id = get_memory_owner_session_id()
        if target_conversation_id:
            rows = history_manager.get_conversation_records(
                target_conversation_id, session_id=session_id, limit=20
            )
        else:
            rows = history_manager.get_recent_records(limit=40, session_id=session_id)
    except Exception:
        return []
    result: List[Dict[str, Any]] = []
    for row in rows or []:
        stamp = _parse_ts(row.get("timestamp"))
        if stamp is None or stamp <= since:
            continue
        result.append(
            {
                "conversation_id": str(row.get("conversation_id") or ""),
                "timestamp": str(row.get("timestamp") or ""),
                "user": _compact(row.get("user_input"), 220),
                "assistant": _compact(row.get("assistant_response"), 260),
            }
        )
    return result[-_MAX_CONVERSATIONS:]


def _memory_since(query: str, since: datetime) -> List[Dict[str, Any]]:
    if not str(query or "").strip():
        return []
    try:
        from server.app.core_tool.core.tinydb_util import db_manager

        rows = db_manager.query_semantic_facts(str(query), top_k=24)
    except Exception:
        return []
    result: List[Dict[str, Any]] = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        stamp = _parse_ts(row.get("updated_at") or row.get("last_observed_at") or row.get("observed_at"))
        if stamp is None or stamp <= since:
            continue
        text = _compact(row.get("text") or row.get("value"), 240)
        if not text:
            continue
        result.append(
            {
                "memory_id": str(row.get("memory_id") or row.get("id") or ""),
                "status": str(row.get("status") or ""),
                "text": text,
            }
        )
    return result[-_MAX_MEMORY:]


def _schedules_since(since: datetime) -> List[Dict[str, Any]]:
    try:
        rows = list(schedule_manager.list_all()) + list(schedule_manager.list_history(limit=80))
    except Exception:
        return []
    changed: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        row_id = str(row.get("id") or "")
        if not row_id or row_id in seen:
            continue
        stamp = _parse_ts(
            row.get("completed_at") or row.get("archived_at") or row.get("created_at")
        )
        if stamp is None or stamp <= since:
            continue
        seen.add(row_id)
        changed.append(
            {
                "id": schedule_manager.display_id(row),
                "date": str(row.get("date") or ""),
                "kind": str(row.get("kind") or ""),
                "status": str(row.get("status") or ""),
                "affairs": _compact(row.get("affairs"), 120),
            }
        )
    return changed[-_MAX_SCHEDULES:]


def _workspace_files(origin_conversation_id: str, since: datetime) -> List[Dict[str, Any]]:
    """Files the executor touched since the last look (bounded walk)."""
    if not origin_conversation_id:
        return []
    try:
        from server.app.core_tool.delegate_agent.agent_threads import conversation_agent_store

        root = str(conversation_agent_store.get_conversation_workspace(origin_conversation_id) or "")
    except Exception:
        return []
    base = Path(root) if root else None
    if base is None or not base.is_dir():
        return []
    cutoff = since.timestamp()
    found: List[Dict[str, Any]] = []
    visited = 0
    try:
        for current, dirnames, filenames in os.walk(base):
            visited += 1
            if visited > 120:
                break
            depth = len(Path(current).relative_to(base).parts)
            if depth >= 3:
                dirnames[:] = []
            dirnames[:] = [name for name in dirnames if name not in _SKIP_DIRS and not name.startswith(".")]
            for name in filenames:
                if name.startswith("."):
                    continue
                path = Path(current) / name
                try:
                    stat = path.stat()
                except OSError:
                    continue
                if stat.st_mtime <= cutoff:
                    continue
                found.append(
                    {
                        "path": str(path.relative_to(base)).replace("\\", "/"),
                        "modified_at": datetime.fromtimestamp(stat.st_mtime).strftime(
                            "%Y-%m-%d %H:%M:%S"
                        ),
                        "size": int(stat.st_size),
                    }
                )
    except Exception:
        pass
    found.sort(key=lambda item: item["modified_at"], reverse=True)
    return found[:_MAX_FILES]


def _default_conversation(limit: int = 8) -> Dict[str, Any]:
    """The home conversation: the one place the wake module is attached to.

    The wake reads the home conversation's default note (stored in the shared
    file area), its compressed-context summary, and the separate internal
    wake-push log so later wakes can recall what was pushed.
    """
    try:
        from .memory_identity import SHARED_CONVERSATION_ID
    except Exception:
        return {}
    memory = ""
    compressed_context = ""
    pushes = ""
    try:
        from server.app.core_tool.core.supervisor_library import read_conversation_note

        memory = read_conversation_note(SHARED_CONVERSATION_ID, max_chars=12000)
    except Exception:
        memory = ""
    try:
        from .context_compression import context_compression_store

        compressed_context = context_compression_store.render_context(SHARED_CONVERSATION_ID)
    except Exception:
        compressed_context = ""
    try:
        from .wake_push_log import wake_push_log

        pushes = wake_push_log.render_context(SHARED_CONVERSATION_ID)
    except Exception:
        pushes = ""
    return {
        "conversation_id": SHARED_CONVERSATION_ID,
        "memory": memory,
        "compressed_context": compressed_context,
        "pushes": pushes,
        "recent": _recent_conversations(SHARED_CONVERSATION_ID, limit=limit),
    }


def _envelope(item: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "goal": str(item.get("agent_task") or item.get("affairs") or "").strip(),
        "chain_id": str(item.get("wake_chain_id") or ""),
        "depth": int(item.get("wake_depth") or 0),
        "why": str(item.get("wake_why") or ""),
        "origin_conversation_id": str(item.get("origin_conversation_id") or ""),
    }


def build_schedule_context(schedule: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    item = dict(schedule or {})
    target_conversation_id = str(item.get("origin_conversation_id") or "").strip()
    timeline = _timeline_nodes()
    goal = str(item.get("agent_task") or item.get("affairs") or "").strip()

    chain_id = str(item.get("wake_chain_id") or item.get("id") or "").strip()
    previous = last_wake_run(chain_id=chain_id) if chain_id else None
    since = _parse_ts((previous or {}).get("at"))
    if since is None:
        since = _parse_ts(item.get("created_at"))
    if since is None:
        since = schedule_now() - timedelta(hours=24)

    query_parts = [
        goal,
        *[str(row.get("text") or "") for row in timeline[:16]],
    ]
    memory_query = " ".join(part for part in query_parts if part)[:1800]
    pending = [
        {
            "id": schedule_manager.display_id(row),
            "date": str(row.get("date") or ""),
            "kind": str(row.get("kind") or "schedule"),
            "affairs": _compact(row.get("affairs"), 180),
        }
        for row in schedule_manager.list_today()
        if row.get("status") == schedule_manager.STATUS_PENDING
    ][:16]

    previous_decision = {}
    previous_result = ""
    if isinstance(previous, dict):
        if isinstance(previous.get("decision"), dict):
            previous_decision = dict(previous["decision"])
        payload = previous.get("result") if isinstance(previous.get("result"), dict) else {}
        previous_result = str(payload.get("content") or previous.get("content") or "")[:1200]

    return {
        "now": schedule_now().isoformat(timespec="seconds"),
        "schedule": item,
        "wake_envelope": _envelope(item) if item else {},
        "last_run": (
            {
                "at": str(previous.get("at") or ""),
                "outcome": str(previous_decision.get("outcome") or ""),
                "content": previous_result,
                "promised_next": previous_decision.get("next") or None,
            }
            if isinstance(previous, dict)
            else None
        ),
        "chain": chain_summary(chain_id) if chain_id else {},
        "since_last_run": {
            "since": since.strftime("%Y-%m-%d %H:%M:%S"),
            "workspace_files": _workspace_files(target_conversation_id, since),
            "conversations": _conversations_since(target_conversation_id, since),
            "memory": _memory_since(memory_query, since),
            "schedules": _schedules_since(since),
        },
        "today_timeline": timeline,
        "pending_today": pending,
        "default_conversation": _default_conversation(),
        "related_memory": _related_memory(memory_query),
        "recent_conversations": _recent_conversations(target_conversation_id),
        "target_conversation_id": target_conversation_id,
    }
