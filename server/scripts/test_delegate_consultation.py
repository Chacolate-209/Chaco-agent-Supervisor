"""Regression tests for project-scoped persistent CLI consultations."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.core.task_io import build_task_in
from server.app.core_tool.core.task_processor import TaskProcessor
from server.app.core_tool.delegate_agent.agent_threads import ConversationAgentStore
from server.app.core_tool.delegate_agent.consultation import (
    run_consultation,
)
from server.app.core_tool.delegate_agent.service import DelegateAgentService
from server.app.core_tool.delegate_agent.task_packages import StableTaskPackageStore


PROVIDERS = {
    "codex": {
        "enabled": True,
        "timeoutSec": 300,
        "sessionStrategy": "native_resume",
        "roleTags": ["主力执行", "深度推理"],
    },
    "claude": {
        "enabled": True,
        "timeoutSec": 300,
        "sessionStrategy": "native_resume",
        "roleTags": ["简单任务", "快速"],
    },
}

PROMPTS = []
SESSION_STATES = []


def _fake_status():
    return {
        "codex": {"detected": True, "binary_available": True},
        "claude": {"detected": True, "binary_available": True},
    }


def _fake_run_local_external(*, target, prompt, providers, session_state, **_kwargs):
    assert target == "codex"
    assert "chaco-capability-consultant" in prompt
    assert "CAPABILITIES.json" in prompt
    assert providers[target].get("consultationMode") is True
    assert "--sandbox read-only" in providers[target].get("commandTemplate", "")
    PROMPTS.append(prompt)
    SESSION_STATES.append(dict(session_state))
    conversation_id = str(session_state.get("conversation_id") or "")
    session_id = f"native-consultant-{conversation_id.rsplit(':', 1)[-1]}"
    return target, {
        "success": True,
        "message": "建议由 Codex 完成实现，并由主管验收。",
        "result": {
            "usage": {"input_tokens": 10, "output_tokens": 5},
            "session_id": session_id,
        },
    }


def main() -> None:
    # Consultation runs through one configured shared consultant; there is no
    # multi-provider panel anymore, so a single provider is a valid setup.
    processor = TaskProcessor()
    prepared = processor._prepare_task_plan_for_execution(
        {
            "tool": "delegate_agent",
            "operation": "consult",
            "after_consult": "prepare_execution",
            "reason": "user_explicit",
            "query": "compare safe approaches",
            "confirmed_task_package": {"user_goal": "compare safe approaches", "open_questions": []},
        },
        "咨询当前有哪些智能体适合这个任务",
        apply_guardrails=False,
    )
    assert prepared.get("operation") == "consult", prepared
    bid_plan = processor._prepare_task_plan_for_execution(
        {
            "tool": "delegate_agent",
            "operation": "consult",
            "query": "compare two execution plans",
        },
        "比较两个方案",
        apply_guardrails=False,
    )
    assert bid_plan.get("params", {}).get("bid") is True, bid_plan
    # Kind and provider belong to the scheduler, not to the supervisor envelope.
    assert "consult_kind" not in prepared, prepared
    assert "reason" not in prepared, prepared

    # Project consultation and audit both retain their own separate sessions.
    from server.app.core_tool.delegate_agent.consultation import _consultation_config

    consult_cfg = _consultation_config("codex", {"sessionStrategy": "native_resume"})
    audit_cfg = _consultation_config("codex", {"sessionStrategy": "native_resume"}, ephemeral=False)
    assert consult_cfg.get("ephemeralSession") is False
    assert audit_cfg.get("ephemeralSession") is False
    assert "--ephemeral" not in consult_cfg.get("commandTemplate", "")
    assert "--ephemeral" not in audit_cfg.get("commandTemplate", "")
    claude_consult_cfg = _consultation_config("claude", {"sessionStrategy": "native_resume"})
    assert "--permission-mode plan" in claude_consult_cfg.get("commandTemplate", "")
    assert "--permission-mode plan" in claude_consult_cfg.get("resumeCommandTemplate", "")

    with tempfile.TemporaryDirectory() as temp_dir:
        root = Path(temp_dir)
        thread_store = ConversationAgentStore(root / "conversations")
        with (
            patch("server.app.core_tool.delegate_agent.consultation.cli_run_event_store.root", root / "cli-runs"),
            patch("server.app.core_tool.delegate_agent.consultation.detect_cli_installs", _fake_status),
            patch("server.app.core_tool.delegate_agent.consultation.run_local_external", _fake_run_local_external),
            patch("server.app.core_tool.delegate_agent.consultation.build_provider_skill_profiles", return_value=[]),
            patch("server.app.core_tool.delegate_agent.consultation.token_usage_manager.record_result"),
            patch("server.app.core_tool.delegate_agent.consultation.conversation_agent_store", thread_store),
        ):
            first = run_consultation(
                task="这个迁移任务适合交给谁",
                request={"consult_kind": "capability_map", "reason": "user_explicit"},
                context={"conversation_id": "supervisor-a"},
                providers=PROVIDERS,
                confirmed_task_package={"user_goal": "safe migration"},
            )
            second = run_consultation(
                task="这个项目还需要补哪些输入",
                request={"consult_kind": "advice", "reason": "follow_up"},
                context={"conversation_id": "supervisor-a"},
                providers=PROVIDERS,
                confirmed_task_package={"user_goal": "safe migration"},
            )
            third = run_consultation(
                task="文档整理任务适合交给谁",
                request={"consult_kind": "capability_map", "reason": "user_explicit"},
                context={"conversation_id": "supervisor-b"},
                providers=PROVIDERS,
                confirmed_task_package={"user_goal": "organize documents"},
            )
        first_payload = first.get("result") or {}
        second_payload = second.get("result") or {}
        third_payload = third.get("result") or {}
        assert first.get("success") is True, first
        assert second.get("success") is True, second
        assert third.get("success") is True, third
        assert first_payload.get("session_policy") == "project_provider_persistent_consultation"
        assert second_payload.get("session_policy") == "project_provider_persistent_consultation"
        assert first_payload.get("consultant_thread_id") == second_payload.get("consultant_thread_id")
        assert first_payload.get("consultant_thread_id") != third_payload.get("consultant_thread_id")
        assert first_payload.get("source_conversation_id") == "supervisor-a"
        assert second_payload.get("source_conversation_id") == "supervisor-a"
        assert third_payload.get("source_conversation_id") == "supervisor-b"
        assert first_payload.get("consultant_created") is True
        assert second_payload.get("consultant_created") is False
        assert third_payload.get("consultant_created") is True
        assert second_payload.get("native_session_reused") is True
        from server.app.core_tool.delegate_agent.cli_events import cli_run_event_store

        with patch.object(cli_run_event_store, "root", root / "cli-runs"):
            run_id = second_payload["consultation_id"]
            assert thread_store.get_thread("supervisor-a", "consultant.codex")["cli_run_id"] == run_id
            assert cli_run_event_store.metadata(run_id)["metadata"]["conversation_id"] == "supervisor-a"
            assert cli_run_event_store.read(run_id)[-1]["status"] == "completed"
        assert first_payload.get("consult_kind") == "capability_map"
        assert second_payload.get("consult_kind") == "advice"
        assert third_payload.get("consult_kind") == "capability_map"
        assert "文档整理任务适合交给谁" in PROMPTS[2], PROMPTS[2]
        assert thread_store.get_thread("supervisor-a", "consultant.codex") is not None
        assert thread_store.get_thread("supervisor-b", "consultant.codex") is not None
        assert thread_store.list_scheduled_agents("supervisor-a") == []
        assert len(thread_store.list_scheduled_agents("supervisor-a", include_internal=True)) == 1

        package_store = StableTaskPackageStore()
        disk = package_store.open_turn(
            workspace_dir=root / "workspace",
            conversation_id="supervisor-a",
            query="execute",
            contract={"title": "execute", "user_goal": "execute"},
        )
        service = DelegateAgentService()
        with patch("server.app.core_tool.delegate_agent.service.conversation_agent_store", thread_store):
            execute_bind = service._open_thread_and_package(
                conversation_id="supervisor-a",
                task_id=disk["turn_id"],
                executor="cli",
                target="codex",
                confirmed_pkg={"title": "execute", "user_goal": "execute"},
                disk_package=disk,
                selection_meta={"selected_target": "codex", "executor": "cli"},
            )
        execute_thread_id = str(execute_bind.get("thread", {}).get("thread_id") or "")
        assert execute_thread_id and execute_thread_id != first_payload.get("consultant_thread_id")
        assert str(execute_bind.get("agent_slot_id") or "").startswith("cli.codex.")

    service = DelegateAgentService()
    service.config_store = type(
        "Store",
        (),
        {"load": lambda self: {"providers": PROVIDERS, "policy": {"schedulableProviders": ["codex"]}}},
    )()
    packet = build_task_in(route="delegate_agent", query="consult routing", block_consumption="none")
    with patch(
        "server.app.core_tool.delegate_agent.service.run_consultation",
        return_value={"success": True, "message": "consulted"},
    ) as consultation:
        routed = service.run_sync(
            task="consult routing",
            task_input=packet,
            request={"operation": "consult", "reason": "user_explicit", "agent": "codex"},
            context={"conversation_id": "supervisor-a"},
        )
    assert routed.get("message") == "consulted"
    assert consultation.call_count == 1
    assert consultation.call_args.kwargs["context"]["consultant_provider"] == "codex"
    print("delegate consultation tests passed")


if __name__ == "__main__":
    main()
