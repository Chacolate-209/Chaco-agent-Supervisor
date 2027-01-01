"""Each conversation must pin a different CLI workspace folder."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.delegate_agent.agent_threads import ConversationAgentStore


class WorkspaceUniquenessTests(unittest.TestCase):
    def test_duplicate_workspace_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = ConversationAgentStore(root / "conversations")
            project = root / "project"

            first = store.set_conversation_workspace("conv-a", str(project))
            self.assertEqual(Path(first["workspace_dir"]).resolve(), project.resolve())

            with self.assertRaisesRegex(ValueError, "已被其他会话使用"):
                store.set_conversation_workspace("conv-b", str(project))
            self.assertEqual(store.get_conversation_workspace("conv-b"), "")

            # The same normalized folder through another spelling is still the same folder.
            alias = str(project / ".") + "/"
            with self.assertRaisesRegex(ValueError, "已被其他会话使用"):
                store.set_conversation_workspace("conv-b", alias)

    def test_same_conversation_may_reassign_and_clearing_frees_folder(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = ConversationAgentStore(root / "conversations")
            first = root / "first-project"
            second = root / "second-project"

            store.set_conversation_workspace("conv-a", str(first))
            store.set_conversation_workspace("conv-a", str(first))
            store.set_conversation_workspace("conv-b", str(second))

            with self.assertRaisesRegex(ValueError, "已被其他会话使用"):
                store.set_conversation_workspace("conv-a", str(second))

            store.clear_conversation_workspace("conv-a")
            store.set_conversation_workspace("conv-c", str(first))
            self.assertEqual(Path(store.get_conversation_workspace("conv-c")).resolve(), first.resolve())

    def test_clearing_workspace_makes_it_available_to_another_conversation(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = ConversationAgentStore(root / "conversations")
            shared = root / "project"

            store.set_conversation_workspace("conv-a", str(shared))
            with self.assertRaises(ValueError):
                store.set_conversation_workspace("conv-b", str(shared))
            store.clear_conversation_workspace("conv-a")
            store.set_conversation_workspace("conv-b", str(shared))
            self.assertEqual(store.get_conversation_workspace("conv-b"), str(shared.resolve()))

if __name__ == "__main__":
    unittest.main(verbosity=2)
