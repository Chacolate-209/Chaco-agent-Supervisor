#!/usr/bin/env python3
"""Service-level checks for multiple same-provider agent instances."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.delegate_agent.agent_threads import (
    MAX_CONCURRENT_CLI_PER_PROVIDER,
    CliProviderConcurrencyLimitError,
    ConversationAgentStore,
)
from server.app.core_tool.delegate_agent.service import DelegateAgentService
from server.app.core_tool.delegate_agent.task_packages import StableTaskPackageStore


def _open_disk(store: StableTaskPackageStore, workspace: Path, conversation_id: str, query: str):
    return store.open_turn(
        workspace_dir=workspace,
        conversation_id=conversation_id,
        query=query,
        contract={"title": query, "user_goal": query},
    )


def _finish(store: StableTaskPackageStore, disk: dict) -> None:
    store.finalize_turn(
        package_dir=disk["task_dir"],
        turn_id=disk["turn_id"],
        status="completed",
    )


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="chaco-multi-agent-") as raw:
        root = Path(raw)
        workspace = root / "workspace"
        packages = StableTaskPackageStore()
        conversations = ConversationAgentStore(root / "conversations")
        service = DelegateAgentService()
        digest_result = service._with_execution_digest(
            {"success": True, "message": "已完成", "result": {"report": {"completion_status": "completed"}}},
            selection_meta={"executor": "cli", "selected_target": "codex", "selection_reason": "匹配代码与验证能力"},
            bind={"agent_slot_id": "codex.1"},
        )
        digest = digest_result["result"]["execution_digest"]
        assert digest["dispatch"]["selected_target"] == "codex"
        assert digest["outcome"]["success"] is True

        with patch("server.app.core_tool.delegate_agent.service.conversation_agent_store", conversations):
            first_disk = _open_disk(packages, workspace, "supervisor-a", "first package")
            first = service._open_thread_and_package(
                conversation_id="supervisor-a",
                task_id=first_disk["turn_id"],
                executor="cli",
                target="codex",
                confirmed_pkg={"title": "first package", "user_goal": "first package"},
                disk_package=first_disk,
                selection_meta={"executor": "cli", "selected_target": "codex"},
            )
            _finish(packages, first_disk)
            conversations.update_thread_status(
                "supervisor-a", first["agent_slot_id"], "completed"
            )

            second_disk = _open_disk(packages, workspace, "supervisor-a", "second package")
            second = service._open_thread_and_package(
                conversation_id="supervisor-a",
                task_id=second_disk["turn_id"],
                executor="cli",
                target="codex",
                confirmed_pkg={"title": "second package", "user_goal": "second package"},
                disk_package=second_disk,
                selection_meta={"executor": "cli", "selected_target": "codex"},
            )
            _finish(packages, second_disk)
            conversations.update_thread_status(
                "supervisor-a", second["agent_slot_id"], "completed"
            )

            assert first["agent_slot_id"] != second["agent_slot_id"]
            assert first["thread"]["thread_id"] != second["thread"]["thread_id"]

            continued_disk = packages.open_turn(
                workspace_dir=workspace,
                conversation_id="supervisor-a",
                package_id=first_disk["package_id"],
                query="continue first package",
                contract={},
                reference_turn_id=first_disk["turn_id"],
                reference_score=0.9,
            )
            continued_disk["reference_turn_id"] = first_disk["turn_id"]
            continued = service._open_thread_and_package(
                conversation_id="supervisor-a",
                task_id=continued_disk["turn_id"],
                executor="cli",
                target="codex",
                confirmed_pkg={"title": "first package", "user_goal": "first package"},
                disk_package=continued_disk,
                selection_meta={"executor": "cli", "selected_target": "codex"},
            )
            assert continued["agent_slot_id"] == first["agent_slot_id"]
            assert continued["thread"]["thread_id"] == first["thread"]["thread_id"]
            _finish(packages, continued_disk)
            conversations.update_thread_status(
                "supervisor-a", continued["agent_slot_id"], "completed"
            )

            switched_disk = packages.open_turn(
                workspace_dir=workspace,
                conversation_id="supervisor-a",
                package_id=first_disk["package_id"],
                query="have claude review the same package",
                contract={},
            )
            switched = service._open_thread_and_package(
                conversation_id="supervisor-a",
                task_id=switched_disk["turn_id"],
                executor="cli",
                target="claude",
                confirmed_pkg={"title": "first package", "user_goal": "first package"},
                disk_package=switched_disk,
                selection_meta={"executor": "cli", "selected_target": "claude"},
            )
            assert switched["provider_name"] == "claude"
            assert switched["agent_slot_id"] != first["agent_slot_id"]
            _finish(packages, switched_disk)
            conversations.update_thread_status(
                "supervisor-a", switched["agent_slot_id"], "completed"
            )

            other_disk = _open_disk(packages, workspace, "supervisor-b", "other chat")
            other = service._open_thread_and_package(
                conversation_id="supervisor-b",
                task_id=other_disk["turn_id"],
                executor="cli",
                target="codex",
                confirmed_pkg={"title": "other chat", "user_goal": "other chat"},
                disk_package=other_disk,
                selection_meta={"executor": "cli", "selected_target": "codex"},
            )
            assert other["thread"]["conversation_id"] == "supervisor-b"
            assert other["thread"]["thread_id"] not in {
                first["thread"]["thread_id"],
                second["thread"]["thread_id"],
            }

        # The limit is scoped by (supervisor conversation, provider), and it
        # applies equally to new instances and old-package continuations.
        waiting = conversations.create_cli_thread_instance(
            conversation_id="limit-chat",
            provider_name="codex",
        )
        running = [
            conversations.create_cli_thread_instance(
                conversation_id="limit-chat",
                provider_name="codex",
                max_concurrent=MAX_CONCURRENT_CLI_PER_PROVIDER,
                initial_status="running",
            )
            for _ in range(MAX_CONCURRENT_CLI_PER_PROVIDER)
        ]
        try:
            conversations.create_cli_thread_instance(
                conversation_id="limit-chat",
                provider_name="codex",
                max_concurrent=MAX_CONCURRENT_CLI_PER_PROVIDER,
                initial_status="running",
            )
            raise AssertionError("fourth concurrent Codex instance must be rejected")
        except CliProviderConcurrencyLimitError:
            pass
        try:
            conversations.reserve_cli_thread(
                "limit-chat",
                waiting["agent_slot_id"],
            )
            raise AssertionError("continuation must share the same concurrency cap")
        except CliProviderConcurrencyLimitError:
            pass

        # Other providers and other supervisor conversations have independent lanes.
        claude = conversations.create_cli_thread_instance(
            conversation_id="limit-chat",
            provider_name="claude",
            max_concurrent=MAX_CONCURRENT_CLI_PER_PROVIDER,
            initial_status="running",
        )
        other_chat = conversations.create_cli_thread_instance(
            conversation_id="limit-chat-2",
            provider_name="codex",
            max_concurrent=MAX_CONCURRENT_CLI_PER_PROVIDER,
            initial_status="running",
        )
        assert claude["status"] == "running"
        assert other_chat["status"] == "running"

        conversations.update_thread_status(
            "limit-chat", running[0]["agent_slot_id"], "completed"
        )
        resumed = conversations.reserve_cli_thread(
            "limit-chat",
            waiting["agent_slot_id"],
        )
        assert resumed["status"] == "running"

    print("multi agent instance tests passed")


if __name__ == "__main__":
    main()
