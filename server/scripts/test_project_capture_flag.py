from __future__ import annotations

import sys
import tempfile
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.core.main_manager.session_entity_extractor import WorkingMemoryManager
from server.app.core_tool.delegate_agent.agent_threads import (
    ConversationAgentStore,
    conversation_agent_store,
)


def _run_checks(store: ConversationAgentStore, folder: str) -> None:
    # Legacy conversations without the setting stay enabled so existing project
    # graphs are not silently frozen.  The extractor's explicit getter still
    # treats them as ordinary chat.
    assert store.get_project_capture("legacy") is True
    assert store.get_project_capture_explicit("legacy") is False
    assert WorkingMemoryManager._project_capture_enabled("legacy") is False

    store.set_project_capture("conv-a", False)
    assert store.get_project_capture("conv-a") is False
    assert store.get_project_capture_explicit("conv-a") is False

    store.set_project_capture("conv-a", True)
    assert store.get_project_capture("conv-a") is True
    assert store.get_project_capture_explicit("conv-a") is True
    assert WorkingMemoryManager._project_capture_enabled("conv-a") is True

    # Workspace updates must preserve the flag (same conversation.json).
    store.set_conversation_workspace("conv-a", str(Path(folder) / "workspace"))
    assert store.get_project_capture("conv-a") is True


def main() -> None:
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder) / "conversations"
        store = ConversationAgentStore(root)
        original_root = conversation_agent_store.root
        conversation_agent_store.root = root
        try:
            _run_checks(store, folder)
        finally:
            conversation_agent_store.root = original_root

    print("project capture flag tests passed")


if __name__ == "__main__":
    main()
