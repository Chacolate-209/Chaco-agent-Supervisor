from __future__ import annotations
from typing import Any, Dict, Optional

from server.app.core_tool.core.execution_lanes import run_local_toolkit_call

from .api import run_task_sync


class AgentToolkitService:
    """Sync/async service wrapper for project integration."""

    def run_sync(
        self,
        task: str,
        context: Optional[Dict[str, Any]] = None,
        task_input: Optional[Dict[str, Any]] = None,
        data_manager: Optional[Any] = None,
        llm: Optional[Any] = None,
    ) -> Dict[str, Any]:
        return run_task_sync(
            task,
            task_input=task_input,
            context=context,
            data_manager=data_manager,
            llm=llm,
        )

    async def run_async(
        self,
        task: str,
        context: Optional[Dict[str, Any]] = None,
        task_input: Optional[Dict[str, Any]] = None,
        data_manager: Optional[Any] = None,
        llm: Optional[Any] = None,
    ) -> Dict[str, Any]:
        return await run_local_toolkit_call(
            self.run_sync,
            task=task,
            context=context,
            task_input=task_input,
            data_manager=data_manager,
            llm=llm,
        )


agent_toolkit_service = AgentToolkitService()
