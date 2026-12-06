"""Agent main loop extracted from LLMAgent.

LLM → tool_calls → tool_results → next round → until stop.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Union, TYPE_CHECKING

from server.app.core_tool.agent_toolkit.common.logger import get_logger
from server.app.core_tool.agent_toolkit.common.types import Message

if TYPE_CHECKING:
    from server.app.core_tool.agent_toolkit.agent.llm_agent import LLMAgent

logger = get_logger(__name__)


class AgentLoop:
    """Pure control-flow wrapper around the agent's step() + run_loop()."""

    def __init__(self, agent: "LLMAgent") -> None:
        self.agent = agent

    # ------------------------------------------------------------------ #
    #  Step (one iteration)                                              #
    # ------------------------------------------------------------------ #

    async def step(self, messages: List[Message]) -> List[Message]:
        """Delegate to LLMAgent.step() — kept on agent for now."""
        return await self.agent._step_impl(messages)

    # ------------------------------------------------------------------ #
    #  Main loop                                                         #
    # ------------------------------------------------------------------ #

    async def run(
        self,
        *,
        query: str,
        task_id: Optional[str] = None,
        resume: bool = False,
        rollback_to: Optional[Union[str, int]] = None,
        include_messages: bool = False,
    ) -> Dict[str, Any]:
        """Delegate to LLMAgent.run_loop() — kept on agent for now."""
        return await self.agent._run_loop_impl(
            query=query,
            task_id=task_id,
            resume=resume,
            rollback_to=rollback_to,
            include_messages=include_messages,
        )
