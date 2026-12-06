#!/usr/bin/env python3
"""Focused checks for role-level CLI authorization and profile cleanup."""

from __future__ import annotations

from server.app.core_tool.agent_workbench._cli import (
    allowed_cli_providers_for_profile,
    resolve_profile_cli_provider,
)
from server.app.core_tool.agent_workbench.service import agent_workbench_service


def main() -> int:
    # A role without an explicit list is limited to its configured default,
    # never silently expanded to every installed CLI.
    default_only = {"cli_provider": "codex"}
    assert allowed_cli_providers_for_profile(default_only) == ["codex"]
    try:
        resolve_profile_cli_provider(default_only, "deepseek")
    except ValueError as exc:
        assert "未授权" in str(exc)
    else:
        raise AssertionError("missing role scope must not grant every provider")

    restricted = {
        "cli_provider": "deepseek_harness",
        "allowed_cli_providers": ["deepseek_harness"],
    }
    assert resolve_profile_cli_provider(restricted) == "deepseek_harness"
    try:
        resolve_profile_cli_provider(restricted, "codex")
    except ValueError as exc:
        assert "未授权" in str(exc)
    else:
        raise AssertionError("a disallowed CLI must be rejected")

    clean = agent_workbench_service._sanitize_profile_for_storage(
        {
            "id": "fish-role",
            "name": "大肥鱼",
            "cli_provider": "deepseek",
            "allowed_cli_providers": ["deepseek"],
            "knowledgeBases": [{"kb_id": "retired"}],
            "model_config": {"model_name": "retired"},
            "can_delegate": True,
            "selected_skill_ids": ["retired"],
            "task_goals": [
                {
                    "id": "make-note",
                    "title": "整理笔记",
                    "goal": "整理材料",
                    "execution_mode": "act",
                    "delegate_policy": {"mode": "local_external"},
                    "selected_skill_ids": ["retired"],
                    "workspace": {"root_path": "C:/retired", "agent_work_dirname": ".retired"},
                }
            ],
        }
    )
    assert clean["cli_provider"] == "deepseek_harness"
    assert clean["allowed_cli_providers"] == ["deepseek_harness"]
    for retired in ("knowledgeBases", "model_config", "can_delegate", "selected_skill_ids"):
        assert retired not in clean
    goal = clean["task_goals"][0]
    assert "execution_mode" not in goal
    assert "delegate_policy" not in goal
    assert "selected_skill_ids" not in goal
    assert "workspace" not in goal

    print("agent workbench CLI scope tests passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
