from __future__ import annotations

import hashlib
import os
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional


def _env_flag(name: str, default: bool) -> bool:
    raw = str(os.getenv(name, "")).strip().lower()
    if not raw:
        return default
    return raw not in {"0", "false", "no", "off"}


FILE_STATE_MAX_ITEMS = max(
    4, int(os.getenv("AGENT_TOOLKIT_FILE_STATE_MAX_ITEMS", "24") or 24)
)
FILE_STATE_MAX_CHARS = max(
    2000, int(os.getenv("AGENT_TOOLKIT_FILE_STATE_MAX_CHARS", "20000") or 20000)
)
REQUIRE_READ_BEFORE_EDIT = _env_flag(
    "AGENT_TOOLKIT_FILE_REQUIRE_READ_BEFORE_EDIT", True
)
REQUIRE_READ_BEFORE_OVERWRITE = _env_flag(
    "AGENT_TOOLKIT_FILE_REQUIRE_READ_BEFORE_OVERWRITE", True
)
REQUIRE_READ_BEFORE_APPEND_EXISTING = _env_flag(
    "AGENT_TOOLKIT_FILE_REQUIRE_READ_BEFORE_APPEND_EXISTING", True
)
REJECT_PARTIAL_VIEW_WRITE = _env_flag(
    "AGENT_TOOLKIT_FILE_REJECT_PARTIAL_VIEW_WRITE", True
)
READ_DEDUP_ENABLED = _env_flag(
    "AGENT_TOOLKIT_FILE_READ_DEDUP_ENABLED", True
)
STALE_CHECK_MODE = str(
    os.getenv("AGENT_TOOLKIT_FILE_STALE_CHECK_MODE", "mtime_or_content") or "mtime_or_content"
).strip().lower()


def _truncate_text(text: Any, limit: int = FILE_STATE_MAX_CHARS) -> str:
    value = str(text or "")
    if len(value) <= limit:
        return value
    return value[:limit]


def _safe_mtime_ms(path: Path) -> int:
    try:
        stat = path.stat()
    except Exception:
        return 0
    mtime_ns = getattr(stat, "st_mtime_ns", None)
    if isinstance(mtime_ns, int) and mtime_ns > 0:
        return max(0, mtime_ns // 1_000_000)
    return max(0, int(float(getattr(stat, "st_mtime", 0.0) or 0.0) * 1000))


@dataclass
class TaskFileStateEntry:
    canonical_path: str
    visible_path: str
    content: str
    timestamp_ms: int
    offset: Optional[int] = None
    limit: Optional[int] = None
    is_partial_view: bool = False
    source: str = "read"
    sha1: str = ""
    last_round: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "canonical_path": self.canonical_path,
            "visible_path": self.visible_path,
            "content": self.content,
            "timestamp_ms": int(self.timestamp_ms or 0),
            "offset": self.offset,
            "limit": self.limit,
            "is_partial_view": bool(self.is_partial_view),
            "source": self.source,
            "sha1": self.sha1,
            "last_round": int(self.last_round or 0),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TaskFileStateEntry":
        return cls(
            canonical_path=str(data.get("canonical_path") or "").strip(),
            visible_path=str(data.get("visible_path") or "").strip(),
            content=str(data.get("content") or ""),
            timestamp_ms=int(data.get("timestamp_ms", 0) or 0),
            offset=(
                int(data.get("offset"))
                if data.get("offset") is not None
                else None
            ),
            limit=(
                int(data.get("limit"))
                if data.get("limit") is not None
                else None
            ),
            is_partial_view=bool(data.get("is_partial_view", False)),
            source=str(data.get("source") or "read").strip() or "read",
            sha1=str(data.get("sha1") or "").strip(),
            last_round=int(data.get("last_round", 0) or 0),
        )


class TaskFileStateStore:
    def __init__(
        self,
        *,
        work_dir: Optional[str] = None,
        max_items: int = FILE_STATE_MAX_ITEMS,
    ) -> None:
        self.work_dir = str(work_dir or "").strip()
        self.max_items = max(4, int(max_items or FILE_STATE_MAX_ITEMS))
        self._entries: "OrderedDict[str, TaskFileStateEntry]" = OrderedDict()

    def _canonical_path(self, value: Any) -> str:
        text = str(value or "").strip()
        if not text:
            return ""
        raw_path = Path(text)
        if not raw_path.is_absolute() and self.work_dir:
            raw_path = Path(self.work_dir) / raw_path
        try:
            return str(raw_path.resolve())
        except Exception:
            return str(raw_path.absolute())

    def _visible_path(self, value: Any) -> str:
        text = str(value or "").strip().replace("\\", "/")
        if not text:
            return text
        if self.work_dir:
            try:
                raw_path = Path(text)
                if not raw_path.is_absolute():
                    raw_path = Path(self.work_dir) / raw_path
                rel = raw_path.resolve().relative_to(Path(self.work_dir).resolve())
                return str(rel).replace("\\", "/")
            except Exception:
                pass
        return text

    def get(self, value: Any) -> Optional[TaskFileStateEntry]:
        canonical = self._canonical_path(value)
        if not canonical:
            return None
        entry = self._entries.get(canonical)
        if entry is None:
            return None
        self._entries.move_to_end(canonical)
        return entry

    def remove(self, value: Any) -> None:
        canonical = self._canonical_path(value)
        if canonical:
            self._entries.pop(canonical, None)

    def upsert(
        self,
        *,
        path: Any,
        content: Any,
        timestamp_ms: int,
        offset: Optional[int] = None,
        limit: Optional[int] = None,
        is_partial_view: bool = False,
        source: str = "read",
        last_round: int = 0,
    ) -> Optional[TaskFileStateEntry]:
        canonical = self._canonical_path(path)
        if not canonical:
            return None
        text = str(content or "")
        entry = TaskFileStateEntry(
            canonical_path=canonical,
            visible_path=self._visible_path(path) or canonical.replace("\\", "/"),
            content=_truncate_text(text),
            timestamp_ms=max(0, int(timestamp_ms or 0)),
            offset=offset,
            limit=limit,
            is_partial_view=bool(is_partial_view),
            source=str(source or "read").strip() or "read",
            sha1=hashlib.sha1(text.encode("utf-8", errors="ignore")).hexdigest(),
            last_round=max(0, int(last_round or 0)),
        )
        self._entries.pop(canonical, None)
        self._entries[canonical] = entry
        while len(self._entries) > self.max_items:
            self._entries.popitem(last=False)
        return entry

    def record_read(
        self,
        *,
        path: Any,
        content: Any,
        timestamp_ms: int,
        offset: Optional[int] = None,
        limit: Optional[int] = None,
        is_partial_view: bool = False,
        source: str = "read",
        last_round: int = 0,
    ) -> Optional[TaskFileStateEntry]:
        return self.upsert(
            path=path,
            content=content,
            timestamp_ms=timestamp_ms,
            offset=offset,
            limit=limit,
            is_partial_view=is_partial_view,
            source=source,
            last_round=last_round,
        )

    def record_write(
        self,
        *,
        path: Any,
        content: Any,
        timestamp_ms: int,
        source: str = "write",
        last_round: int = 0,
    ) -> Optional[TaskFileStateEntry]:
        return self.upsert(
            path=path,
            content=content,
            timestamp_ms=timestamp_ms,
            offset=None,
            limit=None,
            is_partial_view=False,
            source=source,
            last_round=last_round,
        )

    def should_dedup_read(
        self,
        *,
        path: Any,
        timestamp_ms: int,
        offset: Optional[int],
        limit: Optional[int],
    ) -> bool:
        if not READ_DEDUP_ENABLED:
            return False
        entry = self.get(path)
        if entry is None:
            return False
        if entry.source != "read" or entry.is_partial_view:
            return False
        if int(entry.timestamp_ms or 0) != int(timestamp_ms or 0):
            return False
        return entry.offset == offset and entry.limit == limit

    def to_state(self) -> Dict[str, Any]:
        return {
            "version": 1,
            "entries": [item.to_dict() for item in self._entries.values()],
        }

    def load_state(self, payload: Any) -> None:
        self._entries = OrderedDict()
        if not isinstance(payload, dict):
            return
        entries = payload.get("entries")
        if not isinstance(entries, list):
            return
        for item in entries:
            if not isinstance(item, dict):
                continue
            entry = TaskFileStateEntry.from_dict(item)
            if not entry.canonical_path:
                continue
            self._entries[entry.canonical_path] = entry
        while len(self._entries) > self.max_items:
            self._entries.popitem(last=False)


class FileHintBuilder:
    @staticmethod
    def continue_same_path(path: str = "") -> str:
        if path:
            return f"继续读 `{path}`"
        return "继续读同一路径"

    @staticmethod
    def read_before_edit(path: str = "") -> str:
        if path:
            return f"先读 `{path}` 再改"
        return "先读再改"

    @staticmethod
    def read_before_overwrite(path: str = "") -> str:
        if path:
            return f"先读 `{path}` 再覆盖"
        return "先读再覆盖"

    @staticmethod
    def read_before_append(path: str = "") -> str:
        if path:
            return f"先读 `{path}` 再追加"
        return "先读再追加"

    @staticmethod
    def reread_stale(path: str = "") -> str:
        if path:
            return f"`{path}` 已变，先重读"
        return "文件已变，先重读"

    @staticmethod
    def fix_path() -> str:
        return "先找准路径"

    @staticmethod
    def narrow_search() -> str:
        return "缩小关键词继续搜"


class FileGuardEngine:
    def __init__(self, state_store: TaskFileStateStore) -> None:
        self.state_store = state_store

    def check_before_write(self, *, path: Path, operation: str) -> Optional[str]:
        file_exists = path.exists() and path.is_file()
        entry = self.state_store.get(str(path))
        display_path = path.name or path.as_posix()

        if operation == "edit":
            if REQUIRE_READ_BEFORE_EDIT and entry is None:
                return FileHintBuilder.read_before_edit(display_path)
        elif operation == "write":
            if file_exists and REQUIRE_READ_BEFORE_OVERWRITE and entry is None:
                return FileHintBuilder.read_before_overwrite(display_path)
        elif operation == "append":
            if file_exists and REQUIRE_READ_BEFORE_APPEND_EXISTING and entry is None:
                return FileHintBuilder.read_before_append(display_path)

        if entry is None:
            return None
        if REJECT_PARTIAL_VIEW_WRITE and entry.is_partial_view:
            return FileHintBuilder.continue_same_path(display_path)
        if file_exists and self._is_stale(path=path, entry=entry):
            return FileHintBuilder.reread_stale(display_path)
        return None

    def _is_stale(self, *, path: Path, entry: TaskFileStateEntry) -> bool:
        current_mtime_ms = _safe_mtime_ms(path)
        if current_mtime_ms <= int(entry.timestamp_ms or 0):
            return False
        if STALE_CHECK_MODE != "mtime_or_content":
            return True
        if entry.offset is not None or entry.limit is not None:
            return True
        try:
            current_content = path.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            return True
        return current_content != entry.content


class FileToolRuntime:
    def __init__(self, *, work_dir: Optional[str] = None) -> None:
        self.state = TaskFileStateStore(work_dir=work_dir)
        self.guard = FileGuardEngine(self.state)
        self.hints = FileHintBuilder()

    def dump_state(self) -> Dict[str, Any]:
        return self.state.to_state()

    def load_state(self, payload: Any) -> None:
        self.state.load_state(payload)

