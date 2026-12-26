"""Per-conversation compression layer for older dialogue.

Recent dialogue stays verbatim in the prompt.  Everything older than that
window is periodically summarized into an internal state file; the summary is
injected into later prompts.  This state is deliberately separate from the
model-maintained shared conversation note.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from server.app.core_tool.core.global_params import DATA_PATH

logger = logging.getLogger(__name__)

MAX_SUMMARY_CHARS = 2400
MAX_FOLD_BATCH = 30


def _env_int(name: str, default: int, *, minimum: int, maximum: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        value = default
    return max(minimum, min(maximum, value))


# The same recent-window value is used when building both chat and supervisor
# prompts, and compression keeps exactly that many recent turns verbatim.
# The trigger stays a few turns above it so folding does not run on every turn.
RECENT_HISTORY_TURNS = _env_int(
    "CHACO_HISTORY_TURNS", 12, minimum=6, maximum=60
)
COMPRESS_KEEP_TURNS = RECENT_HISTORY_TURNS
COMPRESS_TRIGGER_TURNS = max(
    COMPRESS_KEEP_TURNS + 1,
    _env_int(
        "CHACO_CONTEXT_TRIGGER_TURNS",
        COMPRESS_KEEP_TURNS + 6,
        minimum=COMPRESS_KEEP_TURNS + 1,
        maximum=COMPRESS_KEEP_TURNS + 60,
    ),
)

_CONTEXT_COMPRESS_PROMPT = """你是较早对话的上下文压缩器。把“新增较早对话”合并进“现有压缩摘要”，供后续对话继续参考。
只输出 JSON 对象：
{"summary":"合并后的摘要"}

规则：
1. 保留仍会影响后续判断的内容：用户目标、约束/偏好、已确认结论、未完成事项、重要对象和时间。
2. 删除寒暄、重复、过程日志、失败重试细节和模型猜测；不要逐句转写。
3. 不得编造对话里没有的信息；不要把 AI 建议写成用户确认。
4. 摘要用简洁中文陈述，不超过 1800 字。
"""

_COMPRESS_LOCK = threading.Lock()
_COMPRESS_RUNNING: set[str] = set()


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _safe_id(value: Any) -> str:
    text = str(value or "").strip()
    text = re.sub(r"[^\w.\-]+", "_", text)
    text = text[:120]
    if not text or text in {".", ".."}:
        return "unknown"
    return text


def _parse_json(raw: Any) -> Dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    text = str(raw or "").strip()
    match = re.search(r"\{[\s\S]*\}", text)
    if not match:
        return {}
    try:
        value = json.loads(match.group(0))
    except Exception:
        return {}
    return value if isinstance(value, dict) else {}


class ContextCompressionStore:
    def __init__(self, root: Path | None = None) -> None:
        self.root = (root or (Path(DATA_PATH).resolve() / "conversations")).resolve()
        self._lock = threading.RLock()

    def _conversation_dir(self, conversation_id: Any) -> Path:
        path = (self.root / _safe_id(conversation_id)).resolve()
        path.relative_to(self.root)
        return path

    def _state_path(self, conversation_id: Any) -> Path:
        return self._conversation_dir(conversation_id) / "context_compression.json"

    def _load_state(self, conversation_id: Any) -> Dict[str, Any]:
        path = self._state_path(conversation_id)
        if not path.exists():
            return {}
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return {}
        return payload if isinstance(payload, dict) else {}

    def _save_state(self, conversation_id: Any, state: Dict[str, Any]) -> None:
        path = self._state_path(conversation_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        state = dict(state)
        state["updated_at"] = _now()
        temp = path.with_name(path.name + ".tmp")
        with temp.open("w", encoding="utf-8", newline="\n") as handle:
            json.dump(state, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)

    def folded_upto_id(self, conversation_id: Any) -> int:
        try:
            return int(self._load_state(conversation_id).get("folded_upto_id") or 0)
        except (TypeError, ValueError):
            return 0

    def summary(self, conversation_id: Any) -> str:
        return str(self._load_state(conversation_id).get("summary") or "").strip()

    def pending_turn_count(self, conversation_id: Any) -> int:
        try:
            from server.app.core_tool.core.main_manager.history_manager import history_manager

            return history_manager.count_conversation_records(
                str(conversation_id or ""),
                after_id=self.folded_upto_id(conversation_id),
            )
        except Exception:
            return 0

    def clear(self, conversation_id: Any) -> None:
        """Drop the derived context for a conversation whose history was deleted."""
        try:
            self._state_path(conversation_id).unlink(missing_ok=True)
        except OSError:
            logger.debug("context compression state clear failed", exc_info=True)

    def render_context(self, conversation_id: Any) -> str:
        summary = self.summary(conversation_id)
        if not summary:
            return ""
        return (
            "【较早对话压缩摘要（系统自动整理，可能不完整，不代表用户确认）】\n"
            f"{summary}\n"
            "（系统自动压缩较早对话，可能不完整；需要细节时查阅对话历史）"
        )

    def compress(self, conversation_id: Any, *, trigger_turns: int = 0) -> Dict[str, Any]:
        keep = COMPRESS_KEEP_TURNS
        trigger = max(keep + 1, int(trigger_turns or COMPRESS_TRIGGER_TURNS))
        try:
            from server.app.core_tool.core.main_manager.history_manager import history_manager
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

        fold = unfolded[:-keep][:MAX_FOLD_BATCH]
        if not fold:
            return {"compressed": False, "reason": "nothing_to_fold"}

        payload = {
            "现有压缩摘要": self.summary(conversation_id) or "（无）",
            "新增较早对话": [
                {
                    "timestamp": str(row.get("timestamp") or ""),
                    "user": str(row.get("user_input") or "")[:600],
                    "assistant": str(row.get("assistant_response") or "")[:900],
                }
                for row in fold
            ],
            "保留原文的最近轮数": keep,
        }
        try:
            from server.app.core_tool.core.chat_llm import Chat_llm_json

            raw = Chat_llm_json(
                message=json.dumps(payload, ensure_ascii=False),
                prompt=_CONTEXT_COMPRESS_PROMPT,
                flag=0,
            )
            parsed = _parse_json(raw)
        except Exception:
            logger.warning("context compression failed", exc_info=True)
            return {"compressed": False, "reason": "llm_failed"}
        summary = str(parsed.get("summary") or "").strip()[:MAX_SUMMARY_CHARS]
        if not summary:
            return {"compressed": False, "reason": "bad_output"}

        with self._lock:
            state = self._load_state(conversation_id)
            state["summary"] = summary
            state["folded_upto_id"] = int(fold[-1].get("id") or 0)
            state["folded_turns"] = int(state.get("folded_turns") or 0) + len(fold)
            try:
                self._save_state(conversation_id, state)
            except OSError:
                logger.warning("context compression state write failed", exc_info=True)
                return {"compressed": False, "reason": "write_failed"}
        return {
            "compressed": True,
            "folded_turns": len(fold),
            "summary_chars": len(summary),
        }

    def _worker(self, conversation_id: str) -> None:
        try:
            # A long backlog is folded in bounded batches so one LLM call
            # never receives the whole old history at once.
            for _ in range(8):
                result = self.compress(conversation_id)
                if not result.get("compressed"):
                    break
                if self.pending_turn_count(conversation_id) <= COMPRESS_TRIGGER_TURNS:
                    break
        except Exception:
            logger.warning("context compression crashed", exc_info=True)
        finally:
            with _COMPRESS_LOCK:
                _COMPRESS_RUNNING.discard(conversation_id)

    def maybe_compress_async(self, conversation_id: Any) -> None:
        cid = str(conversation_id or "").strip()
        if not cid:
            return
        if self.pending_turn_count(cid) <= COMPRESS_TRIGGER_TURNS:
            return
        with _COMPRESS_LOCK:
            if cid in _COMPRESS_RUNNING:
                return
            _COMPRESS_RUNNING.add(cid)
        threading.Thread(
            target=self._worker,
            args=(cid,),
            name=f"context-compression-{cid}",
            daemon=True,
        ).start()


context_compression_store = ContextCompressionStore()

__all__ = [
    "ContextCompressionStore",
    "COMPRESS_TRIGGER_TURNS",
    "RECENT_HISTORY_TURNS",
    "context_compression_store",
]
