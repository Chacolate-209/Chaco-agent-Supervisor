from __future__ import annotations

from typing import Any, Dict, List, Optional

from server.app.data_context import DataManager
from .agent import KnowledgeAgent

knowledge_agent_service = KnowledgeAgent()


def run_sync(
    query: str = "",
    *,
    task_input: Optional[Dict[str, Any]] = None,
    data_manager: Optional[DataManager] = None,
    session_id: Optional[str] = None,
    conversation_id: Optional[str] = None,
    intent_hint: Optional[str] = None,
) -> Dict[str, Any]:
    return knowledge_agent_service.run_sync(
        query,
        task_input=task_input,
        data_manager=data_manager,
        session_id=session_id,
        conversation_id=conversation_id,
        intent_hint=intent_hint,
    )


def run_text(
    query: str,
    *,
    top_k: int = 8,
    intent_hint: Optional[str] = None,
    query_hint: Optional[str] = None,
    session_id: Optional[str] = None,
    conversation_id: Optional[str] = None,
) -> Dict[str, Any]:
    return knowledge_agent_service.run_text_only(
        query,
        top_k=top_k,
        intent_hint=intent_hint,
        query_hint=query_hint,
        session_id=session_id,
        conversation_id=conversation_id,
    )
