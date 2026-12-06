"""DeepSeek Harness history — ``$DSH_HOME/sessions/**/session[.vN].jsonl*``.

DSH normally compresses durable sessions with zstd.  The adapter treats the
native store as read-only and gracefully falls back to Chaco's run transcript
when the optional ``zstandard`` package is unavailable.
"""

from __future__ import annotations

import io
import json
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List

from server.app.core_tool.delegate_agent.adapters.session_probe import deepseek_harness_session_roots

from .base import extract_text, history_message, normalize_timestamp


def _roots(home_dir: str = "") -> List[Path]:
    explicit = str(home_dir or "").strip()
    if explicit:
        root = Path(explicit).expanduser()
        return [root / "sessions" if root.name.lower() != "sessions" else root]
    return deepseek_harness_session_roots()


def _session_files(*, home_dir: str = "") -> List[Path]:
    selected: Dict[str, tuple[int, Path]] = {}
    for root in _roots(home_dir):
        if not root.is_dir():
            continue
        try:
            for path in root.rglob("session*.jsonl*"):
                match = re.fullmatch(r"session(?:\.v([0-9]+))?\.jsonl(?:\.zstd)?", path.name)
                if not path.is_file() or match is None:
                    continue
                generation = int(match.group(1) or 0)
                key = str(path.parent.resolve())
                current = selected.get(key)
                if current is None or generation > current[0]:
                    selected[key] = (generation, path)
        except Exception:
            continue
    files = [item[1] for item in selected.values()]
    try:
        files.sort(key=lambda item: item.stat().st_mtime, reverse=True)
    except Exception:
        pass
    return files


def _read_events(path: Path, *, max_lines: int = 50_000) -> Iterable[Dict[str, Any]]:
    handle: Any = None
    raw: Any = None
    try:
        if path.name.endswith(".zstd"):
            try:
                import zstandard as zstd  # type: ignore
            except Exception:
                return
            raw = path.open("rb")
            reader = zstd.ZstdDecompressor().stream_reader(raw, read_across_frames=True)
            handle = io.TextIOWrapper(reader, encoding="utf-8", errors="replace")
        else:
            handle = path.open("r", encoding="utf-8", errors="replace")
        for index, line in enumerate(handle):
            if index >= max_lines:
                break
            try:
                event = json.loads(str(line).strip())
            except Exception:
                continue
            if isinstance(event, dict):
                yield event
    except Exception:
        return
    finally:
        try:
            if handle is not None:
                handle.close()
        except Exception:
            pass
        try:
            if raw is not None:
                raw.close()
        except Exception:
            pass


def _metadata(path: Path) -> Dict[str, Any]:
    sid = ""
    title = ""
    cwd = ""
    created_at = ""
    updated_at = ""
    for event in _read_events(path, max_lines=2000):
        event_type = str(event.get("type") or "").strip().lower()
        raw_data = event.get("data")
        data = raw_data if isinstance(raw_data, dict) else {}
        if event_type == "session":
            sid = str(event.get("id") or event.get("sessionId") or data.get("id") or "").strip() or sid
            cwd = str(event.get("cwd") or data.get("cwd") or "").strip() or cwd
            created_at = normalize_timestamp(event.get("createdAt") or event.get("created_at") or data.get("createdAt")) or created_at
        elif event_type == "session/title":
            title = str(data.get("title") or event.get("title") or (raw_data if isinstance(raw_data, str) else "")).strip() or title
        updated_at = normalize_timestamp(event.get("time") or event.get("timestamp") or data.get("time")) or updated_at
    try:
        mtime = path.stat().st_mtime
    except Exception:
        mtime = 0.0
    if not sid:
        # The encoded session directory is still useful in the picker even if
        # a compressed file cannot be decoded on this installation.
        sid = path.parent.name
    return {
        "session_id": sid,
        "path": str(path),
        "title": title or sid[:16],
        "workspace": cwd,
        "created_at": created_at,
        "updated_at": updated_at or normalize_timestamp(mtime),
        "mtime": mtime,
        "compressed": path.name.endswith(".zstd"),
    }


def list_session_files(*, session_id: str = "", limit: int = 20, home_dir: str = "") -> List[Dict[str, Any]]:
    sid = str(session_id or "").strip()
    rows: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for path in _session_files(home_dir=home_dir):
        row = _metadata(path)
        row_id = str(row.get("session_id") or "").strip()
        if not row_id or (sid and row_id != sid) or row_id in seen:
            continue
        seen.add(row_id)
        rows.append(row)
        if len(rows) >= max(1, int(limit or 20)):
            break
    return rows


def _message_from_event(event: Dict[str, Any], session_id: str) -> Dict[str, Any] | None:
    event_type = str(event.get("type") or "").strip().lower()
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    payload: Dict[str, Any] = {}
    if event_type in {"user", "user/message"}:
        payload = data
        role = "user"
    elif event_type in {"assistant", "assistant/message"}:
        payload = data.get("message") if isinstance(data.get("message"), dict) else data
        role = "assistant"
    elif event_type == "message":
        payload = data.get("message") if isinstance(data.get("message"), dict) else data
        role = str(payload.get("role") or data.get("role") or "assistant")
    else:
        return None
    content = extract_text(payload.get("content") or payload.get("text") or payload.get("message"))
    return history_message(
        role=role,
        content=content,
        ts=normalize_timestamp(event.get("time") or event.get("timestamp") or data.get("time")),
        source="deepseek_harness",
        session_id=session_id,
        external_id=str(event.get("id") or data.get("id") or ""),
        raw_type=event_type,
    )


def fetch_messages(*, session_id: str, limit: int = 200, home_dir: str = "") -> Dict[str, Any]:
    sid = str(session_id or "").strip()
    roots = _roots(home_dir)
    sessions = list_session_files(session_id=sid, limit=4, home_dir=home_dir) if sid else []
    if not sid:
        return {
            "ok": True,
            "messages": [],
            "sessions": [],
            "note": "尚未绑定 DeepSeek Harness session_id",
            "roots": [str(path) for path in roots],
        }
    messages: List[Dict[str, Any]] = []
    chosen = sessions[0] if sessions else {}
    path_text = str(chosen.get("path") or "")
    if path_text:
        for event in _read_events(Path(path_text)):
            message = _message_from_event(event, sid)
            if message:
                messages.append(message)
    note = f"deepseek-harness · {sid[:12]} · {min(len(messages), limit)} msgs"
    if not sessions:
        note = "未找到 DeepSeek Harness 历史（$DSH_HOME/sessions）"
    elif chosen.get("compressed") and not messages:
        note += " · 压缩历史当前不可读，仍可查看 Chaco 运行记录"
    return {
        "ok": True,
        "messages": messages[-max(1, int(limit or 200)):],
        "sessions": sessions,
        "path": path_text,
        "mtime": chosen.get("mtime"),
        "note": note,
        "roots": [str(path) for path in roots],
    }
