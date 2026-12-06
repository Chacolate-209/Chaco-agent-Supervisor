"""Offline regressions for schedule/wake creation and post-run control."""

from __future__ import annotations

import json
import tempfile
import sys
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server.app.core_tool.core.main_manager.schedule_manager import ScheduleManager
from server.app.core_tool.core.main_manager.schedule_time_parser import schedule_now
from server.app.core_tool.core.main_manager.schedule_scheduler import ScheduleScheduler


def main() -> None:
    root = Path(tempfile.mkdtemp(prefix="schedule-manager-test-"))
    manager = ScheduleManager(str(root))
    future = schedule_now().replace(second=0, microsecond=0) + timedelta(hours=1)

    regular = manager.add(
        affairs="取快递",
        date=future.strftime("%Y-%m-%d %H:%M:%S"),
        action="reminder",
        source="test",
    )
    wake = manager.add(
        affairs="检查报告进度",
        date=future.strftime("%Y-%m-%d %H:%M:%S"),
        action="agent",
        agent_task="检查报告进度，必要时继续处理",
        source="test",
        origin_conversation_id="conversation-report",
    )
    assert regular["kind"] == "schedule", regular
    assert wake["kind"] == "wake", wake
    brief = manager.render_pending_today_brief()
    assert manager.display_id(regular) in brief and manager.display_id(wake) in brief, brief
    assert "日程" in brief and "计划唤醒" in brief, brief

    moved_time = future + timedelta(hours=2)
    with (
        patch(
            "server.app.core_tool.core.main_manager.schedule_manager.schedule_manager",
            manager,
        ),
        patch(
            "server.app.core_tool.core.main_manager.schedule_service.schedule_manager",
            manager,
        ),
    ):
        from server.app.core_tool.core.schedule_tool import run as run_schedule_tool

        moved = run_schedule_tool(
            "",
            f"把 {manager.display_id(regular)} 改到 {moved_time.strftime('%Y-%m-%d %H:%M')}",
            {},
        )
        assert moved.get("success") is True, moved
        assert str((moved.get("result") or {}).get("date") or "").startswith(
            moved_time.strftime("%Y-%m-%d %H:%M")
        ), moved

    runtime = ScheduleScheduler()
    claimed = manager.mark_running(wake["id"], run_id="wake-test")
    assert claimed and claimed["status"] == "running", claimed
    published = []
    with (
        patch(
            "server.app.core_tool.core.main_manager.schedule_scheduler.schedule_manager",
            manager,
        ),
        patch(
            "server.app.core_tool.core.main_manager.schedule_scheduler.build_schedule_context",
            return_value={"now": schedule_now().isoformat(), "target_conversation_id": "conversation-report"},
        ),
        patch.object(
            runtime,
            "_run_supervisor",
            return_value={"success": True, "content": "报告还缺销售数字，需要用户确认。", "response_state": "needs_user_input"},
        ),
        patch.object(runtime, "_publish", side_effect=lambda content, **kwargs: published.append((content, kwargs))),
        patch.object(runtime, "_append_run"),
    ):
        runtime._execute_wake(claimed, persisted=True)

    assert published and "需要用户确认" in published[0][0], published
    assert manager.get_by_id(wake["id"]) is None, manager.list_all_raw()
    archived = [row for row in manager.list_history() if row.get("id") == wake["id"]]
    assert archived and archived[0]["status"] == "completed", archived
    assert "需要用户确认" in str(archived[0].get("execution_result") or ""), archived

    due = manager.add(
        affairs="提交日报",
        date=(schedule_now() - timedelta(minutes=1)).strftime("%Y-%m-%d %H:%M:%S"),
        action="reminder",
        source="test",
    )
    due_messages = []
    with (
        patch(
            "server.app.core_tool.core.main_manager.schedule_scheduler.schedule_manager",
            manager,
        ),
        patch(
            "server.app.core_tool.core.chat_llm.Chat_llm",
            return_value="该提交日报了。",
        ),
        patch.object(runtime, "_maybe_start_daily_analysis"),
        patch.object(
            runtime,
            "_publish",
            side_effect=lambda content, **kwargs: due_messages.append((content, kwargs)),
        ),
        patch.object(runtime, "_append_run"),
    ):
        runtime.tick()

    assert due_messages and due_messages[0][1]["event_type"] == "schedule_reminder", due_messages
    assert manager.get_by_id(due["id"]) is None, manager.list_all_raw()
    due_history = [row for row in manager.list_history() if row.get("id") == due["id"]]
    assert due_history and due_history[0]["status"] == "completed", due_history

    daily_messages = []
    daily_wake_time = schedule_now() + timedelta(hours=3)
    daily_payload = {
        "actions": [
            {
                "type": "plan_wake",
                "at": daily_wake_time.strftime("%Y-%m-%d %H:%M:%S"),
                "goal": "晚些时候检查日报是否提交",
                "conversation_id": "conversation-report",
            },
            {"type": "send_message", "message": "今天还有一项重要日程。"},
        ]
    }
    with (
        patch(
            "server.app.core_tool.core.main_manager.schedule_scheduler.schedule_manager",
            manager,
        ),
        patch(
            "server.app.core_tool.core.main_manager.schedule_scheduler.build_schedule_context",
            return_value={"now": schedule_now().isoformat()},
        ),
        patch(
            "server.app.core_tool.core.chat_llm.Chat_llm_json",
            return_value=json.dumps(daily_payload, ensure_ascii=False),
        ),
        patch.object(
            runtime,
            "_publish",
            side_effect=lambda content, **kwargs: daily_messages.append((content, kwargs)),
        ),
        patch.object(runtime, "_append_run"),
    ):
        daily_result = runtime.run_daily_analysis()

    assert len(daily_result.get("actions") or []) == 2, daily_result
    planned = [row for row in manager.list_all() if row.get("source") == "schedule_manager"]
    assert planned and planned[0]["kind"] == "wake", planned
    assert daily_messages and daily_messages[0][1]["event_type"] == "schedule_proactive", daily_messages

    with patch(
        "server.app.core_tool.core.main_manager.schedule_manager.schedule_manager",
        manager,
    ):
        from server.app.core_tool.core.schedule_tool import run as run_schedule_tool

        cancelled = run_schedule_tool("", f"取消 {manager.display_id(regular)}", {})
        assert cancelled.get("success") is True, cancelled

    print("schedule manager runtime tests passed")


if __name__ == "__main__":
    main()
