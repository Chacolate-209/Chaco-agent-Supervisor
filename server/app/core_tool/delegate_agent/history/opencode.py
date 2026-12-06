"""OpenCode — ~/.local/share/opencode (sqlite / json)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, List

from server.app.core_tool.delegate_agent.adapters.session_probe import opencode_session_roots

from .base import extract_text, history_message, normalize_timestamp, read_jsonl, session_id_matches_path


def list_session_files(*, session_id: str = "", limit: int = 20) -> List[Dict[str, Any]]:
    files: List[Path] = []
    for root in opencode_session_roots():
        try:
            files.extend(root.rglob("*.jsonl"))
            files.extend(root.rglob("*.db"))
            files.extend(root.rglob("*.sqlite"))
        except Exception:
            continue
    files.sort(key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)
    rows: List[Dict[str, Any]] = []
    sid = str(session_id or "").strip()
    for path in files:
        if sid and not session_id_matches_path(sid, path) and sid not in str(path):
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
            break
    return rows


def _db_candidates() -> List[Path]:
    dbs: List[Path] = []
    for root in opencode_session_roots():
        try:
            dbs.extend(root.rglob("*.db"))
            dbs.extend(root.rglob("*.sqlite"))
            dbs.extend(root.rglob("*.sqlite3"))
        except Exception:
            continue
    dbs.sort(key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)
    return dbs[:8]


def fetch_messages(*, session_id: str, limit: int = 200) -> Dict[str, Any]:
    sid = str(session_id or "").strip()
    json_result = _from_json_storage(session_id=sid, limit=limit)
    if json_result.get("messages"):
        return json_result

    msgs: List[Dict[str, Any]] = []
    used_db = ""
    for db in _db_candidates():
        try:
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            con.row_factory = sqlite3.Row
            cur = con.cursor()
            tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            for tname in ("message", "messages", "part", "parts"):
                if tname not in tables:
                    continue
                cols = [r[1] for r in cur.execute(f"PRAGMA table_info({tname})")]
                query = f"SELECT * FROM {tname}"
                params: List[Any] = []
                if sid and any(c.lower() in {"sessionid", "session_id", "session"} for c in cols):
                    col = next(c for c in cols if c.lower() in {"sessionid", "session_id", "session"})
                    query += f" WHERE {col}=?"
                    params.append(sid)
                query += " ORDER BY rowid DESC LIMIT ?"
                params.append(limit * 3)
                try:
                    rows = list(cur.execute(query, params))
                except Exception:
                    continue
                for row in reversed(rows):
                    msg = _row_to_msg(dict(row), session_id=sid)
                    if msg:
                        msgs.append(msg)
                if msgs:
                    used_db = str(db)
                    break
            con.close()
        except Exception:
            continue
        if msgs:
            break
    if not msgs:
        return {
            "ok": True,
            "messages": [],
            "note": "未找到 OpenCode 历史（~/.local/share/opencode）",
            "roots": [str(p) for p in opencode_session_roots()],
        }
    return {
        "ok": True,
        "messages": msgs[-limit:],
        "path": used_db,
        "note": f"opencode · {Path(used_db).name} · {min(len(msgs), limit)} msgs",
        "roots": [str(p) for p in opencode_session_roots()],
    }


def _from_json_storage(*, session_id: str, limit: int) -> Dict[str, Any]:
    msgs: List[Dict[str, Any]] = []
    files: List[Path] = []
    for root in opencode_session_roots():
        try:
            files.extend(root.rglob("*.jsonl"))
            files.extend(root.rglob("message*.json"))
        except Exception:
            continue
    files.sort(key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)
    used = ""
    for path in files[:24]:
        if session_id and not session_id_matches_path(session_id, path) and session_id not in str(path):
            continue
        try:
            if path.suffix.lower() == ".jsonl":
                for obj in read_jsonl(path):
                    msg = _row_to_msg(obj, session_id=session_id or path.stem)
                    if msg:
                        msgs.append(msg)
            else:
                data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
                rows = data if isinstance(data, list) else data.get("messages") if isinstance(data, dict) else []
                for obj in rows or []:
                    if isinstance(obj, dict):
                        msg = _row_to_msg(obj, session_id=session_id or path.stem)
                        if msg:
                            msgs.append(msg)
        except Exception:
            continue
        if msgs:
            used = str(path)
            break
    if not msgs:
        return {"ok": True, "messages": []}
    return {
        "ok": True,
        "messages": msgs[-limit:],
        "path": used,
        "note": f"opencode-json · {Path(used).name} · {min(len(msgs), limit)} msgs",
        "roots": [str(p) for p in opencode_session_roots()],
    }


def _row_to_msg(data: Dict[str, Any], *, session_id: str) -> Dict[str, Any] | None:
    role = data.get("role") or data.get("type") or data.get("kind")
    if str(role).lower() in {"tool", "tool_result", "step_start", "step_finish"}:
        return None
    content = extract_text(data.get("content") or data.get("text") or data.get("message") or data.get("data"))
    ts = data.get("time") or data.get("ts") or data.get("created_at") or data.get("timestamp")
    if isinstance(ts, dict):
        ts = ts.get("created") or ts.get("updated")
    return history_message(
        role=str(role or "assistant"),
        content=content,
        ts=normalize_timestamp(ts),
        source="opencode",
        session_id=session_id,
        external_id=str(data.get("id") or data.get("messageID") or data.get("message_id") or ""),
        raw_type=str(data.get("type") or ""),
    )
