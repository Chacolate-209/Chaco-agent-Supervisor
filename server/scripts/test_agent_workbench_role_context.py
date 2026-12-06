#!/usr/bin/env python3
"""Focused regression checks for Workbench role memory and Skill context."""

from __future__ import annotations

import importlib.util
import json
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "server/app/core_tool/agent_workbench/_role_context.py"
SPEC = importlib.util.spec_from_file_location("workbench_role_context_test_target", MODULE_PATH)
assert SPEC and SPEC.loader
role_context = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(role_context)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="chaco-workbench-role-") as temp_dir:
        root = Path(temp_dir)
        (root / "ROLE.md").write_text("# 演示文稿角色\n", encoding="utf-8")
        (root / "GUIDANCE.md").write_text("# 旧指导\n\n- PPT 先列结构。\n", encoding="utf-8")
        (root / "PROJECT_STATUS.md").write_text("# 状态\n\n- 已完成旧任务。\n", encoding="utf-8")
        (root / "operation_tips.json").write_text(
            json.dumps({"tips": [{"when": "PPT", "do": "先检查页数"}]}, ensure_ascii=False),
            encoding="utf-8",
        )
        skill_dir = root / "skills" / "presentations"
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text("# Presentations\n", encoding="utf-8")

        paths = role_context.ensure_role_memory_files(root)
        assert Path(paths["preferences_path"]).is_file()
        assert Path(paths["work_log_path"]).is_file()
        # Retired role-memory files are ignored rather than silently migrated.
        assert (root / "GUIDANCE.md").exists()
        assert (root / "PROJECT_STATUS.md").exists()
        assert (root / "operation_tips.json").exists()

        visible, report = role_context.extract_execution_report(
            "完成。\n"
            '<!-- CHACO_WORKBENCH_REPORT {"used_skills":["presentations"],'
            '"validation":["可打开"],"lessons":["先列结构"]} -->'
        )
        assert visible == "完成。"
        assert report["used_skills"] == ["presentations"]

        record = {
            "run_id": "test-run",
            "status": "completed",
            "task_kind": "presentation",
            "task": "制作产品发布演示稿",
            "cli_provider": "codex",
            "model": "gpt-test",
            "skills": ["presentations"],
            "validation": ["可打开"],
            "lessons": ["先列结构"],
        }
        assert role_context.append_work_record(paths["work_log_path"], record)
        assert not role_context.append_work_record(paths["work_log_path"], record)
        assert role_context.append_work_record(
            paths["work_log_path"],
            {**record, "run_id": "test-run-2", "task": "更新产品发布演示稿"},
        )

        role_context.refresh_preferences_from_work_log(root)
        preferences = (root / "PREFERENCES.md").read_text(encoding="utf-8")
        prompt = role_context.build_role_context_block(role_root=root, task_text="做一个产品介绍 PPT")
        assert "codex / gpt-test" in preferences
        assert "presentations" in preferences
        assert len(preferences) <= role_context.PREFERENCES_MAX_CHARS
        assert "任务记录" in prompt
        assert "角色 Skills 目录" in prompt
        assert str((skill_dir / "SKILL.md").resolve()) in prompt
        assert "旧指导" not in prompt
        assert "已完成旧任务" not in prompt
        assert "先检查页数" not in prompt

        role_context.refresh_preferences_from_work_log(
            root,
            allowed_cli_providers=["deepseek_harness"],
        )
        restricted_preferences = (root / "PREFERENCES.md").read_text(encoding="utf-8")
        assert "codex / gpt-test" not in restricted_preferences
        assert "presentations" in restricted_preferences

        bounded_log = root / "bounded-work-log.jsonl"
        bounded_log.write_text(
            "\n".join(
                json.dumps({"run_id": f"bounded-{index}"}, ensure_ascii=False)
                for index in range(role_context.WORK_LOG_MAX_RECORDS + 5)
            ),
            encoding="utf-8",
        )
        assert role_context.append_work_record(
            bounded_log,
            {"run_id": "bounded-latest", "status": "completed"},
        )
        bounded_rows = role_context.read_work_records(
            bounded_log,
            limit=role_context.WORK_LOG_MAX_RECORDS + 20,
        )
        assert len(bounded_rows) == role_context.WORK_LOG_MAX_RECORDS
        assert bounded_rows[0]["run_id"] == "bounded-6"
        assert bounded_rows[-1]["run_id"] == "bounded-latest"

    print("agent workbench role context: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
