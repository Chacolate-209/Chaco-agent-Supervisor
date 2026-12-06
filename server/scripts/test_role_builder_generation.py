#!/usr/bin/env python3
"""Focused checks for the behavioral Workbench role designer."""

from __future__ import annotations

import tempfile
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server.app.core_tool.agent_workbench._chaco import write_role_documents
from server.app.core_tool.core.role_builder_tool import RoleDraftStore, run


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


class FakeService:
    def __init__(self) -> None:
        self.created = []

    @staticmethod
    def list_profiles():
        return []

    def create_profile(self, payload):
        self.created.append(dict(payload))
        return {"id": "role-test", **payload}


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="chaco-role-builder-") as raw:
        root = Path(raw)
        store = RoleDraftStore(root / "drafts.json")
        service = FakeService()

        preview = run("refine", ROLE_SPEC, draft_key="conversation-1", service=service, store=store)
        assert preview["success"]
        assert "ROLE_READY_TO_CONFIRM" in preview["message"]
        assert "需求含糊" not in preview["message"]
        assert not service.created

        created = run("create", {}, draft_key="conversation-1", service=service, store=store)
        assert created["success"]
        assert "ROLE_CREATED" in created["message"]
        assert len(service.created) == 1

        payload = service.created[0]
        assert payload["cli_provider"] == "claude"
        assert payload["allowed_cli_providers"] == ["claude"]
        assert payload["task_goals"] == []
        assert "工作表现：" in payload["persona"]
        assert "固定职责：" in payload["duties"]
        assert "## 协作样例" in payload["rules"]
        assert payload["role_design_version"] == 2

        workspace = root / "workspace"
        workspace.mkdir()
        paths = write_role_documents(workspace, payload)
        persona_text = Path(paths["persona_path"]).read_text(encoding="utf-8")
        rules_text = Path(paths["rules_path"]).read_text(encoding="utf-8")
        assert "## 角色核心" in persona_text
        assert "## 固定职责" in persona_text
        assert "## 执行流程" in rules_text
        assert "## 协作样例" in rules_text
        assert not store.get("conversation-1")

    print("role builder generation: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
