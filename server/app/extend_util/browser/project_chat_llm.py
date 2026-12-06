from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Any, Sequence, TypeVar

T = TypeVar("T")

try:
    from browser_use.llm.messages import BaseMessage
    from browser_use.llm.views import ChatInvokeCompletion
except Exception:  # pragma: no cover - optional dependency
    BaseMessage = Any

    class ChatInvokeCompletion:  # type: ignore[no-redef]
        def __init__(self, completion: Any, usage: Any = None, stop_reason: Any = None) -> None:
            self.completion = completion
            self.usage = usage
            self.stop_reason = stop_reason


def _import_chat_llm_raw() -> Any:
    from server.app.core_tool.core.chat_llm import Chat_llm_raw  # local import to avoid heavy side effects

    return Chat_llm_raw


def _extract_first_json_payload(text: str) -> str:
    if not text:
        return ""

    start_candidates = [idx for idx in (text.find("{"), text.find("[")) if idx >= 0]
    if not start_candidates:
        return ""

    start = min(start_candidates)
    opening = text[start]
    closing = "}" if opening == "{" else "]"
    depth = 0
    in_string = False
    escape = False

    for idx in range(start, len(text)):
        ch = text[idx]
        if in_string:
            if escape:
                escape = False
                continue
            if ch == "\\":
                escape = True
                continue
            if ch == '"':
                in_string = False
            continue

        if ch == '"':
            in_string = True
            continue
        if ch == opening:
            depth += 1
            continue
        if ch == closing:
            depth -= 1
            if depth == 0:
                return text[start : idx + 1]

    return ""


def _message_text(message: BaseMessage) -> str:
    text = getattr(message, "text", "")
    if isinstance(text, str):
        return text.strip()
    return str(text).strip()


def _build_chat_inputs(messages: Sequence[BaseMessage], history_max_turns: int) -> tuple[str, str, str]:
    system_parts: list[str] = []
    chat_items: list[tuple[str, str]] = []

    for msg in messages:
        role = str(getattr(msg, "role", "") or "").strip().lower()
        text = _message_text(msg)
        if not text:
            continue
        if role == "system":
            system_parts.append(text)
        else:
            chat_items.append((role or "user", text))

    user_message = ""
    user_idx = -1
    for idx in range(len(chat_items) - 1, -1, -1):
        if chat_items[idx][0] == "user":
            user_idx = idx
            user_message = chat_items[idx][1]
            break

    if not user_message and chat_items:
        user_idx = len(chat_items) - 1
        user_message = chat_items[-1][1]
    if not user_message:
        user_message = "Continue with the task."

    history_items = [f"{role}: {text}" for idx, (role, text) in enumerate(chat_items) if idx != user_idx]
    if history_max_turns > 0:
        history_items = history_items[-(history_max_turns * 2) :]

    history_text = "\n".join(history_items)
    prompt = "\n\n".join(system_parts).strip()
    return prompt, user_message, history_text


@dataclass
class ProjectChatLLM:
    model: str = "project-chat-llm"
    flag: int = 1
    history_max_turns: int = 12

    @property
    def provider(self) -> str:
        return "project_chat_llm"

    @property
    def name(self) -> str:
        return str(self.model)

    @property
    def model_name(self) -> str:
        return str(self.model)

    async def ainvoke(
        self,
        messages: list[BaseMessage],
        output_format: type[T] | None = None,
        **_: Any,
    ) -> ChatInvokeCompletion[T] | ChatInvokeCompletion[str]:
        chat_llm_raw = _import_chat_llm_raw()
        prompt, user_message, history = _build_chat_inputs(messages, self.history_max_turns)

        if output_format is not None:
            schema = json.dumps(output_format.model_json_schema(), ensure_ascii=False)
            prompt = (
                f"{prompt}\n\n"
                "You must output valid JSON only and match this schema strictly:\n"
                f"{schema}\n"
            ).strip()

        completion = await asyncio.to_thread(chat_llm_raw, user_message, prompt, history, self.flag)
        text = completion if isinstance(completion, str) else str(completion)

        if output_format is None:
            return ChatInvokeCompletion(completion=text, usage=None, stop_reason=None)

        try:
            parsed = output_format.model_validate_json(text)
        except Exception:
            payload = _extract_first_json_payload(text)
            if not payload:
                raise ValueError(f"Model did not return valid JSON for {output_format.__name__}") from None
            parsed = output_format.model_validate_json(payload)

        return ChatInvokeCompletion(completion=parsed, usage=None, stop_reason=None)
