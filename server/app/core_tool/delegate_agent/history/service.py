"""Fetch bound CLI native history for a scheduled agent thread."""

from __future__ import annotations

from typing import Any, Dict, List

from ..providers import normalize_provider_id
from . import antigravity, claude, codex, deepseek_harness, opencode, resumable

_FETCHERS = {
    "codex": codex.fetch_messages,
    "claude": claude.fetch_messages,
    "opencode": opencode.fetch_messages,
    "antigravity": antigravity.fetch_messages,
    "deepseek_harness": deepseek_harness.fetch_messages,
    "qwen": lambda **kwargs: resumable.fetch_messages(provider="qwen", **kwargs),
    "github_copilot": lambda **kwargs: resumable.fetch_messages(provider="github_copilot", **kwargs),
    "cursor_agent": lambda **kwargs: resumable.fetch_messages(provider="cursor_agent", **kwargs),
    "kiro": lambda **kwargs: resumable.fetch_messages(provider="kiro", **kwargs),
}

_LISTERS = {
    "codex": getattr(codex, "list_session_files", None),
    "claude": getattr(claude, "list_session_files", None),
    "opencode": getattr(opencode, "list_session_files", None),
    "antigravity": getattr(antigravity, "list_session_files", None),
    "deepseek_harness": getattr(deepseek_harness, "list_session_files", None),
    "qwen": lambda **kwargs: resumable.list_session_files(provider="qwen", **kwargs),
    "github_copilot": lambda **kwargs: resumable.list_session_files(provider="github_copilot", **kwargs),
    "cursor_agent": lambda **kwargs: resumable.list_session_files(provider="cursor_agent", **kwargs),
    "kiro": lambda **kwargs: resumable.list_session_files(provider="kiro", **kwargs),
}

_DEEPSEEK_HARNESS_NAMES = {"deepseek_harness"}


def list_native_sessions(provider: str, *, limit: int = 40, home_dir: str = "") -> List[Dict[str, Any]]:
    name = normalize_provider_id(provider)
    lister = _LISTERS.get(name)
    if not callable(lister):
        return []
    try:
        kwargs = {"limit": max(1, min(int(limit or 40), 80))}
        if name in _DEEPSEEK_HARNESS_NAMES and home_dir:
            kwargs["home_dir"] = str(home_dir)
        return list(lister(**kwargs))
    except Exception:
        return []


def fetch_native_history(*, provider: str, session_id: str, limit: int = 200, home_dir: str = "") -> Dict[str, Any]:
    name = normalize_provider_id(provider)
    sid = str(session_id or "").strip()
    if not sid:
        return {"ok": True, "messages": [], "note": "尚未绑定 native_session_id", "bound": False}
    fetcher = _FETCHERS.get(name)
    if fetcher is None:
        return {"ok": True, "messages": [], "note": f"无 {name} 历史适配器", "bound": True}
    try:
        kwargs = {"session_id": sid, "limit": max(1, min(int(limit or 200), 500))}
        if name in _DEEPSEEK_HARNESS_NAMES and home_dir:
            kwargs["home_dir"] = str(home_dir)
        result = fetcher(**kwargs)
    except Exception as exc:
        return {"ok": False, "messages": [], "error": str(exc), "bound": True, "note": "读取 CLI 历史失败"}
    payload = dict(result or {})
    payload.setdefault("ok", True)
    payload["bound"] = True
    payload["provider"] = name
    payload["session_id"] = sid
    return payload


def peek_native_history_file(*, provider: str, session_id: str, home_dir: str = "") -> Dict[str, Any]:
    name = normalize_provider_id(provider)
    sid = str(session_id or "").strip()
    if not sid:
        return {}
    lister = _LISTERS.get(name)
    if not callable(lister):
        return {}
    try:
        kwargs = {"session_id": sid, "limit": 1}
        if name in _DEEPSEEK_HARNESS_NAMES and home_dir:
            kwargs["home_dir"] = str(home_dir)
        rows = lister(**kwargs)
    except Exception:
        return {}
    return rows[0] if rows else {}
