from __future__ import annotations

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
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


def verify_supervisor_fs(processor: TaskProcessor) -> None:
    from server.app.core_tool.core import supervisor_fs

    with TemporaryDirectory() as directory:
        root = Path(directory).resolve()
        roots = {
            "work": root / "work",
            "diary": root / "diary",
            "library": root / "library",
            "materials": root / "materials",
        }
        for path in roots.values():
            path.mkdir(parents=True)
        (roots["library"] / "清单.txt").write_text("资料库内容", encoding="utf-8")
        with (
            patch.object(supervisor_fs, "supervisor_roots", return_value=roots),
            patch.object(supervisor_fs, "_CWD_STATE_PATH", root / "cwd.json"),
        ):
            processor.current_conversation_id = "test-a"

            def call(command, **params):
                plan = parse_plan(
                    processor,
                    {"tool": "file", "command": command, **params},
                    "维护资料",
                )
                assert plan["tool"] == "file", plan
                return processor._execute_task_plan(plan, "维护资料")

            assert call("write notes.md", content="仅会话 A 的笔记")["success"]
            read = call("cat notes.md")
            assert read["success"], read
            processor._append_result_blocks_to_context(read)
            block_id = read["result"]["data_block_ids"][0]
            assert block_id in processor._get_context_block_ids()
            assert "仅会话 A" in processor.data_manager.get_block_text(block_id)
            assert call("ls work")["success"]
            library_listing = call("ls library")
            assert library_listing["success"]
            assert "清单.txt" in library_listing["result"]["output"]
            assert not call("write library/越权.txt", content="x")["success"]
            assert not call("rm library/清单.txt")["success"]
            assert not call("cat ../notes.md")["success"]
            assert not call("write /etc/passwd", content="x")["success"]


def verify_chat_history() -> None:
    from server.app.core_tool.core.main_manager.history_manager import HistoryManager
    from server.app.core_tool.knowledge_agent import query_planner, time_data

    processor = TaskProcessor()
    processor.current_conversation_id = "chat-a"

    def lookup(question: str, range_text: str = ""):
        plan = parse_plan(processor, {
            "tool": "memory_timeline", "query": question, "range": range_text,
        }, question)
        assert plan["tool"] == "memory_timeline", plan
        result = processor._execute_task_plan(plan, question)
        payload = result["result"]
        ids = payload.get("data_block_ids") or []
        if ids:
            processor._append_result_blocks_to_context(result)
            assert processor._checked_context_block_ids[0] == ids[0]
            _, opened = processor._fit_context_blocks_to_budget(12000, query=question)
            assert "使用学院模板" in opened
        return payload, processor.data_manager.get_block(ids[0]).data if ids else []

    def fake_planner(message="", prompt="", flag=0, **kwargs):
        if "16:05" in prompt:
            subquery = {"keywords": [], "kinds": ["dialogue"], "clock": "16:05"}
        elif "最近" in prompt:
            subquery = {"keywords": ["学院模板"], "kinds": ["dialogue"], "clock": ""}
        else:
            subquery = {"keywords": ["学院模板"], "kinds": ["dialogue"], "clock": ""}
        return {
            "start_date": "2026-12-01",
            "end_date": "2026-12-01",
            "subqueries": [subquery],
        }

    with TemporaryDirectory() as directory:
        manager = HistoryManager(str(Path(directory) / "chat.sqlite"))
        with patch("server.app.core_tool.core.main_manager.context_compression.context_compression_store.maybe_compress_async"):
            for _ in range(10):
                manager.add_dialogue("约好了", "使用学院模板", conversation_id="chat-a", timestamp="2026-12-01T15:30:00")
            manager.add_dialogue("另一个会话", "使用学院模板", conversation_id="chat-b", timestamp="2026-12-01T16:05:12")
            manager.add_dialogue("其他所有者", "使用学院模板", session_id="other-owner", timestamp="2026-12-01T16:05:12")
        with (
            patch.object(time_data, "history_manager", manager),
            patch.object(query_planner, "Chat_llm_json", side_effect=fake_planner),
        ):
            payload, records = lookup("2026-12-01 谁用了学院模板", "2026-12-01")
            assert payload["scope"] == "all", payload
            assert {row["conversation_id"] for row in records} == {"chat-a", "chat-b"}, records

            payload, records = lookup("最近谁用了学院模板", "2026-12-01")
            assert payload["scope"] == "current", payload
            assert {row["conversation_id"] for row in records} == {"chat-a"}, records

            payload, records = lookup("2026-12-01 16:05 我在另一个会话说了什么", "2026-12-01")
            assert len(records) == 1 and records[0]["conversation_id"] == "chat-b", records


def main() -> int:
    processor = TaskProcessor()
    verify_supervisor_fs(TaskProcessor())
    verify_chat_history()
    assert_true("schedule" in processor.available_tools, "schedule tool missing")
    assert_true("file" in processor.available_tools, "file tool missing")
    assert_true("session_memory" not in processor.available_tools, "session_memory should be retired")
    assert_true("base_tools" not in processor.available_tools, "base_tools should be retired")
    assert_true("memory_search" in processor.available_tools, "fact search tool missing")
    assert_true("memory_timeline" in processor.available_tools, "timeline tool missing")
    assert_true("retrieve_context" not in processor.available_tools, "legacy mixed retrieval tool still exposed")
    assert_true("file_manage" not in processor.available_tools, "legacy file tool still exposed")
    from server.app.prompt.supervisor_prompt_v2 import (
        TOOL_CONTRACTS,
        render_task_processing_prompt,
    )
    timeline_contract = next(c for c in TOOL_CONTRACTS if c["name"] == "memory_timeline")
    assert_true(
        tuple(timeline_contract["fields"]) == ("query", "range"),
        f"memory_timeline should expose only query/range: {timeline_contract}",
    )
    assert_true(
        "memory_timeline(query, range?)" == timeline_contract["signature"],
        f"memory_timeline signature drifted: {timeline_contract}",
    )
    file_contract = next(c for c in TOOL_CONTRACTS if c["name"] == "file")
    assert_true(
        "commands" in file_contract["fields"],
        f"file contract should expose the batch field: {file_contract}",
    )
    assert_true(
        "commands" in file_contract["signature"],
        f"file signature should document batch commands: {file_contract}",
    )
    rendered_prompt = render_task_processing_prompt(processor.available_tools)
    assert_true(
        '"commands":["cat work/a.md"' in rendered_prompt,
        "supervisor prompt is missing the file batch example",
    )
    assert_true(
        '"command":"write work/notes.md"' in rendered_prompt,
        "supervisor prompt is missing the file write example",
    )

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
