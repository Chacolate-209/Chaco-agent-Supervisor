"""Small shared state between the main-system UI and the floating panel.

The host panel needs the workspace of the conversation the user is currently
looking at.  The chat UI reports switches here; the panel snapshot reads it.
"""

from __future__ import annotations

import threading

_lock = threading.Lock()
_active_conversation_id = ""


def set_active_conversation(conversation_id: str) -> str:
    global _active_conversation_id
    value = str(conversation_id or "").strip()
    with _lock:
        _active_conversation_id = value
    return value


def get_active_conversation() -> str:
    with _lock:
        return _active_conversation_id
