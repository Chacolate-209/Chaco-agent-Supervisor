from __future__ import annotations

import asyncio
import inspect
from typing import Dict, Optional

from .config import BrowserSettings

try:
    from browser_use import Browser
except Exception as exc:  # pragma: no cover - optional dependency
    Browser = None
    _IMPORT_ERROR = exc
else:
    _IMPORT_ERROR = None


async def _call_maybe_async(obj: object, method_name: str) -> bool:
    method = getattr(obj, method_name, None)
    if method is None:
        return False
    result = method()
    if inspect.isawaitable(result):
        await result
    return True


class BrowserSessionManager:
    def __init__(self, settings: BrowserSettings) -> None:
        self.settings = settings
        self._sessions: Dict[str, object] = {}
        self._lock = asyncio.Lock()

    def _browser_kwargs(self) -> dict:
        kwargs = {
            "headless": self.settings.headless,
            "window_size": {"width": self.settings.width, "height": self.settings.height},
            "keep_alive": self.settings.keep_alive,
        }

        browser_type = str(self.settings.browser_type or "").strip().lower()
        if browser_type in {"chrome", "msedge"}:
            kwargs["channel"] = browser_type

        if self.settings.executable_path:
            kwargs["executable_path"] = self.settings.executable_path
        if self.settings.user_data_dir:
            kwargs["user_data_dir"] = self.settings.user_data_dir
        if self.settings.profile_directory:
            kwargs["profile_directory"] = self.settings.profile_directory

        video_dir = self.settings.normalized_video_dir()
        if video_dir:
            kwargs["record_video_dir"] = video_dir
        return kwargs

    def _new_browser(self) -> object:
        if _IMPORT_ERROR:
            raise RuntimeError(f"browser-use import failed: {_IMPORT_ERROR}")
        if Browser is None:
            raise RuntimeError("Browser class is unavailable in current browser-use version")
        return Browser(**self._browser_kwargs())

    async def acquire(self, session_id: Optional[str]) -> object:
        if not session_id or not self.settings.keep_alive:
            return self._new_browser()

        async with self._lock:
            existing = self._sessions.get(session_id)
            if existing is not None:
                return existing
            browser = self._new_browser()
            self._sessions[session_id] = browser
            return browser

    async def release(self, browser: object, session_id: Optional[str]) -> None:
        if session_id and self.settings.keep_alive:
            async with self._lock:
                cached = self._sessions.get(session_id)
                if cached is browser:
                    return
        await self._close_browser(browser)

    async def close_session(self, session_id: str) -> None:
        async with self._lock:
            browser = self._sessions.pop(session_id, None)
        if browser is not None:
            await self._close_browser(browser)

    async def shutdown(self) -> None:
        async with self._lock:
            sessions = list(self._sessions.values())
            self._sessions.clear()
        for browser in sessions:
            await self._close_browser(browser)

    @staticmethod
    async def _close_browser(browser: object) -> None:
        for method_name in ("kill", "close", "stop"):
            try:
                called = await _call_maybe_async(browser, method_name)
                if called:
                    return
            except Exception:
                continue
