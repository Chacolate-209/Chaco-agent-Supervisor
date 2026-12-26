"""Internal record of wake pushes, kept apart from model-maintained notes.

Wake pushes used to be appended to the home conversation's note file, which
mixed system records with content the model writes and can overwrite.  They
now live in a small internal JSON state file under the home conversation's
directory and are injected as a separate, clearly labelled system section.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

from server.app.core_tool.core.global_params import DATA_PATH
from server.app.core_tool.core.main_manager.memory_identity import (
    normalize_conversation_id,
)

logger = logging.getLogger(__name__)

MAX_ENTRIES = 20
MAX_TEXT_CHARS = 180
_LOCK = threading.RLock()


def _safe_id(value: Any) -> str:
    text = re.sub(r"[^\w.\-]+", "_", str(value or "").strip())[:120]
    if not text or text in {".", ".."}:
        return "unknown"
    return text


class WakePushLog:
    def __init__(self, root: Path | None = None) -> None:
        self.root = (root or Path(DATA_PATH).resolve() / "conversations").resolve()

    def _path(self, conversation_id: Any) -> Path:
        normalized = normalize_conversation_id(conversation_id)
        return self.root / _safe_id(normalized) / "wake_pushes.json"

    def _read(self, conversation_id: Any) -> List[Dict[str, str]]:
        path = self._path(conversation_id)
        if not path.exists():
            return []
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return []
        raw = payload.get("pushes") if isinstance(payload, dict) else None
        if not isinstance(raw, list):
            return []
        entries: List[Dict[str, str]] = []
        for item in raw[-MAX_ENTRIES:]:
            if not isinstance(item, dict):
                continue
            text = str(item.get("text") or "").strip()
            if text:
                entries.append({
                    "timestamp": str(item.get("timestamp") or ""),
                    "text": text[:MAX_TEXT_CHARS],
                })
        return entries

    def _write(self, conversation_id: Any, entries: List[Dict[str, str]]) -> None:
        path = self._path(conversation_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(path.name + ".tmp")
        with temp.open("w", encoding="utf-8", newline="\n") as handle:
            json.dump({"pushes": entries[-MAX_ENTRIES:]}, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)

    def append(self, conversation_id: Any, text: Any) -> None:
        content = str(text or "").strip()[:MAX_TEXT_CHARS]
        if not content:
            return
        entry = {
            "timestamp": datetime.now().astimezone().isoformat(timespec="seconds"),
            "text": content,
        }
        try:
            with _LOCK:
                entries = self._read(conversation_id)
                entries.append(entry)
                self._write(conversation_id, entries)
        except Exception:
            logger.warning("wake push log write failed", exc_info=True)

    def render_context(self, conversation_id: Any, *, limit: int = MAX_ENTRIES) -> str:
        entries = self._read(conversation_id)
        if not entries:
            return ""
        count = max(1, min(int(limit or MAX_ENTRIES), MAX_ENTRIES))
        lines = [
            "【最近推送记录（系统记录，供后续唤醒回忆，不代表用户确认）】",
        ]
        for item in entries[-count:]:
            timestamp = item.get("timestamp") or ""
            text = item.get("text") or ""
            lines.append(f"- {timestamp}：{text}")
        return "\n".join(lines)


wake_push_log = WakePushLog()

__all__ = ["WakePushLog", "wake_push_log"]
