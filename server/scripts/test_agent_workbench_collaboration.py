#!/usr/bin/env python3
"""Focused checks for Workbench collaborative/direct execution modes."""

from __future__ import annotations

import tempfile
from pathlib import Path
from unittest.mock import patch

from server.app.core_tool.agent_workbench.service import AgentWorkbenchService


def _prepared_service(root: Path) -> AgentWorkbenchService:
    service = AgentWorkbenchService()
    profile = {
        "id": "writer",
        "name": "写作角色",
        "core_goal": "完成写作任务",
        "cli_provider": "codex",
        "allowed_cli_providers": ["codex", "claude"],
        "task_goals": [{"id": "draft", "title": "撰写", "goal": "完成初稿"}],
    }
    workspace = root / "writer"
    for name in ("materials", "work", "results", "skills"):
        (workspace / name).mkdir(parents=True, exist_ok=True)
    (workspace / "WORK_LOG.jsonl").write_text("", encoding="utf-8")
    (workspace / "PREFERENCES.md").write_text("# 偏好\n", encoding="utf-8")

    service._get_profile = lambda agent_id: dict(profile) if agent_id == "writer" else None  # type: ignore[method-assign]
    service._build_recent_conversation = lambda *args, **kwargs: ""  # type: ignore[method-assign]
    service._ensure_run_workspace = lambda *args, **kwargs: {  # type: ignore[method-assign]
        "workspace_root": workspace,
        "materials_dir": workspace / "materials",
        "work_dir": workspace / "work",
        "results_dir": workspace / "results",
        "preferences_path": workspace / "PREFERENCES.md",
        "work_log_path": workspace / "WORK_LOG.jsonl",
        "role_skills_root": workspace / "skills",
        "runtime_skills_root": workspace / "skills",
        "file_system_read_paths": ["*"],
        "file_system_write_paths": ["work", "results"],
    }
    service._resolve_workbench_allowed_tool_keys = lambda *args, **kwargs: ["file_system---read_file"]  # type: ignore[method-assign]
    service._resolve_task_file_policy_for_goals = lambda goals: (["*"], ["work", "results"])  # type: ignore[method-assign]
    service._build_system_prompt = lambda **kwargs: "role coordinator prompt"  # type: ignore[method-assign]
    service._build_runtime_task = lambda message, recent: message  # type: ignore[method-assign]
    service._now = lambda: "2026-10-27T00:00:00+08:00"  # type: ignore[method-assign]
    return service


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="chaco-workbench-collaboration-") as raw:
        service = _prepared_service(Path(raw))

        collaborative = service._prepare_run({"agent_id": "writer", "message": "写一份发布稿"})
        assert collaborative["execution_mode"] == "collaborative"
        assert collaborative["cli_provider"] == "collaboration"
        assert collaborative["route_decision"]["action"] == "coordinate"
        assert collaborative["task_goal_ids"] == ["draft"]

        direct = service._prepare_run(
            {
                "agent_id": "writer",
                "message": "直接让 Claude 修改草稿",
                "execution_mode": "direct",
                "cli_provider": "claude",
            }
        )
        assert direct["execution_mode"] == "direct"
        assert direct["cli_provider"] == "claude"

        captured = {}

        def fake_shared_scheduler(**kwargs):
            captured.update(kwargs)
            return {"success": True, "message": "done", "result": {}}

        with patch(
            "server.app.core_tool.delegate_agent.service.delegate_agent_service.run_sync",
            side_effect=fake_shared_scheduler,
        ):
            result = service._execute_collaborative_run(collaborative)
        scheduler_context = captured["context"]
        assert result["success"] is True
        assert scheduler_context["caller_profile"] == "workbench_role"
        assert scheduler_context["work_dir"] == collaborative["workspace_root"]
        assert scheduler_context["collaboration_workspace"] == collaborative["workspace_root"]
        assert scheduler_context["collaboration_allowed_providers"] == ["codex", "claude"]
        assert scheduler_context["collaboration_experience_path"] == collaborative["work_log_path"]
        assert captured["request"]["execution_strategy"] == "collaborative"

        try:
            service._prepare_run(
                {
                    "agent_id": "writer",
                    "message": "越权调用",
                    "execution_mode": "direct",
                    "cli_provider": "deepseek_harness",
                }
            )
        except ValueError as exc:
            assert "未授权" in str(exc)
        else:
            raise AssertionError("direct mode must respect the role CLI allow-list")

    print("agent workbench collaboration tests passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
