"""Conversation-scoped short-term memory maintained by the supervisor."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from server.app.core_tool.core.global_params import DATA_PATH
from server.app.core_tool.core.main_manager.memory_identity import (
    SHARED_CONVERSATION_ID,
)

logger = logging.getLogger(__name__)

MAX_ENTRIES = 20
MAX_ENTRY_CHARS = 180
MAX_CONTENT_CHARS = 3600
MAX_FILE_CHARS = 6000

#: The prompt shows up to ``COMPRESS_TRIGGER_TURNS`` turns; once that many
#: turns have accumulated beyond the last compression, everything older than
#: the newest ``COMPRESS_KEEP_TURNS`` is folded into memory.md.  This mirrors
#: the block collapse mechanism: recent turns verbatim, older ones summarized.
COMPRESS_TRIGGER_TURNS = max(
    6,
    min(30, int(os.getenv("CHACO_MEMORY_TRIGGER_TURNS", "12"))),
)
COMPRESS_KEEP_TURNS = max(
    2,
    min(10, int(os.getenv("CHACO_MEMORY_KEEP_TURNS", "6"))),
)
COMPRESS_MAX_OPS = 8

_COMPRESS_PROMPT = """你是会话记忆整理器。把「较早的对话」合并进「当前会话记忆」，供之后的判断使用。
只输出 JSON 对象：
{"ops":[{"op":"add","text":"新增内容"},{"op":"revise","id":"M-0003","text":"改写后的内容"}]}

规则：
1. 只保留会影响后续判断的内容：用户的目标或在等什么、已确认的结论、约束与偏好、未闭环事项。
2. 单条不超过 160 字；最多 8 条 op；合并重复，不要逐句转写。
3. revise 只能改写「当前会话记忆」里已有的条目，id 必须照抄。
4. 不写寒暄、过程、失败重试的细节；不编造对话里没有的信息。
"""

_COMPRESS_RUNNING: set[str] = set()
_COMPRESS_LOCK = threading.Lock()

HEADER = """# 会话短期记忆

> 本文件由主管 AI 为当前会话主动维护，用于暂存预计会影响后续判断的事实、约束、状态和资源线索。内容表示 AI 认为值得暂存的信息，不等于用户确认，也不直接代表长期事实；系统会在后续事实抽取中保留其来源和证据等级。
"""

_ENTRY_RE = re.compile(r"^\s*-\s*\[(M-\d{4,})\]\s+(.+?)\s*$")
_ID_RE = re.compile(r"^M-\d{4,}$")
_SPACE_RE = re.compile(r"\s+")


def _safe_id(value: Any) -> str:
    text = str(value or "").strip()
    text = re.sub(r"[^\w.\-]+", "_", text)
    return text[:120] or "unknown"


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _clean_text(value: Any) -> str:
    return _SPACE_RE.sub(" ", str(value or "")).strip()


def _hash_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class ConversationMemoryStore:
    def __init__(self, root: Path | None = None) -> None:
        self.root = (root or (Path(DATA_PATH).resolve() / "conversations")).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    def _conversation_dir(self, conversation_id: Any) -> Path:
        path = (self.root / _safe_id(conversation_id)).resolve()
        path.relative_to(self.root)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def memory_path(self, conversation_id: Any) -> Path:
        return self._conversation_dir(conversation_id) / "memory.md"

    def _state_path(self, conversation_id: Any) -> Path:
        return self._conversation_dir(conversation_id) / ".memory_state.json"

    @staticmethod
    def _atomic_write(path: Path, text: str) -> None:
        temp = path.with_name(path.name + ".tmp")
        with temp.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)

    def _read_entries(self, conversation_id: Any) -> List[Dict[str, str]]:
        path = self.memory_path(conversation_id)
        if not path.exists():
            try:
                self._atomic_write(path, HEADER.rstrip() + "\n")
            except OSError:
                return []
        try:
            raw = path.read_text(encoding="utf-8")
        except OSError:
            return []
        entries: List[Dict[str, str]] = []
        seen = set()
        for line in raw.splitlines():
            match = _ENTRY_RE.match(line)
            if not match:
                continue
            memory_id, text = match.groups()
            text = _clean_text(text)[:MAX_ENTRY_CHARS]
            if not text or memory_id in seen:
                continue
            seen.add(memory_id)
            entries.append({"memory_id": memory_id, "text": text})
        return entries[:MAX_ENTRIES]

    def _load_state(self, conversation_id: Any) -> Dict[str, Any]:
        try:
            payload = json.loads(self._state_path(conversation_id).read_text(encoding="utf-8"))
        except Exception:
            payload = {}
        return payload if isinstance(payload, dict) else {}

    def _save_state(self, conversation_id: Any, state: Dict[str, Any]) -> None:
        self._atomic_write(
            self._state_path(conversation_id),
            json.dumps(state, ensure_ascii=False, indent=2) + "\n",
        )

    def _write_entries(self, conversation_id: Any, entries: List[Dict[str, str]]) -> None:
        body = "\n".join(f"- [{item['memory_id']}] {item['text']}" for item in entries)
        rendered = HEADER.rstrip() + ("\n\n" + body if body else "") + "\n"
        if len(rendered) > MAX_FILE_CHARS:
            raise ValueError("会话短期记忆已达到大小上限，请先修改或移除旧记录")
        self._atomic_write(self.memory_path(conversation_id), rendered)

    @staticmethod
    def _validate_capacity(entries: List[Dict[str, str]]) -> None:
        if len(entries) > MAX_ENTRIES:
            raise ValueError(f"会话短期记忆最多保留 {MAX_ENTRIES} 条")
        if sum(len(item.get("text") or "") for item in entries) > MAX_CONTENT_CHARS:
            raise ValueError("会话短期记忆正文已达到大小上限，请先修改或移除旧记录")

    def list_entries(self, conversation_id: Any) -> List[Dict[str, str]]:
        with self._lock:
            return [dict(item) for item in self._read_entries(conversation_id)]

    def remember(self, conversation_id: Any, text: Any) -> Dict[str, Any]:
        content = _clean_text(text)
        if not content:
            raise ValueError("text is required")
        if len(content) > MAX_ENTRY_CHARS:
            raise ValueError(f"单条会话短期记忆不能超过 {MAX_ENTRY_CHARS} 个字符")
        with self._lock:
            entries = self._read_entries(conversation_id)
            for item in entries:
                if item["text"] == content:
                    return {"changed": False, "entry": dict(item), "reason": "duplicate"}
            state = self._load_state(conversation_id)
            next_id = max(1, int(state.get("next_id") or 1))
            used = {item["memory_id"] for item in entries}
            while f"M-{next_id:04d}" in used:
                next_id += 1
            entry = {"memory_id": f"M-{next_id:04d}", "text": content}
            entries.append(entry)
            self._validate_capacity(entries)
            self._write_entries(conversation_id, entries)
            state["next_id"] = next_id + 1
            state["updated_at"] = _now()
            self._save_state(conversation_id, state)
            return {"changed": True, "entry": dict(entry)}

    def revise(self, conversation_id: Any, memory_id: Any, text: Any) -> Dict[str, Any]:
        wanted = str(memory_id or "").strip()
        content = _clean_text(text)
        if not _ID_RE.match(wanted):
            raise ValueError("有效的 memory_id 是必需的")
        if not content:
            raise ValueError("text is required")
        if len(content) > MAX_ENTRY_CHARS:
            raise ValueError(f"单条会话短期记忆不能超过 {MAX_ENTRY_CHARS} 个字符")
        with self._lock:
            entries = self._read_entries(conversation_id)
            target = next((item for item in entries if item["memory_id"] == wanted), None)
            if target is None:
                raise KeyError(f"未找到会话短期记忆 {wanted}")
            if any(item["text"] == content and item["memory_id"] != wanted for item in entries):
                raise ValueError("已有相同内容的会话短期记忆")
            changed = target["text"] != content
            target["text"] = content
            self._validate_capacity(entries)
            self._write_entries(conversation_id, entries)
            state = self._load_state(conversation_id)
            state["updated_at"] = _now()
            self._save_state(conversation_id, state)
            return {"changed": changed, "entry": dict(target)}

    def forget(self, conversation_id: Any, memory_id: Any) -> Dict[str, Any]:
        wanted = str(memory_id or "").strip()
        if not _ID_RE.match(wanted):
            raise ValueError("有效的 memory_id 是必需的")
        with self._lock:
            entries = self._read_entries(conversation_id)
            kept = [item for item in entries if item["memory_id"] != wanted]
            if len(kept) == len(entries):
                raise KeyError(f"未找到会话短期记忆 {wanted}")
            self._write_entries(conversation_id, kept)
            state = self._load_state(conversation_id)
            extracted = state.get("extracted_hashes") if isinstance(state.get("extracted_hashes"), dict) else {}
            extracted.pop(wanted, None)
            state["extracted_hashes"] = extracted
            state["updated_at"] = _now()
            self._save_state(conversation_id, state)
            return {"changed": True, "memory_id": wanted}

    def render_context(self, conversation_id: Any) -> str:
        entries = self.list_entries(conversation_id)
        if not entries:
            return ""
        lines = [
            "【会话短期记忆：由主管 AI 筛选维护，属于候选判断，不代表用户确认】",
            *(f"- [{item['memory_id']}] {item['text']}" for item in entries),
        ]
        return "\n".join(lines)

    def pending_for_extraction(self, conversation_id: Any) -> List[Dict[str, str]]:
        with self._lock:
            entries = self._read_entries(conversation_id)
            state = self._load_state(conversation_id)
            extracted = state.get("extracted_hashes") if isinstance(state.get("extracted_hashes"), dict) else {}
            result = []
            for item in entries:
                text_hash = _hash_text(item["text"])
                if extracted.get(item["memory_id"]) != text_hash:
                    result.append({**item, "content_hash": text_hash})
            return result

    def mark_extracted(self, conversation_id: Any, entries: List[Dict[str, str]]) -> None:
        with self._lock:
            current = {item["memory_id"]: item for item in self._read_entries(conversation_id)}
            state = self._load_state(conversation_id)
            extracted = state.get("extracted_hashes") if isinstance(state.get("extracted_hashes"), dict) else {}
            for item in entries or []:
                memory_id = str(item.get("memory_id") or "")
                content_hash = str(item.get("content_hash") or "")
                current_item = current.get(memory_id)
                if current_item and content_hash == _hash_text(current_item["text"]):
                    extracted[memory_id] = content_hash
            state["extracted_hashes"] = extracted
            state["last_extracted_at"] = _now()
            self._save_state(conversation_id, state)

    def folded_upto_id(self, conversation_id: Any) -> int:
        return int(self._load_state(conversation_id).get("folded_upto_id") or 0)

    def reset_fold_cursor(self, conversation_id: Any) -> None:
        """Forget which records were folded; the memory entries stay."""
        with self._lock:
            state = self._load_state(conversation_id)
            state["folded_upto_id"] = 0
            state["updated_at"] = _now()
            self._save_state(conversation_id, state)

    def pending_turn_count(self, conversation_id: Any) -> int:
        """Turns recorded since the last compression (count query, no rows)."""
        try:
            from server.app.core_tool.core.main_manager.history_manager import (
                history_manager,
            )

            return history_manager.count_conversation_records(
                str(conversation_id or ""),
                after_id=self.folded_upto_id(conversation_id),
            )
        except Exception:
            return 0

    @staticmethod
    def _trim_entries(entries: List[Dict[str, str]]) -> List[Dict[str, str]]:
        cleaned = [item for item in entries if str(item.get("text") or "").strip()]
        while len(cleaned) > MAX_ENTRIES:
            cleaned.pop(0)
        while (
            len(cleaned) > 1
            and sum(len(item["text"]) for item in cleaned) > MAX_CONTENT_CHARS
        ):
            cleaned.pop(0)
        if cleaned and sum(len(item["text"]) for item in cleaned) > MAX_CONTENT_CHARS:
            cleaned[0]["text"] = cleaned[0]["text"][:MAX_ENTRY_CHARS]
        return cleaned

    @classmethod
    def _apply_ops(
        cls, entries: List[Dict[str, str]], ops: List[Any]
    ) -> tuple[List[Dict[str, str]], List[Dict[str, Any]]]:
        """Apply add/revise ops without ever raising on a bad op."""
        merged = [dict(item) for item in entries]
        by_id = {item["memory_id"]: item for item in merged}
        next_id = 1
        for item in merged:
            try:
                next_id = max(next_id, int(item["memory_id"].split("-")[1]) + 1)
            except (IndexError, ValueError):
                continue
        applied: List[Dict[str, Any]] = []
        for op in list(ops or [])[:COMPRESS_MAX_OPS]:
            if not isinstance(op, dict):
                continue
            kind = str(op.get("op") or "").strip().lower()
            text = _clean_text(op.get("text"))[:MAX_ENTRY_CHARS]
            if not text:
                continue
            if kind == "revise":
                target = by_id.get(str(op.get("id") or "").strip())
                if target is None:
                    continue
                if target["text"] != text:
                    target["text"] = text
                    applied.append({"op": "revise", "id": target["memory_id"]})
                continue
            if kind == "add":
                if any(item["text"] == text for item in merged):
                    continue
                entry = {"memory_id": f"M-{next_id:04d}", "text": text}
                next_id += 1
                merged.append(entry)
                by_id[entry["memory_id"]] = entry
                applied.append({"op": "add", "id": entry["memory_id"]})
        return cls._trim_entries(merged), applied

    def compress(self, conversation_id: Any, *, trigger_turns: int = 0) -> Dict[str, Any]:
        """Fold turns older than the keep window into the memory file.

        Mirrors the block collapse: recent turns stay verbatim in the prompt,
        everything older becomes a few durable memory lines.  The cursor only
        advances when the memory write succeeded, so a failed call is retried
        on a later turn instead of losing the dialogue.
        """
        trigger = max(4, int(trigger_turns or COMPRESS_TRIGGER_TURNS))
        keep = max(1, min(COMPRESS_KEEP_TURNS, trigger - 1))
        try:
            from server.app.core_tool.core.main_manager.history_manager import (
                history_manager,
            )
            from server.app.core_tool.core.main_manager.memory_identity import (
                get_memory_owner_session_id,
            )

            records = history_manager.get_conversation_records(
                str(conversation_id or ""),
                session_id=get_memory_owner_session_id(),
            )
        except Exception as exc:
            return {"compressed": False, "reason": f"history_unavailable: {exc}"}

        upto = self.folded_upto_id(conversation_id)
        unfolded = [row for row in records if int(row.get("id") or 0) > upto]
        if len(unfolded) <= trigger:
            return {"compressed": False, "reason": "below_trigger"}

        fold = unfolded[:-keep]
        if not fold:
            return {"compressed": False, "reason": "nothing_to_fold"}

        entries = self.list_entries(conversation_id)
        payload = {
            "当前会话记忆": [
                {"id": item["memory_id"], "text": item["text"]} for item in entries
            ],
            "较早对话": [
                {
                    "timestamp": str(row.get("timestamp") or ""),
                    "user": str(row.get("user_input") or "")[:600],
                    "assistant": str(row.get("assistant_response") or "")[:900],
                }
                for row in fold[-24:]
            ],
            "保留原文的最近轮数": keep,
        }
        try:
            from server.app.core_tool.core.chat_llm import Chat_llm_json

            raw = Chat_llm_json(
                message=json.dumps(payload, ensure_ascii=False),
                prompt=_COMPRESS_PROMPT,
                flag=0,
            )
            parsed = json.loads(str(raw or "{}"))
        except Exception as exc:
            logger.warning("conversation memory compression failed: %s", exc)
            return {"compressed": False, "reason": "llm_failed"}

        ops = parsed.get("ops") if isinstance(parsed, dict) else None
        if not isinstance(ops, list):
            return {"compressed": False, "reason": "bad_output"}

        with self._lock:
            current = self._read_entries(conversation_id)
            merged, applied = self._apply_ops(current, ops)
            try:
                self._write_entries(conversation_id, merged)
            except (OSError, ValueError) as exc:
                logger.warning("conversation memory write failed: %s", exc)
                return {"compressed": False, "reason": "write_failed"}

            state = self._load_state(conversation_id)
            state["folded_upto_id"] = int(fold[-1].get("id") or 0)
            state["last_compressed_at"] = _now()
            state["compressed_turns"] = int(state.get("compressed_turns") or 0) + len(fold)
            next_id = 1
            for item in merged:
                try:
                    next_id = max(next_id, int(item["memory_id"].split("-")[1]) + 1)
                except (IndexError, ValueError):
                    continue
            state["next_id"] = next_id
            state["updated_at"] = _now()
            self._save_state(conversation_id, state)

        return {
            "compressed": True,
            "folded_turns": len(fold),
            "ops": applied,
            "entries": len(merged),
        }

    def _compress_worker(self, conversation_id: str) -> None:
        try:
            self.compress(conversation_id)
        except Exception:
            logger.warning("conversation memory compression crashed", exc_info=True)
        finally:
            with _COMPRESS_LOCK:
                _COMPRESS_RUNNING.discard(conversation_id)

    def maybe_compress_async(self, conversation_id: Any) -> None:
        """Trigger folding in the background when the window is exceeded."""
        cid = str(conversation_id or "").strip()
        if not cid:
            return
        if cid != SHARED_CONVERSATION_ID and str(
            os.getenv("CHACO_MEMORY_COMPRESS_ALL", "true")
        ).strip().lower() not in {"1", "true", "yes", "on"}:
            return
        if self.pending_turn_count(cid) <= COMPRESS_TRIGGER_TURNS:
            return
        with _COMPRESS_LOCK:
            if cid in _COMPRESS_RUNNING:
                return
            _COMPRESS_RUNNING.add(cid)
        threading.Thread(
            target=self._compress_worker,
            args=(cid,),
            name=f"conversation-memory-{cid}",
            daemon=True,
        ).start()

    def remember_push(self, conversation_id: Any, text: Any) -> Dict[str, Any]:
        """Record what was pushed, dropping the oldest line when full."""
        content = _clean_text(f"已推送：{text}")[:MAX_ENTRY_CHARS]
        try:
            return self.remember(conversation_id, content)
        except ValueError:
            entries = self._read_entries(conversation_id)
            if not entries:
                raise
            self.forget(conversation_id, entries[0]["memory_id"])
            return self.remember(conversation_id, content)

    def execute(self, conversation_id: Any, *, operation: Any, text: Any = "", memory_id: Any = "") -> Dict[str, Any]:
        action = str(operation or "list").strip().lower()
        if action == "remember":
            result = self.remember(conversation_id, text)
        elif action == "revise":
            result = self.revise(conversation_id, memory_id, text)
        elif action == "forget":
            result = self.forget(conversation_id, memory_id)
        elif action == "list":
            result = {"changed": False}
        else:
            raise ValueError("operation must be remember, revise, forget, or list")
        entries = self.list_entries(conversation_id)
        return {
            "operation": action,
            **result,
            "entries": entries,
            "count": len(entries),
            "limit": MAX_ENTRIES,
            "path": str(self.memory_path(conversation_id)),
        }


conversation_memory_store = ConversationMemoryStore()

