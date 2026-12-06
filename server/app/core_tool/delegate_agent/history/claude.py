"""Claude Code — ~/.claude/projects/<slug>/<session-id>.jsonl"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

from server.app.core_tool.delegate_agent.adapters.session_probe import claude_session_roots

from .base import extract_text, history_message, normalize_timestamp, read_jsonl, session_id_matches_path


def list_session_files(*, session_id: str = "", limit: int = 20) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    sid = str(session_id or "").strip()
    for root in claude_session_roots():
        try:
            projects = [p for p in root.iterdir() if p.is_dir()] if root.is_dir() else []
        except Exception:
            projects = []
        if root.is_dir() and root.suffix != "":
            projects = [root] + projects
        search_dirs = projects or ([root] if root.is_dir() else [])
        files: List[Path] = []
        for folder in search_dirs[:40]:
            try:
                files.extend(folder.glob("*.jsonl"))
            except Exception:
                continue
        files.sort(key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)
        for path in files:
            if sid and not session_id_matches_path(sid, path):
                continue
            try:
                st = path.stat()
            except Exception:
                continue
            rows.append(
                {
                    "session_id": sid or path.stem,
                    "path": str(path),
                    "mtime": st.st_mtime,
                    "size": st.st_size,
                }
            )
            if len(rows) >= limit:
                return rows
    return rows


def fetch_messages(*, session_id: str, limit: int = 200) -> Dict[str, Any]:
    sid = str(session_id or "").strip()
    sessions = list_session_files(session_id=sid, limit=8)
    if not sessions:
        return {
            "ok": True,
            "messages": [],
            "sessions": [],
            "note": "未找到 Claude 历史（~/.claude/projects）",
            "roots": [str(p) for p in claude_session_roots()],
        }
    chosen = sessions[0]
    path = Path(chosen["path"])
    msgs: List[Dict[str, Any]] = []
    for obj in read_jsonl(path):
        msg = _parse_line(obj, session_id=sid or path.stem)
        if msg:
            msgs.append(msg)
    return {
        "ok": True,
        "messages": msgs[-limit:],
        "sessions": sessions[:5],
        "path": str(path),
        "mtime": chosen.get("mtime"),
        "size": chosen.get("size"),
        "note": f"claude · {path.name} · {min(len(msgs), limit)} msgs",
        "roots": [str(p) for p in claude_session_roots()],
    }


def _parse_line(obj: Dict[str, Any], *, session_id: str) -> Dict[str, Any] | None:
    typ = str(obj.get("type") or obj.get("kind") or "")
    ts = normalize_timestamp(obj.get("timestamp") or obj.get("ts") or obj.get("created_at"))
    if "tool" in typ and typ not in {"user", "assistant"}:
        return None
    msg = obj.get("message") if isinstance(obj.get("message"), dict) else None
    role = ""
    content = ""
    if msg:
        role = str(msg.get("role") or "")
        content = extract_text(msg.get("content"))
    if not content and obj.get("content") is not None:
        content = extract_text(obj.get("content"))
    if not role:
        if typ in {"user", "human", "user_message"}:
            role = "user"
        elif typ in {"assistant", "agent", "assistant_message"}:
            role = "assistant"
        else:
            return None
    ext = str(obj.get("uuid") or obj.get("id") or obj.get("messageId") or "")
    return history_message(
        role=role,
        content=content,
        ts=ts,
        source="claude",
        session_id=session_id,
        external_id=ext,
        raw_type=typ,
    )
