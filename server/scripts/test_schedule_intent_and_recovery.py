"""Offline regressions for schedule request classification and run recovery.

Covers the four failure modes that used to be invisible in the mocked runtime
test:

1. classify: create / update / cancel, with and without an S-id;
2. the "concrete time" guardrail must not block edits or cancels;
3. an un-referenced mutation matches one candidate, asks on several, and
   never falls back to creating a new entry;
4. repeating schedules advance to the first occurrence strictly after now;
5. daily analysis retries after a failure, and only once per day on success;
6. runs orphaned by a dead process are reaped once, reported, and never
   re-run;
7. continue deduplication, the hard 3-round cap, and one schedule_run_id.
"""

from __future__ import annotations

import json
import sys
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server.app.core_tool.core.main_manager.schedule_manager import ScheduleManager
from server.app.core_tool.core.main_manager.schedule_time_parser import schedule_now
from server.app.core_tool.core.schedule_intent import classify_schedule_request


def _manager() -> ScheduleManager:
    return ScheduleManager(str(Path(tempfile.mkdtemp(prefix="schedule-intent-"))))


def _schedule_tool(manager: ScheduleManager):
    from server.app.core_tool.core.schedule_tool import run

    return run


def test_classification() -> None:
    cases = [
        ("取消 S-ab12cd 这个日程", "cancel", "S-ab12cd"),
        ("把 S-ab12cd 改到晚上七点", "update", "S-ab12cd"),
        ("取消明天下午三点的取快递", "cancel", ""),
        ("把取快递改到明天七点", "update", ""),
        ("明天下午三点提醒我取消会员", "create", ""),
        ("明天下午三点提醒我取快递", "create", ""),
        ("今天六点检查报告进度，必要时继续处理", "create", ""),
    ]
    for text, intent, reference in cases:
        request = classify_schedule_request(text)
        assert request.intent == intent, (text, request)
        assert request.reference == reference, (text, request)

    update = classify_schedule_request("把六点那个改到晚上七点")
    assert update.intent == "update", update
    assert update.update_time_text == "晚上七点", update

    wake = classify_schedule_request("今天六点检查报告进度，必要时继续处理", "wake")
    assert wake.kind == "wake", wake

    # A wake goal may contain 取消/提前; an explicit kind=wake is still a create.
    wake_with_verb = classify_schedule_request("今天六点取消过期订单，必要时继续", "wake")
    assert wake_with_verb.intent == "create", wake_with_verb
    assert wake_with_verb.kind == "wake", wake_with_verb


def test_guardrail_allows_mutations() -> None:
    from server.app.core_tool.core.task_processor import TaskProcessor

    processor = TaskProcessor()
    for query in ("取消 S-ab12cd", "把 S-ab12cd 改到晚上七点"):
        plan = processor._apply_route_guardrails_v2({"tool": "schedule", "query": query}, query)
        assert plan.get("tool") == "schedule", (query, plan)
    blocked = processor._apply_route_guardrails_v2(
        {"tool": "schedule", "query": "提醒我明天整理房间"},
        "提醒我明天整理房间",
    )
    assert blocked.get("tool") == "final_answer", blocked

    # An explicit wake whose goal contains 取消 is still a create, so the
    # concrete-time guardrail must still apply to it.
    blocked_wake = processor._apply_route_guardrails_v2(
        {"tool": "schedule", "kind": "wake", "query": "今天取消过期订单"},
        "今天取消过期订单",
    )
    assert blocked_wake.get("tool") == "final_answer", blocked_wake


def test_mutations(manager: ScheduleManager) -> None:
    now = schedule_now().replace(second=0, microsecond=0)
    tomorrow = now + timedelta(days=1)
    late = tomorrow.replace(hour=15, minute=0)
    later = tomorrow.replace(hour=16, minute=0)
    today_evening = now.replace(hour=18, minute=0)
    if today_evening <= now:
        today_evening += timedelta(days=1)
    first = manager.add(
        affairs="取快递", date=late.strftime("%Y-%m-%d %H:%M:%S"), action="reminder", source="test"
    )
    second = manager.add(
        affairs="取快递（顺路）",
        date=later.strftime("%Y-%m-%d %H:%M:%S"),
        action="reminder",
        source="test",
    )
    meeting = manager.add(
        affairs="开会", date=today_evening.strftime("%Y-%m-%d %H:%M:%S"), action="reminder", source="test"
    )

    patches = (
        patch("server.app.core_tool.core.main_manager.schedule_manager.schedule_manager", manager),
        patch("server.app.core_tool.core.main_manager.schedule_service.schedule_manager", manager),
    )
    with patches[0], patches[1]:
        run = _schedule_tool(manager)

        ambiguous = run("", "取消取快递", {})
        assert ambiguous.get("error") == "schedule_ambiguous", ambiguous
        assert len(ambiguous.get("candidates") or []) == 2, ambiguous
        assert manager.get_by_id(first["id"]) is not None, "ambiguous cancel must not mutate"

        unique = run("", "取消明天下午三点的取快递", {})
        assert unique.get("success") is True, unique
        assert manager.get_by_id(first["id"]) is None, "unique cancel should archive the entry"

        by_reference = run("", f"取消 {manager.display_id(second)}", {})
        assert by_reference.get("success") is True, by_reference
        assert manager.get_by_id(second["id"]) is None, by_reference

        moved = run("", f"把 {manager.display_id(meeting)} 改到明天上午九点", {})
        assert moved.get("success") is True, moved
        assert str((moved.get("result") or {}).get("date") or "").startswith(
            tomorrow.strftime("%Y-%m-%d") + " 09:00"
        ), moved

        matched = run("", "把开会改到明天上午十点", {})
        assert matched.get("success") is True, matched
        assert str((matched.get("result") or {}).get("date") or "").startswith(
            tomorrow.strftime("%Y-%m-%d") + " 10:00"
        ), matched

        # A date-only edit keeps the original time of day.
        day_after = tomorrow + timedelta(days=1)
        date_only = run("", f"把 {manager.display_id(meeting)} 改到后天", {})
        assert date_only.get("success") is True, date_only
        assert str((date_only.get("result") or {}).get("date") or "").startswith(
            day_after.strftime("%Y-%m-%d") + " 10:00"
        ), date_only

        # A run in flight may already have side effects: reject the mutation.
        guard = manager.add(
            affairs="正在跑的任务",
            date=(tomorrow + timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S"),
            action="agent",
            agent_task="正在跑的任务",
            source="test",
        )
        manager.mark_running(guard["id"], run_id="wake-guard", boot_id="boot-guard")
        refused = run("", f"取消 {manager.display_id(guard)}", {})
        assert refused.get("error") == "schedule_running", refused
        assert manager.get_by_id(guard["id"])["status"] == "running", manager.get_by_id(guard["id"])
        manager.mark_failed(guard["id"], "test cleanup")

        missing = run("", "取消不存在的理发", {})
        assert missing.get("error") == "schedule_not_found", missing
        pending = [row for row in manager.list_all_raw() if row.get("status") == "pending"]
        assert len(pending) == 1, pending


def test_repeat_catch_up() -> None:
    now = schedule_now()
    old = now - timedelta(days=166)
    next_weekday = ScheduleManager.next_repeat_after(
        old.replace(hour=21, minute=0),
        "weekdays",
        now=now,
    )
    assert next_weekday is not None, "weekday repeat must roll into the future"
    assert next_weekday > now, next_weekday
    assert next_weekday.weekday() < 5, next_weekday
    assert (next_weekday.hour, next_weekday.minute) == (21, 0), next_weekday

    daily = ScheduleManager.next_repeat_after(old, "daily", now=now)
    assert daily is not None and now < daily <= now + timedelta(days=1), daily

    weekly = ScheduleManager.next_repeat_after(
        old, "weekly", [now.weekday()], now=now
    )
    assert weekly is not None and weekly > now, weekly
    assert weekly.weekday() == now.weekday(), weekly

    assert ScheduleManager.next_repeat_after(old, "none", now=now) is None


def test_daily_retry_and_success() -> None:
    from server.app.core_tool.core.main_manager.schedule_scheduler import ScheduleScheduler

    runtime = ScheduleScheduler()
    runtime.daily_hour = 0
    runtime.state_path = Path(tempfile.mkdtemp(prefix="daily-state-")) / "state.json"
    runtime.state_path.parent.mkdir(parents=True, exist_ok=True)

    class SyncThread:
        def __init__(self, target=None, name=None, daemon=None, args=(), kwargs=None):
            self.target = target
            self.args = args
            self.kwargs = kwargs or {}

        def start(self):
            self.target(*self.args, **self.kwargs)

    with patch(
        "server.app.core_tool.core.main_manager.schedule_scheduler.threading.Thread",
        SyncThread,
    ), patch(
        "server.app.core_tool.core.chat_llm.Chat_llm_json",
        side_effect=RuntimeError("provider down"),
    ), patch(
        "server.app.core_tool.core.main_manager.schedule_scheduler.build_schedule_context",
        return_value={"now": schedule_now().isoformat()},
    ), patch.object(runtime, "_append_run"):
        runtime._maybe_start_daily_analysis()
        state = json.loads(runtime.state_path.read_text(encoding="utf-8"))
        assert state["daily"]["status"] == "failed", state
        assert state["daily"]["attempts"] == 1, state
        assert state["daily"].get("next_retry_at"), state

        # A retry before next_retry_at must not burn an attempt.
        runtime._maybe_start_daily_analysis()
        state = json.loads(runtime.state_path.read_text(encoding="utf-8"))
        assert state["daily"]["attempts"] == 1, state

    # Make the retry due, then let it succeed.
    state["daily"]["next_retry_at"] = (schedule_now() - timedelta(minutes=1)).isoformat()
    runtime.state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    with patch(
        "server.app.core_tool.core.main_manager.schedule_scheduler.threading.Thread",
        SyncThread,
    ), patch(
        "server.app.core_tool.core.chat_llm.Chat_llm_json",
        return_value='{"actions":[]}',
    ), patch(
        "server.app.core_tool.core.main_manager.schedule_scheduler.build_schedule_context",
        return_value={"now": schedule_now().isoformat()},
    ), patch.object(runtime, "_append_run"):
        runtime._maybe_start_daily_analysis()
        state = json.loads(runtime.state_path.read_text(encoding="utf-8"))
        assert state["daily"]["status"] == "succeeded", state
        assert state["daily"]["attempts"] == 2, state

        # Succeeded is terminal for the day.
        runtime._maybe_start_daily_analysis()
        state = json.loads(runtime.state_path.read_text(encoding="utf-8"))
        assert state["daily"]["attempts"] == 2, state


def test_stale_run_recovery() -> None:
    from server.app.core_tool.core.main_manager.schedule_scheduler import ScheduleScheduler

    manager = _manager()
    now = schedule_now().replace(second=0, microsecond=0) + timedelta(hours=1)
    row = manager.add(
        affairs="检查报告进度",
        date=now.strftime("%Y-%m-%d %H:%M:%S"),
        action="agent",
        agent_task="检查报告进度",
        source="test",
        origin_conversation_id="conv-report",
    )
    runtime = ScheduleScheduler()
    runtime.boot_id = "new-boot"
    with (
        patch("server.app.core_tool.core.main_manager.schedule_scheduler.schedule_manager", manager),
    ):
        claimed = manager.mark_running(row["id"], run_id="wake-old", boot_id="old-boot")
        assert claimed and claimed["status"] == "running", claimed
        published = []
        with patch.object(
            runtime, "_publish", side_effect=lambda content, **kwargs: published.append((content, kwargs))
        ), patch.object(runtime, "_append_run") as append:
            runtime._reap_stale_runs()
            failed = manager.get_by_id(row["id"])
            assert failed and failed["status"] == "failed", failed
            assert "未自动重试" in str(failed.get("execution_error") or ""), failed
            assert published and published[0][1]["event_type"] == "schedule_agent_result", published
            assert "检查报告进度" in published[0][0], published
            assert append.called, "interrupted run must be recorded"

            # A second tick must not publish again.
            runtime._reap_stale_runs()
            assert len(published) == 1, published

        # A live run owned by this process is left alone.
        live = manager.add(
            affairs="稍后检查",
            date=(now + timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S"),
            action="agent",
            agent_task="稍后检查",
            source="test",
        )
        manager.mark_running(live["id"], run_id="wake-live", boot_id="new-boot")
        with patch.object(runtime, "_publish") as publish_live, patch.object(runtime, "_append_run"):
            runtime._reap_stale_runs()
            assert manager.get_by_id(live["id"])["status"] == "running", manager.get_by_id(live["id"])
            assert not publish_live.called


def test_wake_rounds_and_run_id() -> None:
    from server.app.core_tool.core.main_manager.schedule_scheduler import ScheduleScheduler

    manager = _manager()
    due = schedule_now().replace(second=0, microsecond=0) - timedelta(minutes=1)
    row = manager.add(
        affairs="检查报告",
        date=due.strftime("%Y-%m-%d %H:%M:%S"),
        action="agent",
        agent_task="检查报告状态",
        source="test",
        origin_conversation_id="conv-report",
    )
    runtime = ScheduleScheduler()
    runtime.boot_id = "boot-test"
    runtime.max_rounds = 3
    calls = []
    records = []
    published = []

    def fake_supervisor(query, *, context_conversation_id=""):
        calls.append((query, context_conversation_id))
        return {"success": True, "content": f"第{len(calls)}轮结果", "response_state": "completed"}

    decisions = [
        {"outcome": "done", "continue_now": "根据已有数据生成汇总图并放入报告", "reason": "next"},
        {"outcome": "done", "continue_now": "再检查一次汇总图的配色和标注是否一致", "reason": "next"},
        {"outcome": "done", "continue_now": "继续", "reason": "next"},
    ]

    with (
        patch("server.app.core_tool.core.main_manager.schedule_scheduler.schedule_manager", manager),
        patch(
            "server.app.core_tool.core.main_manager.schedule_scheduler.build_schedule_context",
            return_value={"now": schedule_now().isoformat()},
        ),
        patch.object(runtime, "_run_supervisor", side_effect=fake_supervisor),
        patch.object(runtime, "_post_run_decision", side_effect=decisions),
        patch.object(
            runtime, "_publish", side_effect=lambda content, **kwargs: published.append((content, kwargs))
        ),
        patch.object(runtime, "_append_run", side_effect=lambda record: records.append(dict(record))),
    ):
        claimed = manager.mark_running(row["id"], run_id="wake-rounds", boot_id="boot-test")
        runtime._execute_wake(claimed, persisted=True)

    assert len(calls) == 3, calls
    assert all(context == "conv-report" for _, context in calls), calls
    published_ids = {kwargs.get("schedule_run_id") for _, kwargs in published}
    assert published_ids == {"wake-rounds"}, published
    assert rows_have_one_run_id(records), records
    assert any(r["type"] == "wake_round" for r in records), records
    assert any(r["type"] == "wake_decision" for r in records), records
    assert manager.get_by_id(row["id"]) is None, manager.list_all_raw()

    # Duplicate goal: stop after the first round and report.
    manager2 = _manager()
    row2 = manager2.add(
        affairs="检查报告",
        date=due.strftime("%Y-%m-%d %H:%M:%S"),
        action="agent",
        agent_task="检查报告状态",
        source="test",
    )
    runtime2 = ScheduleScheduler()
    runtime2.boot_id = "boot-test-2"
    calls2 = []
    published2 = []
    with (
        patch("server.app.core_tool.core.main_manager.schedule_scheduler.schedule_manager", manager2),
        patch(
            "server.app.core_tool.core.main_manager.schedule_scheduler.build_schedule_context",
            return_value={"now": schedule_now().isoformat()},
        ),
        patch.object(
            runtime2,
            "_run_supervisor",
            side_effect=lambda query, **kwargs: calls2.append(query) or {
                "success": True,
                "content": "结果",
                "response_state": "completed",
            },
        ),
        patch.object(
            runtime2,
            "_post_run_decision",
            return_value={"outcome": "done", "continue_now": "检查报告状态", "reason": "repeat"},
        ),
        patch.object(
            runtime2,
            "_publish",
            side_effect=lambda content, **kwargs: published2.append((content, kwargs)),
        ),
        patch.object(runtime2, "_append_run"),
    ):
        claimed2 = manager2.mark_running(row2["id"], run_id="wake-dup", boot_id="boot-test-2")
        runtime2._execute_wake(claimed2, persisted=True)

    assert len(calls2) == 1, calls2
    assert published2 and published2[0][0] == "结果", published2


def rows_have_one_run_id(records) -> bool:
    ids = {r.get("schedule_run_id") for r in records if r.get("type", "").startswith("wake")}
    return ids == {"wake-rounds"}


def main() -> None:
    test_classification()
    test_guardrail_allows_mutations()
    manager = _manager()
    test_mutations(manager)
    test_repeat_catch_up()
    test_daily_retry_and_success()
    test_stale_run_recovery()
    test_wake_rounds_and_run_id()
    print("schedule intent and recovery tests passed")


if __name__ == "__main__":
    main()
