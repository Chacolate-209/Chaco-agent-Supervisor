from __future__ import annotations

import os
from typing import Any

from .config import LLMSettings
from .project_chat_llm import ProjectChatLLM

try:
    from browser_use import ChatBrowserUse, ChatOpenAI
except Exception as exc:  # pragma: no cover - optional dependency
    ChatBrowserUse = None
    ChatOpenAI = None
    _IMPORT_ERROR = exc
else:
    _IMPORT_ERROR = None


def build_llm(settings: LLMSettings) -> Any:
    if _IMPORT_ERROR:
        raise RuntimeError(f"browser-use import failed: {_IMPORT_ERROR}")

    provider = settings.provider.lower().strip()

    if provider == "browser_use":
        if ChatBrowserUse is None:
            raise RuntimeError("ChatBrowserUse is unavailable in current browser-use version")
        return ChatBrowserUse(**dict(settings.extra or {}))

    if provider == "openai":
        if ChatOpenAI is None:
            raise RuntimeError("ChatOpenAI is unavailable in current browser-use version")

        kwargs = dict(settings.extra or {})
        if settings.model:
            kwargs.setdefault("model", settings.model)

        api_key = os.getenv(settings.api_key_env)
        if api_key:
            kwargs.setdefault("api_key", api_key)

        return ChatOpenAI(**kwargs)

    if provider == "project_chat_llm":
        kwargs = dict(settings.extra or {})
        return ProjectChatLLM(
            model=settings.model or "project-chat-llm",
            flag=int(kwargs.pop("flag", 1)),
            history_max_turns=int(kwargs.pop("history_max_turns", 12)),
        )

    raise ValueError(f"Unsupported LLM provider: {settings.provider}")
