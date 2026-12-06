"""Regression test for task-package/index status consistency."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.delegate_agent.agent_threads import (
    ConversationAgentStore,
    _workspace_snapshot,
)


def main() -> None:
    # An omitted workspace must mean "no workspace".  Treating Path("") as
    # the current directory causes an accidental full-repository scan.
    assert _workspace_snapshot("") == {}
    with tempfile.TemporaryDirectory(prefix="chaco-agent-thread-") as temp_dir:
        store = ConversationAgentStore(Path(temp_dir))
        thread, _ = store.get_or_create_thread(
            conversation_id="conv-test",
            agent_slot_id="cli.codex",
            kind="cli",
            provider_name="codex",
        )
        store.create_task_package_record(
            conversation_id="conv-test",
            task_id="task-test",
            agent_slot_id="cli.codex",
            thread_id=str(thread["thread_id"]),
            confirmed_task_package={"title": "status check", "user_goal": "status check"},
        )
        before = store.list_task_packages("conv-test")
        assert before[0]["status"] == "running", before

        store.finalize_task_package(
            conversation_id="conv-test",
            task_id="task-test",
            status="completed",
        )
        after = store.list_task_packages("conv-test")
        assert after[0]["status"] == "completed", after

        index_text = (Path(temp_dir) / "conv-test" / "task_packages" / "index.jsonl").read_text(
            encoding="utf-8"
        )
        assert '"status": "completed"' in index_text, index_text
        print("test_agent_thread_task_status: ALL PASS")


if __name__ == "__main__":
    main()
