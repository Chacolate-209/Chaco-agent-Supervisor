from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def main() -> int:
    from server.app.core_tool.services.life_events import store
    from server.app.core_tool.services.life_events.ocr import format_bounded_ocr_pack
    from server.app.core_tool.services.life_events.schedule_bridge import (
        cancel_planned_from_node,
        list_unprocessed_badge_days,
        upsert_planned_marker,
    )
    from server.app.core_tool.services.life_events.service import list_timeline, update_timeline_node
    from server.app.core_tool.core.main_manager.schedule_manager import ScheduleManager

    tmp = Path(tempfile.mkdtemp(prefix="life-sched-"))
    store.LIFE_ROOT = tmp
    store.EVENTS_ROOT = tmp / "events"
    store.MEDIA_ROOT = tmp / "media"
    store.STATE_PATH = tmp / "state.json"
    store.ensure_dirs()

    schedule = {
        "id": "schedtest01",
        "affairs": "明早开会",
        "date": "2026-09-10 09:00:00",
        "status": "pending",
    }
    created = upsert_planned_marker(schedule)
    assert created.get("ok"), created
    node = created.get("node") or {}
    assert node.get("kind") == "planned", node
    assert node.get("schedule_status") == "planned", node
    assert "预定" in str(node.get("text_preview") or ""), node
    item_id = str(node.get("id") or "")

    listed = list_timeline("2026-09-10")
    assert listed.get("unprocessed_planned") == 1, listed

    badges = list_unprocessed_badge_days(start_date="2026-09-08", end_date="2026-09-12", backfill=False)
    assert badges.get("ok"), badges
    assert badges.get("badges", {}).get("2026-09-10") == 1, badges

    pack = format_bounded_ocr_pack(store.load_day_events("2026-09-10"))
    assert "schedtest01" not in pack and "明早开会" not in pack, pack

    filled = update_timeline_node(
        item_id,
        event_date="2026-09-10",
        text="会上确认了下周交付。",
    )
    assert filled.get("ok"), filled
    filled_node = filled.get("node") or {}
    assert filled_node.get("schedule_status") == "filled", filled_node
    listed2 = list_timeline("2026-09-10")
    assert listed2.get("unprocessed_planned") == 0, listed2
    pack2 = format_bounded_ocr_pack(store.load_day_events("2026-09-10"))
    assert "会上确认了下周交付" in pack2, pack2

    schedule2 = {
        "id": "schedtest02",
        "affairs": " orthodontist",
        "date": "2026-09-11 15:30:00",
        "status": "pending",
    }
    created2 = upsert_planned_marker(schedule2)
    nid2 = str((created2.get("node") or {}).get("id") or "")
    cancelled = cancel_planned_from_node(nid2, event_date="2026-09-11")
    assert cancelled.get("ok"), cancelled
    assert (cancelled.get("node") or {}).get("schedule_status") == "cancelled", cancelled
    badges2 = list_unprocessed_badge_days(start_date="2026-09-11", end_date="2026-09-11", backfill=False)
    assert badges2.get("badges", {}).get("2026-09-11", 0) == 0, badges2

    # A direct schedule cancellation must retire the linked timeline marker.
    schedule3 = {
        "id": "schedtest03",
        "affairs": "取消的提醒",
        "date": "2026-09-12 10:00:00",
        "status": "pending",
        "action": "reminder",
    }
    upsert_planned_marker(schedule3)
    schedule3["status"] = "cancelled"
    synced_cancel = upsert_planned_marker(schedule3)
    assert (synced_cancel.get("node") or {}).get("schedule_status") == "cancelled", synced_cancel

    # Supervisor tasks are calendar jobs, not user life-event reservations.
    agent_schedule = {
        "id": "schedtest04",
        "affairs": "整理日报",
        "date": "2026-09-12 18:00:00",
        "status": "pending",
        "action": "agent",
    }
    agent_result = upsert_planned_marker(agent_schedule)
    assert agent_result.get("reason") == "agent_schedule_has_no_timeline_marker", agent_result

    # The manager itself owns immediate projection for every public schedule
    # lifecycle entry, not just callers that remember to invoke the bridge.
    manager = ScheduleManager(str(tmp / "schedule-data"))
    managed = manager.add("经理提醒", "2026-09-13 09:00:00", action="reminder")
    managed_nodes = list_timeline("2026-09-13").get("nodes") or []
    assert any(node.get("schedule_id") == managed.get("id") for node in managed_nodes), managed_nodes
    manager.mark_cancelled(str(managed.get("id") or ""))
    cancelled_nodes = list_timeline("2026-09-13").get("nodes") or []
    assert any(
        node.get("schedule_id") == managed.get("id") and node.get("schedule_status") == "cancelled"
        for node in cancelled_nodes
    ), cancelled_nodes
    managed_agent = manager.add("定时整理", "2026-09-13 18:00:00", action="agent")
    after_agent_nodes = list_timeline("2026-09-13").get("nodes") or []
    assert not any(node.get("schedule_id") == managed_agent.get("id") for node in after_agent_nodes), after_agent_nodes

    print(json.dumps({"ok": True, "tmp": str(tmp), "filled": filled_node.get("schedule_status")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
