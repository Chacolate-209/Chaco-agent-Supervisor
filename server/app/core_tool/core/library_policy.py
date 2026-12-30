"""Conversation-scoped permissions for the supervisor's file library."""

from __future__ import annotations

from server.app.core_tool.core.main_manager.memory_identity import get_shared_conversation_id


def is_library_manager_conversation(conversation_id: object) -> bool:
    """Only the permanent home conversation may manage the Chaco file library."""
    return str(conversation_id or "").strip() == get_shared_conversation_id()

