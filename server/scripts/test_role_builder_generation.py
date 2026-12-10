#!/usr/bin/env python3
"""Focused checks for the behavioral Workbench role designer."""

from __future__ import annotations

import tempfile
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server.app.core_tool.agent_workbench.service import AgentWorkbenchService
from server.app.core_tool.core import role_builder_tool
from server.app.core_tool.core.task_processor import TaskProcessor
from server.app.core_tool.delegate_agent.config import DelegateAgentConfigStore


ROLE_SPEC = {
    "name": "演示文稿策划",
    "identity": "与用户共同打磨演示内容的策划编辑",
    "core_goal": "把零散材料整理成可直接制作的演示方案",
    "responsibilities": ["讨论受众与主线", "整理材料并设计大纲", "检查叙事与数据"],
    "working_style": "先确认用途；信息足够后主动推进；交付前逐项核对",
    "communication_style": "先给结论，短句说明取舍，问题一次问齐",
    "workflow": ["确认受众、场景和页数", "提出大纲", "完成交付并自检"],
    "deliverables": ["演示大纲", "可制作的逐页内容"],
    "success_criteria": ["主线连贯", "数据有来源", "每页目的明确"],
    "boundaries": ["不编造数据", "方向未确认前不制作最终文件"],
    "task_examples": ["根据会议材料设计一份 8 页项目汇报"],
    "dialogue_examples": [
        "用户：帮我做个 PPT。角色：先定两个关键点：给谁看、希望他们看完做什么？",
        "用户：就按这个做。角色：好，我按已确认主线推进，完成后列出路径和核对结果。",
    ],
    "cli_provider": "claude",
}


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="chaco-role-builder-") as raw:
        root = Path(raw)
        store = role_builder_tool.RoleDraftStore(root / "drafts.json")
        service = AgentWorkbenchService.__new__(AgentWorkbenchService)
        from server.app.core_tool.agent_workbench._core import CoreMixin

        with patch("server.app.core_tool.agent_workbench._core.DATA_PATH", str(root)):
            CoreMixin.__init__(service)
        cid = "conv-role-test"
        processor = TaskProcessor()
        processor.current_conversation_id = cid
        processor._checked_context_block_ids = []
        skill = role_builder_tool.ROLE_DESIGN_SKILL_PATH.read_text(encoding="utf-8").strip()
        persona = "# 演示文稿策划\n\n先确认听众与决策目标。"
        rules = "# 工作规则\n\n## 协作样例\n先给用户两个可选主线。"
        writes = []

        def fake_author(*, target, prompt, providers, session_state):
            assert target == "codex"
            assert set(providers) == {"codex"}
            assert skill in prompt
            assert "--sandbox workspace-write" in providers[target]["commandTemplate"]
            cwd = Path(providers[target]["workdir"])
            assert cwd.parent == root / "author-workspaces"
            assert session_state["workspace_dir"] == str(cwd)
            attempt = store.get_record(cid)["author_job"]["attempt"]
            assert attempt in prompt
            turn_dir = cwd / attempt
            (turn_dir / "persona.md").write_text(persona, encoding="utf-8")
            if len(writes) == 1 or len(writes) == 3:
                (turn_dir / "rules.md").write_text(rules, encoding="utf-8")
            writes.append((cwd, session_state["native_session_id"]))
            return target, {"success": True, "result": {"session_id": f"native-{len(writes)}"}}

        def call(operation, **fields):
            plan = processor._prepare_task_plan_for_execution(
                {"tool": "role_builder", "operation": operation, **fields}, "创建角色",
                apply_guardrails=False,
            )
            return processor._execute_task_plan(plan, "创建角色")

        with (
            patch.object(role_builder_tool, "role_draft_store", store),
            patch("server.app.core_tool.agent_workbench._workspace.CHACO_AGENT_DIR", str(root / "roles")),
            patch("server.app.core_tool.agent_workbench.service.agent_workbench_service", service),
            patch.object(DelegateAgentConfigStore, "load", return_value=DelegateAgentConfigStore._merge_default({})),
            patch("server.app.core_tool.delegate_agent.external.run_local_external", side_effect=fake_author),
            patch("server.app.core_tool.delegate_agent.token_usage.token_usage_manager.record_result"),
        ):
            begin = call("begin")
            skill_id = begin["result"]["skill_block_id"]
            assert call("begin")["result"]["skill_block_id"] == skill_id
            other_id = processor.data_manager.add_data(
                "参考" * 3000, data_type="text", source="test", metadata={"skip_llm_summary": True}
            )
            processor._set_context_block_ids([other_id], append=True)
            processor._checked_context_block_ids = [other_id]
            processor._turn_pinned_block_ids.clear()
            processor._pin_role_design_skill()
            assert processor._get_context_block_ids()[0] == skill_id
            assert skill in processor._fit_context_blocks_to_budget(3000)[1]

            preview = call("refine", role_spec=ROLE_SPEC)
            assert "ROLE_READY_TO_CONFIRM" in preview["message"]
            assert not call("create")["success"]
            assert not call("author")["success"]
            assert not service.list_profiles()
            authored = call("author", agent="claude")
            assert "ROLE_AUTHORED" in authored["message"]
            assert "ROLE_AUTHORED" in call("author")["message"]
            assert len(writes) == 2
            assert writes[1] == (writes[0][0], "native-1")
            assert not role_builder_tool.run("create", {}, draft_key="another-conversation", store=store)["result"]["created"]
            call("refine", role_spec={"core_goal": "新的角色目标"})
            assert not call("create")["success"]
            assert not call("author")["success"]
            assert not call("create")["success"]  # Must not reuse the previous rules.md.
            assert "ROLE_AUTHORED" in call("author")["message"]
            assert writes[3] == (writes[0][0], "native-3")
            package_id = store.get_record(cid)["author_job"]["id"]

            created = call("create")
            assert "ROLE_CREATED" in created["message"]
            payload = created["result"]["profile"]
            assert payload["cli_provider"] == "claude"
            assert payload["allowed_cli_providers"] == ["claude"]
            assert payload["task_goals"] == []
            assert payload["role_design_version"] == 3
            assert Path(payload["persona_path"]).read_text(encoding="utf-8").strip() == persona
            assert Path(payload["rules_path"]).read_text(encoding="utf-8").strip() == rules
            assert not store.get_record(cid)
            assert skill_id not in processor._get_context_block_ids()
            duplicate = service.create_profile(
                {"name": "重试时的新名称", "cli_provider": "claude", "role_design_package_id": package_id}
            )
            assert duplicate["id"] == payload["id"]
            assert len(service.list_profiles()) == 1
            call("begin")
            call("refine", role_spec=ROLE_SPEC)
            assert not call("author")["success"]
            assert writes[-1][0] != writes[0][0] and not writes[-1][1]

    print("supervisor role design and CLI file handoff: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
