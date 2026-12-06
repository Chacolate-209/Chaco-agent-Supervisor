"""Antigravity CLI history — ~/.gemini/antigravity-cli/

Official layout:
  settings.json
  history.jsonl                 (prompt index: conversationId, display, timestamp, workspace)
  conversations/<uuid>.db       (per-conversation sqlite)
  cache/last_conversations.json (workspace -> last conversation id)
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, List

from server.app.core_tool.delegate_agent.adapters.session_probe import antigravity_home_dirs

from .base import extract_text, history_message, normalize_timestamp


def _homes() -> List[Path]:
    homes = antigravity_home_dirs()
    return homes or [Path.home() / ".gemini" / "antigravity-cli"]


def _history_files() -> List[Path]:
    return [home / "history.jsonl" for home in _homes() if (home / "history.jsonl").is_file()]


def _conversation_dbs() -> List[Path]:
    files: List[Path] = []
    for home in _homes():
        folder = home / "conversations"
        if not folder.is_dir():
            continue
        try:
            files.extend(sorted(folder.glob("*.db"), key=lambda p: p.stat().st_mtime, reverse=True))
        except Exception:
            continue
    return files


def list_session_files(*, session_id: str = "", limit: int = 20) -> List[Dict[str, Any]]:
    sid = str(session_id or "").strip()
    grouped: Dict[str, Dict[str, Any]] = {}
    for path in _history_files():
        try:
            with path.open("r", encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    text = line.strip()
                    if not text:
                        continue
                    try:
                        obj = json.loads(text)
                    except Exception:
                        continue
                    if not isinstance(obj, dict):
                        continue
                    cid = str(obj.get("conversationId") or obj.get("conversation_id") or "").strip()
                    if not cid:
                        continue
                    if sid and cid != sid:
                        continue
                    ts = obj.get("timestamp") or obj.get("time") or ""
                    row = grouped.get(cid) or {
                        "session_id": cid,
                        "path": str(path),
                        "title": "",
                        "workspace": "",
                        "mtime": 0.0,
                    }
                    display = str(obj.get("display") or obj.get("title") or "").strip()
                    if display:
                        row["title"] = display[:120]
                    workspace = str(obj.get("workspace") or "").strip()
                    if workspace:
                        row["workspace"] = workspace
                    stamp = normalize_timestamp(ts)
                    row["updated_at"] = stamp
                    try:
                        row["mtime"] = Path(path).stat().st_mtime
                    except Exception:
                        pass
                    grouped[cid] = row
        except Exception:
            continue

    for db in _conversation_dbs():
        cid = db.stem
        if sid and cid != sid:
            continue
        try:
            st = db.stat()
        except Exception:
            continue
        row = grouped.get(cid) or {
            "session_id": cid,
            "title": cid[:12],
            "workspace": "",
            "mtime": st.st_mtime,
        }
        row["path"] = str(db)
        row["mtime"] = max(float(row.get("mtime") or 0), float(st.st_mtime))
        grouped[cid] = row

    rows = list(grouped.values())
    rows.sort(key=lambda item: float(item.get("mtime") or 0), reverse=True)
    return rows[: max(1, int(limit or 20))]


def fetch_messages(*, session_id: str, limit: int = 200) -> Dict[str, Any]:
    sid = str(session_id or "").strip()
    sessions = list_session_files(session_id=sid, limit=8)
    if not sid:
        return {
            "ok": True,
            "messages": [],
            "sessions": sessions[:5],
            "note": "尚未绑定 Antigravity conversation_id",
            "roots": [str(p) for p in _homes()],
        }
    msgs = _from_sqlite(sid, limit=limit)
    if not msgs:
        msgs = _from_history_jsonl(sid, limit=limit)
    if not msgs and not sessions:
        return {
            "ok": True,
            "messages": [],
            "sessions": [],
            "note": "未找到 Antigravity 历史（~/.gemini/antigravity-cli）",
            "roots": [str(p) for p in _homes()],
        }
    chosen = sessions[0] if sessions else {}
    return {
        "ok": True,
        "messages": msgs[-limit:],
        "sessions": sessions[:5],
        "path": str(chosen.get("path") or ""),
        "mtime": chosen.get("mtime"),
        "note": f"antigravity · {sid[:12]} · {min(len(msgs), limit)} msgs",
        "roots": [str(p) for p in _homes()],
    }


def _from_history_jsonl(session_id: str, *, limit: int) -> List[Dict[str, Any]]:
    msgs: List[Dict[str, Any]] = []
    for path in _history_files():
        try:
            with path.open("r", encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    text = line.strip()
                    if not text:
                        continue
                    try:
                        obj = json.loads(text)
                    except Exception:
                        continue
                    if not isinstance(obj, dict):
                        continue
                    cid = str(obj.get("conversationId") or obj.get("conversation_id") or "").strip()
                    if cid != session_id:
                        continue
                    display = str(obj.get("display") or obj.get("text") or obj.get("content") or "").strip()
                    kind = str(obj.get("type") or "").strip().lower()
                    role = "user"
                    if kind in {"assistant", "model", "agent", "response"}:
                        role = "assistant"
                    elif kind in {"slash_command", "system"}:
                        role = "system"
                    msg = history_message(
                        role=role,
                        content=display,
                        ts=normalize_timestamp(obj.get("timestamp") or obj.get("time")),
                        source="antigravity",
                        session_id=session_id,
                        raw_type=kind or "history",
                    )
                    if msg:
                        msgs.append(msg)
        except Exception:
            continue
    return msgs[-limit:]


def _from_sqlite(session_id: str, *, limit: int) -> List[Dict[str, Any]]:
    msgs: List[Dict[str, Any]] = []
    for db in _conversation_dbs():
        if db.stem != session_id:
            continue
        try:
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            con.row_factory = sqlite3.Row
            cur = con.cursor()
            tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            for tname in ("messages", "message", "turns", "events", "parts"):
                if tname not in tables:
                    continue
                cols = [r[1] for r in cur.execute(f"PRAGMA table_info({tname})")]
                query = f"SELECT * FROM {tname} ORDER BY rowid ASC"
                try:
                    rows = list(cur.execute(query))
                except Exception:
                    continue
                for row in rows:
                    data = dict(row)
                    role = data.get("role") or data.get("author") or data.get("type")
                    content = extract_text(
                        data.get("content")
                        or data.get("text")
                        or data.get("display")
                        or data.get("message")
                        or data.get("body")
                    )
                    if not content:
                        continue
                    msg = history_message(
                        role=str(role or "assistant"),
                        content=content,
                        ts=normalize_timestamp(data.get("timestamp") or data.get("created_at") or data.get("time")),
                        source="antigravity",
                        session_id=session_id,
                        external_id=str(data.get("id") or ""),
                        raw_type=tname,
                    )
                    if msg:
                        msgs.append(msg)
                if msgs:
                    break
            con.close()
        except Exception:
            continue
        if msgs:
            break
    return msgs[-limit:]
