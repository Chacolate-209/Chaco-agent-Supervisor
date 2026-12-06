"""Codex CLI — ~/.codex/sessions/**/rollout*.jsonl"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

from server.app.core_tool.delegate_agent.adapters.session_probe import codex_session_roots

from .base import history_message, normalize_timestamp, read_jsonl, session_id_matches_path


def list_session_files(*, session_id: str = "", limit: int = 20) -> List[Dict[str, Any]]:
    files: List[Path] = []
    for root in codex_session_roots():
        try:
            year_dirs = sorted([p for p in root.iterdir() if p.is_dir()], reverse=True)[:4]
        except Exception:
            year_dirs = []
        walk = year_dirs or [root]
        for year in walk:
            try:
                month_dirs = sorted([p for p in year.iterdir() if p.is_dir()], reverse=True)[:6] if year != root else [year]
            except Exception:
                month_dirs = [year]
            for month in month_dirs:
                try:
                    day_dirs = sorted([p for p in month.iterdir() if p.is_dir()], reverse=True)[:10]
                except Exception:
                    day_dirs = []
                for target in (day_dirs or [month]):
                    try:
                        rolled = list(target.glob("rollout*.jsonl")) or list(target.glob("*.jsonl"))
                    except Exception:
                        rolled = []
                    files.extend(rolled)
                    if len(files) >= limit * 6:
                        break
    files.sort(key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)
    rows: List[Dict[str, Any]] = []
    for path in files:
        if session_id and not session_id_matches_path(session_id, path):
            continue
        try:
            st = path.stat()
        except Exception:
            continue
        rows.append({"session_id": session_id or path.stem, "path": str(path), "mtime": st.st_mtime, "size": st.st_size})
        if len(rows) >= limit:
            break
    return rows


def fetch_messages(*, session_id: str, limit: int = 200) -> Dict[str, Any]:
    sid = str(session_id or "").strip()
    sessions = list_session_files(session_id=sid, limit=8)
    if not sessions:
        return {
            "ok": True,
            "messages": [],
            "sessions": [],
            "note": "未找到 Codex 历史（~/.codex/sessions）",
            "roots": [str(p) for p in codex_session_roots()],
        }
    chosen = sessions[0]
    path = Path(chosen["path"])
    msgs: List[Dict[str, Any]] = []
    for obj in read_jsonl(path):
        msg = _parse_line(obj, session_id=sid or chosen.get("session_id") or "")
        if msg:
            msgs.append(msg)
    return {
        "ok": True,
        "messages": msgs[-limit:],
        "sessions": sessions[:5],
        "path": str(path),
        "mtime": chosen.get("mtime"),
        "size": chosen.get("size"),
        "note": f"codex · {path.name} · {min(len(msgs), limit)} msgs",
        "roots": [str(p) for p in codex_session_roots()],
    }


def _parse_line(obj: Dict[str, Any], *, session_id: str) -> Dict[str, Any] | None:
    typ = str(obj.get("type") or obj.get("kind") or "")
    ts = normalize_timestamp(obj.get("timestamp") or obj.get("ts") or obj.get("created_at"))
    payload = obj.get("payload") if isinstance(obj.get("payload"), dict) else {}
    if typ == "event_msg":
        et = str(payload.get("type") or "")
        if et == "user_message":
            return history_message(
                role="user",
                content=str(payload.get("message") or ""),
                ts=ts,
                source="codex",
                session_id=session_id,
                raw_type=et,
            )
        if et == "agent_message":
            return history_message(
                role="assistant",
                content=str(payload.get("message") or ""),
                ts=ts,
                source="codex",
                session_id=session_id,
                raw_type=et,
            )
        # Reasoning/delta events are diagnostic protocol, not conversation.
        # The execution terminal keeps those details when needed.
        if et in {"agent_reasoning", "agent_reasoning_delta"}:
            return None
        return None
    if typ == "response_item":
        role = str(payload.get("role") or "")
        if role in {"developer", "function_call", "function_call_output", "reasoning", "tool"}:
            return None
        if role not in {"user", "assistant"}:
            return None
        from .base import extract_text

        content = extract_text(payload.get("content") or payload.get("text") or payload.get("message"))
        return history_message(
            role=role,
            content=content,
            ts=ts,
            source="codex",
            session_id=session_id,
            external_id=str(payload.get("id") or ""),
            raw_type=typ,
        )
    return None
