from __future__ import annotations

import asyncio
import time
from typing import Any, Iterable, Optional

from .config import AutomationSettings
from .llm_factory import build_llm
from .models import BrowserRunResult, BrowserTask
from .session_manager import BrowserSessionManager
from .task_templates import build_instruction

try:
    from browser_use import Agent
except Exception as exc:  # pragma: no cover - optional dependency
    Agent = None
    _IMPORT_ERROR = exc
else:
    _IMPORT_ERROR = None


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, Iterable) and not isinstance(value, (str, bytes, dict)):
        return [str(x) for x in value]
    return [str(value)]


def _serialize_history(history: Any) -> Any:
    for attr in ("model_dump", "dict", "to_dict"):
        method = getattr(history, attr, None)
        if callable(method):
            try:
                return method()
            except Exception:
                continue
    to_json = getattr(history, "to_json", None)
    if callable(to_json):
        try:
            return to_json()
        except Exception:
            return None
    return None


class BrowserAutomationService:
    def __init__(self, settings: Optional[AutomationSettings] = None) -> None:
        self.settings = settings or AutomationSettings()
        self.session_manager = BrowserSessionManager(self.settings.browser)

    async def run(self, task: BrowserTask) -> BrowserRunResult:
        if _IMPORT_ERROR:
            return BrowserRunResult(
                success=False,
                message=f"browser-use import failed: {_IMPORT_ERROR}",
            )
        if Agent is None:
            return BrowserRunResult(success=False, message="Agent class is unavailable")

        instruction = build_instruction(task)
        session_id = task.session_id
        max_steps = task.max_steps or self.settings.default_max_steps
        step_timeout = task.step_timeout or self.settings.default_step_timeout
        max_failures = task.max_failures or self.settings.default_max_failures

        started_at = time.perf_counter()
        browser = await self.session_manager.acquire(session_id)

        try:
            llm = build_llm(self.settings.llm)
            agent_kwargs = {
                "task": instruction,
                "llm": llm,
                "browser": browser,
                "use_vision": task.use_vision,
                "step_timeout": step_timeout,
                "max_failures": max_failures,
            }
            if task.output_model_schema is not None:
                agent_kwargs["output_model_schema"] = task.output_model_schema
            if task.save_conversation_path:
                agent_kwargs["save_conversation_path"] = task.save_conversation_path

            agent = Agent(**agent_kwargs)
            history = await agent.run(max_steps=max_steps)

            final_result = ""
            final_result_fn = getattr(history, "final_result", None)
            if callable(final_result_fn):
                final_result = str(final_result_fn() or "")

            urls = _as_list(getattr(history, "urls", lambda: [])())
            actions = _as_list(getattr(history, "action_names", lambda: [])())
            errors = [
                str(x)
                for x in _as_list(getattr(history, "errors", lambda: [])())
                if str(x).strip() and str(x) != "None"
            ]
            steps = int(getattr(history, "number_of_steps", lambda: 0)() or 0)
            duration = float(getattr(history, "total_duration_seconds", lambda: 0.0)() or 0.0)

            is_successful_fn = getattr(history, "is_successful", None)
            success_state = is_successful_fn() if callable(is_successful_fn) else None
            success = bool(success_state) if success_state is not None else (not errors)

            message = final_result or (
                "Browser automation completed." if success else "Browser automation finished with issues."
            )
            return BrowserRunResult(
                success=success,
                message=message,
                final_result=final_result,
                structured_output=getattr(history, "structured_output", None),
                urls=urls,
                actions=actions,
                errors=errors,
                steps=steps,
                duration_seconds=duration if duration > 0 else (time.perf_counter() - started_at),
                raw_history=_serialize_history(history),
            )
        except Exception as exc:
            return BrowserRunResult(
                success=False,
                message=f"Browser automation failed: {exc}",
                duration_seconds=time.perf_counter() - started_at,
            )
        finally:
            await self.session_manager.release(browser, session_id)

    def run_sync(self, task: BrowserTask) -> BrowserRunResult:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self.run(task))
        raise RuntimeError("run_sync cannot be called inside an active event loop; use await run(...)")

    async def shutdown(self) -> None:
        await self.session_manager.shutdown()
