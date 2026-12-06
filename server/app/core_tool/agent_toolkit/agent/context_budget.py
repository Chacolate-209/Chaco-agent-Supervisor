from __future__ import annotations

import json
import math
import os
import re
from typing import TYPE_CHECKING, Any, Dict, Iterable, List, Optional

from server.app.core_tool.agent_toolkit.common.types import Message

if TYPE_CHECKING:
    from server.app.core_tool.agent_toolkit.agent.llm_agent import LLMAgent


DEFAULT_CONTEXT_WINDOW = int(os.getenv("AGENT_TOOLKIT_CONTEXT_WINDOW", "128000"))
SUMMARY_RESERVED_OUTPUT_TOKENS = int(
    os.getenv("AGENT_TOOLKIT_CONTEXT_SUMMARY_RESERVED_OUTPUT_TOKENS", "12000")
)
AUTOCOMPACT_BUFFER_TOKENS = int(
    os.getenv("AGENT_TOOLKIT_CONTEXT_AUTOCOMPACT_BUFFER_TOKENS", "10000")
)
WARNING_THRESHOLD_BUFFER_TOKENS = int(
    os.getenv("AGENT_TOOLKIT_CONTEXT_WARNING_BUFFER_TOKENS", "18000")
)
ERROR_THRESHOLD_BUFFER_TOKENS = int(
    os.getenv("AGENT_TOOLKIT_CONTEXT_ERROR_BUFFER_TOKENS", "10000")
)
BLOCKING_BUFFER_TOKENS = int(
    os.getenv("AGENT_TOOLKIT_CONTEXT_BLOCKING_BUFFER_TOKENS", "3000")
)

MODEL_CONTEXT_HINTS: tuple[tuple[str, int], ...] = (
    ("claude", 200000),
    ("gpt-5", 200000),
    ("gpt-4.1", 200000),
    ("gpt-4o", 128000),
    ("qwen", 128000),
    ("deepseek", 128000),
    ("glm", 128000),
)


class TaskContextBudgetHelper:
    def __init__(self, agent: "LLMAgent") -> None:
        self.agent = agent

    def infer_model_context_window(self) -> int:
        explicit = int(os.getenv("AGENT_TOOLKIT_CONTEXT_WINDOW", "0") or 0)
        if explicit > 0:
            return explicit

        model_name = str(getattr(self.agent.llm, "model_name", "") or "").strip().lower()
        for marker, window in MODEL_CONTEXT_HINTS:
            if marker in model_name:
                return window
        return DEFAULT_CONTEXT_WINDOW

    @staticmethod
    def estimate_text_tokens(text: Any) -> int:
        value = str(text or "")
        if not value:
            return 0

        cjk_count = len(re.findall(r"[\u4e00-\u9fff]", value))
        non_cjk_chars = max(0, len(value) - cjk_count)
        ascii_like = math.ceil(non_cjk_chars / 4)
        punctuation = len(re.findall(r"[^\w\s\u4e00-\u9fff]", value))
        return max(1, cjk_count + ascii_like + math.ceil(punctuation / 8))

    @classmethod
    def estimate_tool_calls_tokens(cls, tool_calls: Optional[Iterable[dict[str, Any]]]) -> int:
        total = 0
        for call in list(tool_calls or []):
            if not isinstance(call, dict):
                continue
            total += 8
            total += cls.estimate_text_tokens(call.get("tool_name"))
            total += cls.estimate_text_tokens(call.get("arguments"))
        return total

    @classmethod
    def estimate_message_tokens(cls, message: Message) -> int:
        total = 6
        total += cls.estimate_text_tokens(getattr(message, "role", ""))
        total += cls.estimate_text_tokens(cls._message_content_text(message))
        total += cls.estimate_tool_calls_tokens(getattr(message, "tool_calls", []))
        if getattr(message, "tool_call_id", None):
            total += cls.estimate_text_tokens(getattr(message, "tool_call_id"))
        if getattr(message, "name", None):
            total += cls.estimate_text_tokens(getattr(message, "name"))
        return total

    @classmethod
    def estimate_messages_tokens(cls, messages: Iterable[Message]) -> int:
        return sum(cls.estimate_message_tokens(message) for message in list(messages or []))

    @classmethod
    def estimate_tools_tokens(cls, tools: Optional[Iterable[dict[str, Any]]]) -> int:
        total = 0
        for tool in list(tools or []):
            if not isinstance(tool, dict):
                continue
            try:
                payload = json.dumps(tool, ensure_ascii=False, default=str)
            except Exception:
                payload = str(tool)
            total += cls.estimate_text_tokens(payload)
        return total

    def calculate_budget(
        self,
        *,
        messages: List[Message],
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        model_context_window = self.infer_model_context_window()
        effective_context_window = max(
            1000,
            model_context_window - SUMMARY_RESERVED_OUTPUT_TOKENS,
        )
        message_tokens = self.estimate_messages_tokens(messages)
        tool_tokens = self.estimate_tools_tokens(tools)
        estimated_prompt_tokens = message_tokens + tool_tokens
        auto_compact_threshold = max(
            1000,
            effective_context_window - AUTOCOMPACT_BUFFER_TOKENS,
        )
        warning_threshold = max(
            1000,
            auto_compact_threshold - WARNING_THRESHOLD_BUFFER_TOKENS,
        )
        error_threshold = max(
            1000,
            auto_compact_threshold - ERROR_THRESHOLD_BUFFER_TOKENS,
        )
        blocking_limit = max(
            1000,
            effective_context_window - BLOCKING_BUFFER_TOKENS,
        )
        percent_left = max(
            0,
            round(((auto_compact_threshold - estimated_prompt_tokens) / auto_compact_threshold) * 100),
        )
        return {
            "model_context_window": model_context_window,
            "reserved_output_tokens": SUMMARY_RESERVED_OUTPUT_TOKENS,
            "effective_context_window": effective_context_window,
            "message_tokens": message_tokens,
            "tool_tokens": tool_tokens,
            "estimated_prompt_tokens": estimated_prompt_tokens,
            "auto_compact_threshold": auto_compact_threshold,
            "warning_threshold": warning_threshold,
            "error_threshold": error_threshold,
            "blocking_limit": blocking_limit,
            "percent_left": percent_left,
            "is_above_warning_threshold": estimated_prompt_tokens >= warning_threshold,
            "is_above_error_threshold": estimated_prompt_tokens >= error_threshold,
            "is_above_auto_compact_threshold": estimated_prompt_tokens >= auto_compact_threshold,
            "is_at_blocking_limit": estimated_prompt_tokens >= blocking_limit,
        }

    def update_state(
        self,
        *,
        messages: List[Message],
        tools: Optional[List[Dict[str, Any]]] = None,
        actual_prompt_tokens: Optional[int] = None,
    ) -> Dict[str, Any]:
        budget = self.calculate_budget(messages=messages, tools=tools)
        if actual_prompt_tokens is not None and actual_prompt_tokens > 0:
            budget["actual_prompt_tokens"] = int(actual_prompt_tokens)
        self.agent._compaction_state["token_budget"] = budget
        if actual_prompt_tokens is not None and actual_prompt_tokens > 0:
            self.agent._compaction_state["last_actual_prompt_tokens"] = int(actual_prompt_tokens)
        return budget

    @staticmethod
    def _message_content_text(message: Message) -> str:
        content = getattr(message, "content", "")
        if isinstance(content, list):
            parts: List[str] = []
            for item in content:
                if isinstance(item, dict):
                    parts.append(str(item.get("text") or item.get("content") or ""))
                else:
                    parts.append(str(item))
            return "\n".join(part for part in parts if part).strip()
        return str(content or "").strip()
