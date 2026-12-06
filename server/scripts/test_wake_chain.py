"""Offline regressions for the planned-wake chain contract.

Covers the rules that make a self-wake safe to run unattended:

* a future wake needs a goal, a real reason and lead time;
* quiet hours shift it instead of waking the user at 3am;
* a chain stops at its depth cap and after repeated no-change wakes;
* a supervisor failure is a failed wake, not a completed one;
* a wake missed during downtime is either run late (inside the grace window)
  or expired *with a notice* — never silently.
"""

from __future__ import annotations

import sys
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server.app.core_tool.core.main_manager.schedule_manager import ScheduleManager
from server.app.core_tool.core.main_manager.schedule_scheduler import ScheduleScheduler
from server.app.core_tool.core.main_manager.schedule_time_parser import schedule_now


def _manager() -> ScheduleManager:
    return ScheduleManager(str(Path(tempfile.mkdtemp(prefix="wake-chain-test-"))))


def _wake(manager: ScheduleManager, *, minutes: int = 0, depth: int = 0, chain: str = ""):
    when = schedule_now() + timedelta(minutes=minutes)
    return manager.add(
        affairs="检查报告是否更新",
        date=when.strftime("%Y-%m-%d %H:%M:%S"),
        action="agent",
        agent_task="检查报告是否更新，有变化就整理一份摘要",
        source="test",
        origin_conversation_id="conv-wake",
        wake_chain_id=chain or None,
        wake_depth=depth,
    )


def _run(runtime: ScheduleScheduler, item, decision, *, late_minutes: int = 0):
    """Execute one wake with a fixed judge decision; return published + runs."""
    published = []
    records = []
    with (
        patch(
            "server.app.core_tool.core.main_manager.schedule_scheduler.build_schedule_context",
            return_value={"now": schedule_now().isoformat()},
        ),
        patch.object(
            runtime,
            "_run_supervisor",
            return_value={"success": True, "content": "报告没有变化。", "response_state": "completed"},
        ),
        patch.object(runtime, "_post_run_decision", return_value=decision),
        patch.object(
            runtime,
            "_publish",
            side_effect=lambda content, **kwargs: published.append((content, kwargs)),
        ),
        patch.object(runtime, "_append_run", side_effect=lambda row: records.append(dict(row))),
    ):
        runtime._execute_wake(item, persisted=True, late_minutes=late_minutes)
    return published, records


def test_next_wake_is_created_with_chain() -> None:
    manager = _manager()
    runtime = ScheduleScheduler()
    item = _wake(manager)
    claimed = manager.mark_running(item["id"], run_id="wake-a", boot_id=runtime.boot_id)
    later = (schedule_now() + timedelta(hours=3)).strftime("%Y-%m-%d %H:%M:%S")
    decision = {
        "outcome": "done",
        "user_message": "",
        "continue_now": "",
        "next": {"goal": "再看一次报告有没有更新", "at": later, "why": "明早的数据同步在 9 点跑完", "confidence": 0.7},
        "reason": "waiting_for_sync",
    }
    with patch(
        "server.app.core_tool.core.main_manager.schedule_scheduler.schedule_manager", manager
    ):
        published, records = _run(runtime, claimed, decision)

    pending = [row for row in manager.list_all() if row.get("status") == "pending"]
    assert len(pending) == 1, pending
    child = pending[0]
    assert child["kind"] == "wake", child
    assert child["wake_chain_id"] == item["id"], child
    assert child["wake_depth"] == 1, child
    assert "明早的数据同步" in child["wake_why"], child
    assert child["origin_conversation_id"] == "conv-wake", child
    assert published and "下次复查" in published[-1][0], published
    wake_rows = [row for row in records if row["type"] == "wake"]
    assert wake_rows and wake_rows[0]["next_wake"]["id"] == child["id"], wake_rows


def test_next_wake_rejects_bad_requests() -> None:
    cases = [
        ({"goal": "", "at": "+3h", "why": "x"}, "next_missing_goal_or_why"),
        ({"goal": "再看一次", "at": "+3h", "why": ""}, "next_missing_goal_or_why"),
        ({"goal": "再看一次", "at": "+1min", "why": "马上"}, "next_too_soon"),
        ({"goal": "再看一次", "at": "不是时间", "why": "x"}, "next_bad_time"),
    ]
    for spec, expected in cases:
        manager = _manager()
        runtime = ScheduleScheduler()
        item = _wake(manager)
        claimed = manager.mark_running(item["id"], run_id="wake-b", boot_id=runtime.boot_id)
        at = spec["at"]
        if at.startswith("+"):
            minutes = 1 if at == "+1min" else 180
            at = (schedule_now() + timedelta(minutes=minutes)).strftime("%Y-%m-%d %H:%M:%S")
        decision = {
            "outcome": "done",
            "continue_now": "",
            "next": {"goal": spec["goal"], "at": at, "why": spec["why"]},
            "reason": "test",
        }
        with patch(
            "server.app.core_tool.core.main_manager.schedule_scheduler.schedule_manager",
            manager,
        ):
            _, records = _run(runtime, claimed, decision)
        assert not [row for row in manager.list_all() if row.get("status") == "pending"], spec
        wake_rows = [row for row in records if row["type"] == "wake"]
        assert wake_rows[0]["decision"].get("next_dropped") == expected, (spec, wake_rows[0]["decision"])


def test_chain_depth_and_nochange_limits() -> None:
    manager = _manager()
    runtime = ScheduleScheduler()
    item = _wake(manager, depth=runtime.max_chain_depth)
    claimed = manager.mark_running(item["id"], run_id="wake-c", boot_id=runtime.boot_id)
    later = (schedule_now() + timedelta(hours=3)).strftime("%Y-%m-%d %H:%M:%S")
    with (
        patch(
            "server.app.core_tool.core.main_manager.schedule_scheduler.schedule_manager", manager
        ),
        patch.object(ScheduleScheduler, "_chain_nochange", return_value=0),
    ):
        _, records = _run(
            runtime,
            claimed,
            {"outcome": "done", "next": {"goal": "再看一次", "at": later, "why": "等待结果"}},
        )
    assert not [row for row in manager.list_all() if row.get("status") == "pending"]
    assert [row for row in records if row["type"] == "wake"][0]["decision"]["next_dropped"] == "chain_depth_exceeded"

    manager = _manager()
    runtime = ScheduleScheduler()
    item = _wake(manager)
    claimed = manager.mark_running(item["id"], run_id="wake-d", boot_id=runtime.boot_id)
    with (
        patch(
            "server.app.core_tool.core.main_manager.schedule_scheduler.schedule_manager", manager
        ),
        patch.object(ScheduleScheduler, "_chain_nochange", return_value=runtime.max_nochange_runs - 1),
    ):
        _, records = _run(
            runtime,
            claimed,
            {"outcome": "nothing_changed", "next": {"goal": "再看一次", "at": later, "why": "等待结果"}},
        )
    assert not [row for row in manager.list_all() if row.get("status") == "pending"]
    assert [row for row in records if row["type"] == "wake"][0]["decision"]["next_dropped"] == "no_change_limit"


def test_quiet_hours_shift_the_next_wake() -> None:
    manager = _manager()
    runtime = ScheduleScheduler()
    item = _wake(manager)
    claimed = manager.mark_running(item["id"], run_id="wake-e", boot_id=runtime.boot_id)
    quiet = schedule_now().replace(hour=runtime.quiet_start_hour, minute=30, second=0, microsecond=0)
    if quiet <= schedule_now() + timedelta(minutes=runtime.min_lead_minutes):
        quiet += timedelta(days=1)
    with patch(
        "server.app.core_tool.core.main_manager.schedule_scheduler.schedule_manager", manager
    ):
        _run(
            runtime,
            claimed,
            {
                "outcome": "done",
                "next": {
                    "goal": "再看一次报告",
                    "at": quiet.strftime("%Y-%m-%d %H:%M:%S"),
                    "why": "那会儿数据才同步",
                },
            },
        )
    pending = [row for row in manager.list_all() if row.get("status") == "pending"]
    assert len(pending) == 1, pending
    assert f"{runtime.quiet_end_hour:02d}:00:00" in pending[0]["date"], pending
    assert "安静时段" in pending[0]["wake_why"], pending


def test_supervisor_failure_marks_failed() -> None:
    manager = _manager()
    runtime = ScheduleScheduler()
    item = _wake(manager)
    claimed = manager.mark_running(item["id"], run_id="wake-f", boot_id=runtime.boot_id)
    published = []
    with (
        patch(
            "server.app.core_tool.core.main_manager.schedule_scheduler.schedule_manager", manager
        ),
        patch(
            "server.app.core_tool.core.main_manager.schedule_scheduler.build_schedule_context",
            return_value={"now": schedule_now().isoformat()},
        ),
        patch.object(
            runtime,
            "_run_supervisor",
            return_value={"success": False, "content": "CLI 没有起来。", "response_state": "failed"},
        ),
        patch.object(
            runtime, "_publish", side_effect=lambda content, **kwargs: published.append(content)
        ),
        patch.object(runtime, "_append_run"),
    ):
        runtime._execute_wake(claimed, persisted=True)
    failed = manager.get_by_id(item["id"])
    assert failed and failed["status"] == "failed", failed
    assert "主管执行失败" in str(failed.get("execution_error")), failed
    assert "CLI 没有起来" in str(failed.get("execution_result")), failed
    assert published, published


def test_report_mode_only_reports() -> None:
    manager = _manager()
    runtime = ScheduleScheduler()
    item = manager.add(
        affairs="汇报下载进度",
        date=(schedule_now() + timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M:%S"),
        action="agent",
        agent_task="汇报下载进度",
        source="test",
        wake_mode="report",
    )
    claimed = manager.mark_running(item["id"], run_id="wake-report", boot_id=runtime.boot_id)
    published = []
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
            "server.app.core_tool.core.chat_llm.Chat_llm",
            return_value="下载还差最后一份，现在没有新情况。",
        ),
        patch.object(
            runtime,
            "_run_supervisor",
            side_effect=AssertionError("report mode must not run the supervisor"),
        ),
        patch.object(
            runtime,
            "_post_run_decision",
            return_value={"outcome": "nothing_changed", "continue_now": "", "next": None},
        ),
        patch.object(
            runtime, "_publish", side_effect=lambda content, **kwargs: published.append(content)
        ),
        patch.object(runtime, "_append_run"),
    ):
        runtime._execute_wake(claimed, persisted=True)

    assert published and "下载还差最后一份" in published[0], published
    archived = [row for row in manager.list_history() if row.get("id") == item["id"]]
    assert archived and archived[0]["status"] == "completed", archived


def test_report_mode_inferred_from_goal() -> None:
    """One user-facing wake type: "只看" in the goal skips the supervisor."""
    manager = _manager()
    runtime = ScheduleScheduler()
    item = manager.add(
        affairs="只看下载进度",
        date=(schedule_now() + timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M:%S"),
        action="agent",
        agent_task="只看下载进度，不动手",
        source="test",
    )
    claimed = manager.mark_running(item["id"], run_id="wake-inferred", boot_id=runtime.boot_id)
    published = []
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
            "server.app.core_tool.core.chat_llm.Chat_llm",
            return_value="下载还剩一份，没有新情况。",
        ),
        patch.object(
            runtime,
            "_run_supervisor",
            side_effect=AssertionError("read-only goal must not run the supervisor"),
        ),
        patch.object(
            runtime,
            "_post_run_decision",
            return_value={"outcome": "nothing_changed", "continue_now": "", "next": None},
        ),
        patch.object(
            runtime, "_publish", side_effect=lambda content, **kwargs: published.append(content)
        ),
        patch.object(runtime, "_append_run"),
    ):
        runtime._execute_wake(claimed, persisted=True)

    assert published and "下载还剩一份" in published[0], published


def test_late_and_missed_wakes() -> None:
    manager = _manager()
    runtime = ScheduleScheduler()
    late = _wake(manager, minutes=-120)
    old = _wake(manager, minutes=-int(60 * (runtime.late_grace_hours + 2)))
    started = []
    published = []
    with (
        patch(
            "server.app.core_tool.core.main_manager.schedule_scheduler.schedule_manager", manager
        ),
        patch.object(runtime, "_maybe_start_daily_analysis"),
        patch.object(runtime, "_reap_stale_runs"),
        patch.object(runtime, "_claim_and_start_wake", side_effect=lambda item, **kw: started.append((item["id"], kw))),
        patch.object(
            runtime, "_publish", side_effect=lambda content, **kwargs: published.append(content)
        ),
        patch.object(runtime, "_append_run"),
    ):
        runtime.tick()

    assert [row for row in started if row[0] == late["id"]], started
    late_call = [row for row in started if row[0] == late["id"]][0]
    assert late_call[1].get("late_minutes", 0) >= 100, late_call
    assert not [row for row in started if row[0] == old["id"]], started
    assert manager.get_by_id(old["id"]) is None, manager.list_all()
    assert any("没有执行" in text for text in published), published


def main() -> None:
    test_next_wake_is_created_with_chain()
    test_next_wake_rejects_bad_requests()
    test_chain_depth_and_nochange_limits()
    test_quiet_hours_shift_the_next_wake()
    test_supervisor_failure_marks_failed()
    test_report_mode_only_reports()
    test_report_mode_inferred_from_goal()
    test_late_and_missed_wakes()
    print("wake chain tests passed")


if __name__ == "__main__":
    main()
