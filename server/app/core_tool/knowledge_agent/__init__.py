"""Knowledge retrieval agent (black-box)."""

from .agent import KnowledgeAgent

knowledge_agent_service = KnowledgeAgent()

__all__ = ["KnowledgeAgent", "knowledge_agent_service"]
