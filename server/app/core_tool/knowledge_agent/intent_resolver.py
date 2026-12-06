from __future__ import annotations

import json
import logging
import os
import threading
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Any, Dict, Optional

from server.app.core_tool.core.chat_llm import Chat_llm
from server.app.core_tool.core.global_params import DATA_PATH
from .query_profile import infer_memory_intent, matched_memory_intent_markers

logger = logging.getLogger(__name__)

VALID_INTENT_HINTS = {
    "fact_recall",
    "episode_recall",
    "state_followup",
    "life_data_lookup",
}

# Old hints remain accepted for persisted state and external callers; they are
# collapsed onto the four retrieval shapes below.
LEGACY_INTENT_MAP = {
    "general_chat": "fact_recall",
    "preference_recall": "fact_recall",
    "relationship_lookup": "fact_recall",
    "recent_recall": "episode_recall",
    "timeline_lookup": "episode_recall",
    "plan_followup": "state_followup",
    "life_data_lookup": "life_data_lookup",
}


def normalize_intent_hint(value: Any) -> str:
    intent = str(value or "").strip()
    if intent in VALID_INTENT_HINTS:
        return intent
    return LEGACY_INTENT_MAP.get(intent, "")

_FOLLOW_UP_MARKERS = (
    "那个",
    "这个",
    "这个呢",
    "那个呢",
    "然后",
    "接着",
    "继续",
    "后来",
    "还有呢",
    "那",
    "那后来",
    "再说说",
)

_INTENT_CLASSIFY_PROMPT = """
你是记忆检索意图分类器。
请只输出一个 JSON 对象，不要输出解释文字。

可选 intent_hint 只有：
- fact_recall：问偏好、习惯、人物关系、稳定事实
- episode_recall：问过去发生过什么、最近聊过什么、某个时间点/时间段
- state_followup：问计划、提醒、待办、还没完成的事
- life_data_lookup：问账目、日程、饮食、位置等本地生活数据库

输出格式：
{
  "intent_hint": "以上 4 个值之一",
  "confidence": 0.0,
  "reason": "一句简短原因"
}

要求：只选最接近的一个；无法判断时用 fact_recall。

用户问题：
{query}
"""


@dataclass
class IntentResolution:
    intent_hint: str
    confidence: float
    source: str
    reason: str = ""


class MemoryIntentResolver:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        memory_dir = os.path.join(DATA_PATH, "memory")
        self._state_file = os.path.join(memory_dir, "intent_state.json")

    def resolve(
        self,
        query: str,
        *,
        session_id: Optional[str] = None,
        conversation_id: Optional[str] = None,
        explicit_intent_hint: Optional[str] = None,
    ) -> IntentResolution:
        state_key = self._resolve_state_key(session_id=session_id, conversation_id=conversation_id)
        explicit = self._normalize_intent_hint(explicit_intent_hint)
        if explicit:
            resolution = IntentResolution(
                intent_hint=explicit,
                confidence=1.0,
                source="explicit",
                reason="explicit_intent_hint",
            )
            self._remember(state_key, query, resolution)
            return resolution

        state_entry = self._get_state_entry(state_key)
        ruled = self._resolve_from_rules(query)
        if ruled is not None:
            self._remember(state_key, query, ruled)
            return ruled

        inherited = self._resolve_from_state(query, state_entry)
        if inherited is not None:
            self._remember(state_key, query, inherited)
            return inherited

        model_result = self._resolve_from_model(query)
        if model_result is not None:
            self._remember(state_key, query, model_result)
            return model_result

        resolution = IntentResolution(
            intent_hint="fact_recall",
            confidence=0.35,
            source="default",
            reason="fallback_default",
        )
        self._remember(state_key, query, resolution)
        return resolution

    @staticmethod
    def _normalize_intent_hint(value: Optional[str]) -> str:
        return normalize_intent_hint(value)

    def _resolve_from_state(
        self,
        query: str,
        state_entry: Optional[Dict[str, Any]],
    ) -> Optional[IntentResolution]:
        if not state_entry:
            return None
        intent_hint = self._normalize_intent_hint(state_entry.get("intent_hint"))
        updated_at = str(state_entry.get("updated_at") or "").strip()
        if not intent_hint or not updated_at:
            return None
        try:
            updated_dt = datetime.fromisoformat(updated_at)
        except Exception:
            return None
        if datetime.now() - updated_dt > timedelta(hours=12):
            return None

        stripped = str(query or "").strip()
        if not stripped:
            return None
        if len(stripped) > 12 and not any(marker in stripped for marker in _FOLLOW_UP_MARKERS):
            return None
        if not any(marker in stripped for marker in _FOLLOW_UP_MARKERS) and len(stripped) > 6:
            return None

        return IntentResolution(
            intent_hint=intent_hint,
            confidence=0.82,
            source="session_carry",
            reason="short_follow_up_query",
        )

    @staticmethod
    def _resolve_from_rules(query: str) -> Optional[IntentResolution]:
        text = str(query or "").strip()
        if not text:
            return None
        intent_hint = infer_memory_intent(text)
        matched = matched_memory_intent_markers(text, intent_hint)
        if not matched:
            return None
        return IntentResolution(
            intent_hint=intent_hint,
            confidence=0.84,
            source="rule",
            reason="matched:" + ",".join(matched[:3]),
        )

    def _resolve_from_model(self, query: str) -> Optional[IntentResolution]:
        text = str(query or "").strip()
        if not text:
            return None
        prompt = _INTENT_CLASSIFY_PROMPT.replace("{query}", text)
        try:
            raw = str(Chat_llm(message="", prompt=prompt, flag=0) or "").strip()
        except Exception as exc:
            logger.debug("intent classification model call failed", exc_info=exc)
            return None

        parsed = self._parse_json_object(raw)
        intent_hint = self._normalize_intent_hint(parsed.get("intent_hint"))
        if not intent_hint:
            return None
        confidence = parsed.get("confidence")
        try:
            confidence_value = float(confidence)
        except Exception:
            confidence_value = 0.65
        return IntentResolution(
            intent_hint=intent_hint,
            confidence=max(0.0, min(confidence_value, 1.0)),
            source="model",
            reason=str(parsed.get("reason") or "").strip(),
        )

    @staticmethod
    def _parse_json_object(text: str) -> Dict[str, Any]:
        import re

        if not text:
            return {}
        match = re.search(r"\{[\s\S]*\}", text)
        payload = match.group(0) if match else text
        try:
            data = json.loads(payload)
        except Exception:
            return {}
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _resolve_state_key(
        *,
        session_id: Optional[str],
        conversation_id: Optional[str],
    ) -> str:
        preferred = str(conversation_id or "").strip()
        if preferred:
            return preferred
        return str(session_id or "").strip()

    def _remember(
        self,
        state_key: str,
        query: str,
        resolution: IntentResolution,
    ) -> None:
        normalized_state_key = str(state_key or "").strip()
        if not normalized_state_key:
            return
        state = self._load_state()
        state[normalized_state_key] = {
            "intent_hint": resolution.intent_hint,
            "query": str(query or "").strip(),
            "updated_at": datetime.now().isoformat(),
            "source": resolution.source,
            "confidence": resolution.confidence,
        }
        self._write_state(state)

    def _get_state_entry(self, state_key: str) -> Optional[Dict[str, Any]]:
        normalized_state_key = str(state_key or "").strip()
        if not normalized_state_key:
            return None
        state = self._load_state()
        payload = state.get(normalized_state_key)
        return payload if isinstance(payload, dict) else None

    def _load_state(self) -> Dict[str, Any]:
        with self._lock:
            if not os.path.exists(self._state_file):
                return {}
            try:
                with open(self._state_file, "r", encoding="utf-8") as handle:
                    data = json.load(handle)
            except Exception:
                return {}
            if not isinstance(data, dict):
                return {}
            cutoff = datetime.now() - timedelta(days=3)
            kept: Dict[str, Any] = {}
            changed = False
            for key, value in data.items():
                if not isinstance(value, dict):
                    changed = True
                    continue
                updated_at = str(value.get("updated_at") or "").strip()
                try:
                    updated_dt = datetime.fromisoformat(updated_at)
                except Exception:
                    changed = True
                    continue
                if updated_dt < cutoff:
                    changed = True
                    continue
                kept[key] = value
            if changed:
                self._write_state_unlocked(kept)
            return kept

    def _write_state(self, state: Dict[str, Any]) -> None:
        with self._lock:
            self._write_state_unlocked(state)

    def _write_state_unlocked(self, state: Dict[str, Any]) -> None:
        os.makedirs(os.path.dirname(self._state_file), exist_ok=True)
        with open(self._state_file, "w", encoding="utf-8") as handle:
            json.dump(state, handle, ensure_ascii=False, indent=2)


intent_resolver = MemoryIntentResolver()

__all__ = [
    "IntentResolution",
    "MemoryIntentResolver",
    "VALID_INTENT_HINTS",
    "LEGACY_INTENT_MAP",
    "normalize_intent_hint",
    "intent_resolver",
]
