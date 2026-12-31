from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Optional

from server.app.core_tool.core.global_params import DATA_PATH
from server.app.core_tool.agent_workbench._defaults import WorkbenchDefaults
from server.app.core_tool.agent_workbench._avatars import AvatarMixin
from server.app.core_tool.agent_workbench._profiles import ProfileMixin
from server.app.core_tool.agent_workbench._workspace import WorkspaceMixin
from server.app.core_tool.agent_workbench._runs import RunMixin
from server.app.core_tool.agent_workbench._util import UtilMixin
from server.app.core_tool.agent_workbench._core import CoreMixin
from server.app.core_tool.agent_workbench._cli import CliMixin
from server.app.core_tool.agent_workbench._base import BaseMixin
from server.app.core_tool.agent_workbench._schedule import RoleScheduleMixin

logger = logging.getLogger("AgentWorkbenchService")


class AgentWorkbenchService(
    WorkbenchDefaults,
    AvatarMixin,
    ProfileMixin,
    WorkspaceMixin,
    RunMixin,
    UtilMixin,
    CoreMixin,
    CliMixin,
    BaseMixin,
    RoleScheduleMixin,
):
    """Workbench orchestration service (split into focused mixins)."""

    def __init__(self) -> None:
        self.data_root = Path(DATA_PATH).resolve()
        self.agents_file = self.data_root / "agents.json"
        self.run_root = self.data_root / "agent_workbench" / "runs"
        # Role conversations outlive a particular CLI provider or native session.
        self.conversation_file = self.data_root / "agent_workbench" / "conversations.json"
        self.avatar_root = self.data_root / "agent_workbench" / "avatars"
        self.builtin_avatar_root = self.avatar_root / "builtin"
        self.upload_avatar_root = self.avatar_root / "uploads"
        self._lock = threading.Lock()
        self._base_lock = threading.Lock()
        self._base_worker = None
        self._role_run_locks: dict[str, threading.Lock] = {}
        self._role_run_locks_guard = threading.Lock()
        self._inbox_cleanup_stop = threading.Event()
        self._inbox_cleanup_thread: Optional[threading.Thread] = None
        self._inbox_cleanup_interval_seconds = float(self.DEFAULT_INBOX_CLEANUP_INTERVAL_SECONDS)
        try:
            self._recover_interrupted_runs()
        except Exception:
            logger.exception("failed to recover interrupted workbench runs")


agent_workbench_service = AgentWorkbenchService()
