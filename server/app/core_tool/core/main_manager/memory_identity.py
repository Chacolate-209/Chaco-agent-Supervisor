from __future__ import annotations

import threading
import time

from server.app.prompt.chat_expression_config import (
    get_chat_expression_config,
    get_chat_expression_config_path,
)

SINGLE_USER_SESSION_ID = "single_user"
SHARED_CONVERSATION_ID = "single_user_main"
#: Display name of the permanent home conversation (pinned in the rail).
SHARED_CONVERSATION_TITLE = "主页会话"
SELF_SUBJECT = "用户"
DEFAULT_SELF_ALIASES = {
    "我",
    "本人",
    "用户",
    "当前用户",
    "自己",
    "自个",
    "使用者",
    "主人",
}
KNOWN_PUSH_CLIENT_TYPES = {
    "web",
    "mobile",
    "floating_window",
}

_SELF_ALIAS_CACHE_LOCK = threading.Lock()
_SELF_ALIAS_CACHE_SIGNATURE: tuple[bool, int, int] | None = None
_SELF_ALIAS_CACHE_VALUES: tuple[str, ...] = ()
_SELF_ALIAS_CACHE_KEYS: frozenset[str] = frozenset()
_SELF_ALIAS_CACHE_NEXT_CHECK = 0.0
_SELF_ALIAS_CACHE_TTL_SECONDS = 1.0


def get_memory_owner_session_id() -> str:
    return SINGLE_USER_SESSION_ID


def canonical_self_subject() -> str:
    return SELF_SUBJECT


def _identity_key(value: object) -> str:
    return "".join(str(value or "").strip().lower().split())


def get_self_aliases() -> list[str]:
    global _SELF_ALIAS_CACHE_SIGNATURE, _SELF_ALIAS_CACHE_VALUES
    global _SELF_ALIAS_CACHE_KEYS, _SELF_ALIAS_CACHE_NEXT_CHECK

    now = time.monotonic()
    if _SELF_ALIAS_CACHE_VALUES and now < _SELF_ALIAS_CACHE_NEXT_CHECK:
        return list(_SELF_ALIAS_CACHE_VALUES)

    config_path = get_chat_expression_config_path()
    try:
        stat = config_path.stat()
        signature = (True, int(stat.st_mtime_ns), int(stat.st_size))
    except OSError:
        signature = (False, 0, 0)

    with _SELF_ALIAS_CACHE_LOCK:
        if _SELF_ALIAS_CACHE_SIGNATURE == signature and _SELF_ALIAS_CACHE_VALUES:
            _SELF_ALIAS_CACHE_NEXT_CHECK = now + _SELF_ALIAS_CACHE_TTL_SECONDS
            return list(_SELF_ALIAS_CACHE_VALUES)

    aliases = list(DEFAULT_SELF_ALIASES)
    try:
        config = get_chat_expression_config()
        profile = config.get("user_profile") if isinstance(config.get("user_profile"), dict) else {}
        display_name = str(profile.get("display_name") or "").strip()
        if display_name:
            aliases.append(display_name)
        configured_aliases = profile.get("self_aliases")
        if isinstance(configured_aliases, str):
            aliases.extend(
                item.strip()
                for item in configured_aliases.replace("，", ",")
                .replace("；", ",")
                .replace(";", ",")
                .replace("\n", ",")
                .split(",")
            )
        elif isinstance(configured_aliases, (list, tuple, set)):
            aliases.extend(str(item or "").strip() for item in configured_aliases)
    except Exception:
        pass

    normalized: list[str] = []
    seen: set[str] = set()
    for alias in aliases:
        text = str(alias or "").strip()
        key = _identity_key(text)
        if not text or not key or key in seen:
            continue
        seen.add(key)
        normalized.append(text)
    with _SELF_ALIAS_CACHE_LOCK:
        _SELF_ALIAS_CACHE_SIGNATURE = signature
        _SELF_ALIAS_CACHE_VALUES = tuple(normalized)
        _SELF_ALIAS_CACHE_KEYS = frozenset(_identity_key(alias) for alias in normalized)
        _SELF_ALIAS_CACHE_NEXT_CHECK = now + _SELF_ALIAS_CACHE_TTL_SECONDS
    return list(normalized)


def invalidate_self_alias_cache() -> None:
    global _SELF_ALIAS_CACHE_SIGNATURE, _SELF_ALIAS_CACHE_VALUES
    global _SELF_ALIAS_CACHE_KEYS, _SELF_ALIAS_CACHE_NEXT_CHECK
    with _SELF_ALIAS_CACHE_LOCK:
        _SELF_ALIAS_CACHE_SIGNATURE = None
        _SELF_ALIAS_CACHE_VALUES = ()
        _SELF_ALIAS_CACHE_KEYS = frozenset()
        _SELF_ALIAS_CACHE_NEXT_CHECK = 0.0


def is_self_reference(value: object) -> bool:
    key = _identity_key(value)
    if not key:
        return False
    get_self_aliases()
    return key in _SELF_ALIAS_CACHE_KEYS


def normalize_self_reference(value: object) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    return SELF_SUBJECT if is_self_reference(text) else text


def get_shared_conversation_id() -> str:
    return SHARED_CONVERSATION_ID


def is_push_cache_key(value: object) -> bool:
    text = str(value or "").strip()
    if not text or "_" not in text:
        return False
    client_type = text.rsplit("_", 1)[0].strip().lower()
    return client_type in KNOWN_PUSH_CLIENT_TYPES


def normalize_conversation_id(value: object) -> str:
    text = str(value or "").strip()
    if not text or is_push_cache_key(text):
        return SHARED_CONVERSATION_ID
    return text


def get_client_type_from_push_key(push_key: object) -> str | None:
    text = str(push_key or "").strip()
    if not is_push_cache_key(text):
        return None
    client_type = text.rsplit("_", 1)[0].strip()
    return client_type or None
