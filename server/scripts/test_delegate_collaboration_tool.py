"""Regression test for collaboration-tool registration and model guidance."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.agent_toolkit.tools.collaboration_tool import CollaborationTool
from server.app.core_tool.agent_toolkit.tools.cli_tools import CLITools
from server.app.core_tool.agent_toolkit.tools.tool_manager import ToolManager
from server.app.core_tool.delegate_agent.service import DelegateAgentService
from server.app.core_tool.delegate_agent.toolkit_runner import build_toolkit_runtime_context


async def main() -> None:
    with patch(
        "server.app.core_tool.agent_toolkit.api.get_enabled_non_core_tool_keys",
        return_value=["knowledge_search---search"],
    ):
        role_runtime = build_toolkit_runtime_context(
            base_context={
                "caller_profile": "workbench_role",
                "execution_strategy": "collaborative",
                "collaboration_enabled": True,
                "allowed_tool_keys": ["file_system---read_file"],
            }
        )
        assert "knowledge_search---search" not in role_runtime["allowed_tool_keys"], role_runtime
        assert "collaboration---*" in role_runtime["allowed_tool_keys"], role_runtime

    guarded_shell = CLITools(
        SimpleNamespace(output_dir=str(REPO_ROOT), tools=SimpleNamespace()),
        enable_shell_tool=True,
        forbid_agent_cli_shell=True,
    )
    blocked_shell = json.loads(
        await guarded_shell.call_tool(
            "shell",
            tool_name="execute_single",
            tool_args={"command": "codex exec --help", "work_dir": "."},
        )
    )
    assert blocked_shell.get("exit_code") == 2, blocked_shell
    assert "collaboration---delegate_cli" in blocked_shell.get("stderr", ""), blocked_shell
    assert guarded_shell._starts_agent_cli_segment("git status") is False
    assert guarded_shell._starts_agent_cli_segment("npm run codex") is False
    assert guarded_shell._starts_agent_cli_segment("git status; claude -p test") is True

    collaboration = CollaborationTool(
        SimpleNamespace(output_dir="", tools=SimpleNamespace()),
        runtime_context={
            "execution_strategy": "collaborative",
            "preferred_cli": "codex",
            "collaboration_tool_timeout_sec": 360,
            "collaboration_provider_roles": {
                "codex": ["主力执行", "深度推理"],
                "claude": ["简单任务", "快速"],
            },
            "collaboration_max_concurrent_per_provider": 3,
        },
    )
    assert collaboration.tool_call_timeout_seconds == 360
    manager = ToolManager(
        enable_cli_tools=False,
        enable_file_tools=False,
        allowed_tool_keys=["collaboration---*"],
        enforce_non_core_tool_permissions=True,
        extra_tools=[collaboration],
    )
    await manager.connect()
    try:
        tool_keys = set(manager._tool_index)
        assert {
            "collaboration---survey_capabilities",
            "collaboration---delegate_cli",
            "collaboration---get_result",
        } <= tool_keys, tool_keys

        prompt = "\n".join(
            section.content for section in manager.collect_tool_prompt_sections()
        )
        assert "local file/material operator" in prompt
        assert "Delegate every substantive creation" in prompt
        assert "Never hand off the whole task" not in prompt
        assert "explicitly requested `codex`" in prompt
        assert "never launch an agent CLI through shell---execute_single or coding_cli" in prompt
        assert "at most 3 tasks from the same CLI provider" in prompt
        assert "claude=[简单任务, 快速]" in prompt
        assert "Never infer strength from the CLI brand" in prompt

        scoped_collaboration = CollaborationTool(
            SimpleNamespace(output_dir="", tools=SimpleNamespace()),
            runtime_context={
                "execution_strategy": "collaborative",
                "collaboration_allowed_providers": ["codex", "claude"],
                "conversation_id": "survey-test",
            },
        )
        blocked_before_survey = json.loads(
            await scoped_collaboration.call_tool(
                "collaboration",
                tool_name="delegate_cli",
                tool_args={
                    "objective": "inspect the design",
                    "acceptance": "return concrete findings",
                    "delegation_reason": "compare provider fit",
                    "provider": "codex",
                },
            )
        )
        assert blocked_before_survey.get("error") == "capability_survey_required", blocked_before_survey
        with patch(
            "server.app.core_tool.delegate_agent.config.DelegateAgentConfigStore.load",
            return_value={"providers": {"codex": {"enabled": True}, "claude": {"enabled": True}}},
        ), patch(
            "server.app.core_tool.delegate_agent.consultation.run_consultation",
            return_value={
                "success": True,
                "message": "survey complete",
                "result": {"participants": ["codex", "claude"], "synthesis": "codex handles implementation"},
            },
        ):
            survey = json.loads(
                await scoped_collaboration.call_tool(
                    "collaboration",
                    tool_name="survey_capabilities",
                    tool_args={"task": "inspect the design"},
                )
            )
        assert survey.get("success") is True, survey

        with patch(
            "server.app.core_tool.delegate_agent.service.delegate_agent_service.run_cli_subtask_sync",
            return_value={"success": True, "message": "ok"},
        ) as delegated:
            payload = json.loads(
                await collaboration.call_tool(
                    "collaboration",
                    tool_name="delegate_cli",
                    tool_args={
                        "objective": "read-only check",
                        "acceptance": "return the heading",
                        "delegation_reason": "explicit provider integration test",
                        "provider": "claude",
                        "package_id": "pkg-existing-codex-task",
                    },
                )
            )
        assert payload.get("provider") == "codex", payload
        assert payload.get("package_id") == "pkg-existing-codex-task", payload
        assert delegated.call_args.kwargs.get("provider") == "codex", delegated.call_args
        assert delegated.call_args.kwargs.get("package_id") == "pkg-existing-codex-task", delegated.call_args

        service = DelegateAgentService()
        captured = {}

        def fake_run_single_sync(**kwargs):
            captured.update(kwargs)
            return {"success": True, "message": "ok"}

        service._run_single_sync = fake_run_single_sync  # type: ignore[method-assign]
        service.run_cli_subtask_sync(
            objective="Use Codex CLI to read README.md",
            acceptance="return the heading",
            delegation_reason="external CLI verification",
            provider="codex",
            package_id="pkg-existing-codex-task",
            parent_context={"conversation_id": "conv-collaboration-test"},
        )
        assert "already running as the selected `codex` CLI agent" in captured["task"], captured
        assert "Do not launch codex, claude, opencode, agy" in captured["task"], captured
        assert "do not invoke any agent CLI recursively" in captured["context"]["confirmed_task_package"]["constraints"][1], captured
        assert captured["context"]["conversation_id"] == "conv-collaboration-test", captured
        assert captured["task_input"]["meta"]["conversation_id"] == "conv-collaboration-test", captured
        assert captured["request"]["package_id"] == "pkg-existing-codex-task", captured

        captured_run = {}

        def fake_run(**kwargs):
            captured_run.update(kwargs)
            return {"success": True, "message": "ok"}

        service._run_single_sync = fake_run  # type: ignore[method-assign]
        with patch.object(
            service.config_store,
            "load",
            return_value={"providers": {"codex": {"enabled": True, "timeoutSec": 300}}},
        ):
            service.run_sync(
                task="ask codex to inspect a file",
                task_input={"query": "ask codex to inspect a file"},
                request={"execution_strategy": "collaborative", "target": "codex"},
            )
        assert captured_run["context"]["collaboration_tool_timeout_sec"] == 360, captured_run
        print("test_delegate_collaboration_tool: ALL PASS")
    finally:
        await manager.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
