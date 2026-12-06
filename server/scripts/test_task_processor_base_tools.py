from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.core.schedule_tool import infer_kind
from server.app.core_tool.core.task_processor import TaskProcessor


def assert_true(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def parse_plan(processor: TaskProcessor, payload: dict, query: str) -> dict:
    return processor._parse_llm_response(json.dumps(payload, ensure_ascii=False), query)


def main() -> int:
    processor = TaskProcessor()
    assert_true("schedule" in processor.available_tools, "schedule tool missing")
    assert_true("base_tools" not in processor.available_tools, "base_tools should be retired")
    assert_true("memory_search" in processor.available_tools, "fact search tool missing")
    assert_true("memory_timeline" in processor.available_tools, "timeline tool missing")
    assert_true("retrieve_context" not in processor.available_tools, "legacy mixed retrieval tool still exposed")
    assert_true("file_manage" not in processor.available_tools, "legacy file tool still exposed")

    reminder_plan = parse_plan(
        processor,
        {
            "tool": "schedule",
            "kind": "reminder",
            "think": "到点给人发提醒",
            "query": "明天早上 9 点提醒开会",
        },
        "明天早上 9 点提醒开会",
    )
    assert_true(reminder_plan.get("tool") == "schedule", f"reminder tool={reminder_plan.get('tool')!r}")
    assert_true(reminder_plan.get("kind") in {"schedule", "wake"}, f"reminder kind={reminder_plan.get('kind')!r}")
    assert_true(reminder_plan.get("params", {}).get("kind") in {"schedule", "wake"}, "reminder params.kind missing")
    assert_true("operation" not in reminder_plan, f"reminder still has operation: {reminder_plan}")
    assert_true("role" not in (reminder_plan.get("params") or {}), "reminder should not carry role")

    task_plan = parse_plan(
        processor,
        {
            "tool": "schedule",
            "kind": "task",
            "think": "到点让主管执行任务",
            "query": "每天下午 6 点整理今日工作并给我一份摘要",
        },
        "每天下午 6 点整理今日工作并给我一份摘要",
    )
    assert_true(task_plan.get("tool") == "schedule", f"task tool={task_plan.get('tool')!r}")
    assert_true(task_plan.get("kind") in {"schedule", "wake"}, f"task kind={task_plan.get('kind')!r}")
    params = dict(task_plan.get("params") or {})
    assert_true(params.get("kind") in {"schedule", "wake"}, f"task params.kind={params.get('kind')!r}")
    assert_true("role" not in params, f"task should not require role: {params}")
    assert_true("schedule_type" not in params, f"task should not use task_trigger schedule_type: {params}")

    inferred_task = parse_plan(
        processor,
        {"tool": "schedule", "query": "每天下午 6 点整理今日工作并给我一份摘要"},
        "每天下午 6 点整理今日工作并给我一份摘要",
    )
    assert_true(inferred_task.get("kind") in {"schedule", "wake"}, f"inferred task kind={inferred_task.get('kind')!r}")

    incomplete_reminder = parse_plan(
        processor,
        {"tool": "schedule", "query": "提醒我明天整理房间"},
        "提醒我明天整理房间",
    )
    assert_true(
        incomplete_reminder.get("tool") == "final_answer",
        f"缺少具体时刻时应先追问: {incomplete_reminder!r}",
    )

    screenshot = parse_plan(
        processor,
        {"tool": "final_answer", "content": "ok", "query": "请帮我截个屏"},
        "请帮我截个屏",
    )
    assert_true(screenshot.get("tool") != "schedule", f"screenshot should not become schedule: {screenshot}")

    assert_true(infer_kind("预定日程", "") == "schedule", "预定日程 alias failed")
    assert_true(infer_kind("触发任务", "") == "schedule", "触发任务 alias failed")
    assert_true(infer_kind("agent", "") == "wake", "agent alias failed")
    assert_true(infer_kind("", "明天早上9点提醒我开会") == "schedule", "reminder query infer failed")
    assert_true(infer_kind("", "每天下午 6 点整理今日工作") == "schedule", "task query infer failed")
    assert_true(infer_kind("", "帮我整理这段文字") == "schedule", "no-time 整理 should not become task")

    captured = {}

    def fake_schedule(*args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs
        return {"success": True, "message": "ok", "result": {"action": kwargs.get("action")}}

    with patch("server.app.core_tool.core.script_util.schedule", side_effect=fake_schedule):
        from server.app.core_tool.core.schedule_tool import run as run_schedule

        reminder_result = run_schedule("reminder", "明天早上9点提醒开会", {"affairs": "开会", "time_text": "明天早上9点"})
        assert_true(reminder_result.get("kind") in {"reminder", "schedule"}, f"reminder kind stamped: {reminder_result}")
        assert_true(captured["kwargs"].get("action") in {"reminder", "schedule"}, f"reminder action={captured['kwargs']}")

        task_result = run_schedule("task", "每天下午 6 点整理今日工作", {})
        assert_true(task_result.get("kind") in {"task", "wake", "schedule"}, f"run task kind={task_result.get('kind')!r}")
        assert_true(captured["kwargs"].get("action") in {"agent", "wake", "schedule"}, f"task action={captured['kwargs']}")
        assert_true(captured["kwargs"].get("agent_target") == "task_processor", f"agent_target={captured['kwargs']}")
        assert_true("role" not in captured["kwargs"], f"role leaked into schedule(): {captured['kwargs']}")

    print(json.dumps({"ok": True, "reminder": reminder_plan.get("kind"), "task": task_plan.get("kind")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
