from __future__ import annotations

import asyncio
import json
import logging
import os
import uuid
from typing import Any, Dict, Optional

from .config import AutomationSettings, BrowserSettings, LLMSettings
from .models import BrowserTask
from .service import BrowserAutomationService

try:
    import browser_use as _browser_use_lib  # noqa: F401

    _IMPORT_ERROR: Optional[Exception] = None
except Exception as exc:  # pragma: no cover - optional dependency
    _IMPORT_ERROR = exc

logger = logging.getLogger(__name__)


def _coerce_bool(value: Any, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    return default


def _coerce_int(value: Any, default: int, minimum: int, maximum: int) -> int:
    try:
        parsed = int(value)
    except Exception:
        parsed = default
    return max(minimum, min(maximum, parsed))


class BrowserUse:
    """
    Compatibility wrapper that keeps the legacy BrowserUse interface but routes
    execution through BrowserAutomationService.
    """

    def __init__(
        self,
        headless: bool = False,
        browser_type: str = "chromium",
        browser_options: Optional[Dict[str, Any]] = None,
        *,
        llm_provider: Optional[str] = None,
        llm_model: Optional[str] = None,
        llm_extra: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.headless = headless
        self.browser_type = browser_type
        self.browser_options = dict(browser_options or {})
        self.llm_provider = str(
            llm_provider
            or os.getenv("BROWSER_AUTOMATION_LLM_PROVIDER")
            or "project_chat_llm"
        ).strip()
        self.llm_model = (llm_model or os.getenv("BROWSER_AUTOMATION_LLM_MODEL") or "").strip() or None
        self.llm_extra = dict(llm_extra or {})

        self.is_initialized = False
        self.last_error: Optional[str] = None
        self.think_cache: list[Dict[str, Any]] = []

        self._session_id = f"browseruse-{uuid.uuid4().hex[:12]}"
        self._service = BrowserAutomationService(settings=self._build_settings())

    def _build_settings(self) -> AutomationSettings:
        opts = dict(self.browser_options or {})
        provider = str(self.llm_provider or "").strip().lower()
        if provider not in {"browser_use", "openai", "project_chat_llm"}:
            provider = "project_chat_llm"

        window_size = opts.get("window_size") if isinstance(opts.get("window_size"), dict) else {}
        width = _coerce_int(
            opts.get("width", window_size.get("width", 1280)),
            default=1280,
            minimum=400,
            maximum=7680,
        )
        height = _coerce_int(
            opts.get("height", window_size.get("height", 800)),
            default=800,
            minimum=300,
            maximum=4320,
        )

        llm_extra = dict(self.llm_extra)
        if provider == "project_chat_llm":
            llm_extra.setdefault("flag", _coerce_int(os.getenv("BROWSER_AUTOMATION_CHAT_FLAG"), 1, 0, 9))
            llm_extra.setdefault(
                "history_max_turns",
                _coerce_int(os.getenv("BROWSER_AUTOMATION_HISTORY_TURNS"), 12, 0, 200),
            )

        settings = AutomationSettings(
            llm=LLMSettings(
                provider=provider,  # type: ignore[arg-type]
                model=self.llm_model,
                extra=llm_extra,
            ),
            browser=BrowserSettings(
                headless=_coerce_bool(opts.get("headless"), self.headless),
                browser_type=str(opts.get("browser_type") or self.browser_type or "chromium"),
                keep_alive=_coerce_bool(opts.get("keep_alive"), True),
                width=width,
                height=height,
                executable_path=opts.get("executable_path"),
                user_data_dir=opts.get("user_data_dir"),
                profile_directory=opts.get("profile_directory"),
                record_video_dir=opts.get("record_video_dir"),
            ),
            default_max_steps=_coerce_int(os.getenv("BROWSER_AUTOMATION_DEFAULT_MAX_STEPS"), 20, 1, 500),
            default_step_timeout=_coerce_int(os.getenv("BROWSER_AUTOMATION_STEP_TIMEOUT"), 120, 10, 1200),
            default_max_failures=_coerce_int(os.getenv("BROWSER_AUTOMATION_MAX_FAILURES"), 3, 1, 50),
        )
        return settings

    async def start_browser(self) -> bool:
        if _IMPORT_ERROR:
            self.last_error = f"browser_use library not available: {_IMPORT_ERROR}"
            logger.error(self.last_error)
            return False
        self.is_initialized = True
        self.last_error = None
        return True

    async def close_browser(self) -> None:
        self.is_initialized = False
        try:
            await self._service.shutdown()
        except Exception:
            logger.exception("Failed to close BrowserAutomationService cleanly")

    async def automate_task(self, user_input: str, max_steps: int = 10) -> Dict[str, Any]:
        if not self.is_initialized:
            started = await self.start_browser()
            if not started:
                return {
                    "success": False,
                    "content": self.last_error or "Browser not initialized.",
                    "think_cache": self.think_cache,
                }

        task = BrowserTask(
            task_type="custom",
            instruction=str(user_input or ""),
            max_steps=_coerce_int(max_steps, default=10, minimum=1, maximum=500),
            session_id=self._session_id,
        )

        try:
            result = await self._service.run(task)
            history_payload = self._normalize_history_payload(result.raw_history)
            if history_payload:
                self.think_cache = history_payload

            final_text = result.final_result or result.message or ""
            return {
                "success": bool(result.success),
                "content": final_text,
                "result": final_text,
                "structured_output": result.structured_output,
                "think_cache": self.think_cache,
                "urls": result.urls,
                "actions": result.actions,
                "errors": result.errors,
                "steps": result.steps,
                "duration_seconds": result.duration_seconds,
            }
        except Exception as exc:
            logger.exception("browser_use automation failed")
            return {
                "success": False,
                "content": f"Browser automation failed: {exc}",
                "think_cache": self.think_cache,
            }

    @staticmethod
    def _normalize_history_payload(history: Any) -> list[Dict[str, Any]]:
        if history is None:
            return []

        if isinstance(history, list):
            return [item for item in history if isinstance(item, dict)]

        if isinstance(history, dict):
            raw = history.get("history")
            if isinstance(raw, list):
                return [item for item in raw if isinstance(item, dict)]
            return [history]

        if isinstance(history, str):
            try:
                parsed = json.loads(history)
            except Exception:
                return []
            return BrowserUse._normalize_history_payload(parsed)

        return []


async def main() -> None:  # pragma: no cover - manual smoke usage
    browser_use = BrowserUse(headless=False)
    await browser_use.start_browser()
    result = await browser_use.automate_task(
        "Open https://example.com and summarize the page",
        max_steps=5,
    )
    print(result)
    await browser_use.close_browser()


if __name__ == "__main__":  # pragma: no cover - manual smoke usage
    asyncio.run(main())
