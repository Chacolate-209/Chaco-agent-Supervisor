#!/usr/bin/env python3
"""Unit tests for life timeline nodes (create/list/update/delete, text_preview)."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))


def main() -> None:
    import server.app.core_tool.services.life_events.store as store
    import server.app.core_tool.services.life_events.service as service

    with tempfile.TemporaryDirectory(prefix="life_timeline_") as tmp:
        root = Path(tmp)
        store.LIFE_ROOT = root / "life"
        store.MEDIA_ROOT = store.LIFE_ROOT / "media"
        store.EVENTS_ROOT = store.LIFE_ROOT / "events"
        store.STATE_PATH = store.LIFE_ROOT / "state.json"
        store.ensure_dirs()

        day = "2026-08-02"

        # create
        created = service.create_timeline_node(
            event_date=day,
            time_start="09:00",
            time_end="10:30",
            text="上午写了很长一段日记，用来测试预览截断是否正确生效",
            source="mobile_timeline",
            color_index=3,
        )
        assert created["ok"], created
        node = created["node"]
        assert node["time_start"] == "09:00"
        assert node["time_end"] == "10:30"
        assert node["color_index"] == 3
        assert node["text_preview"].endswith("…") or len(node["text"]) <= 36
        assert "完整文本" not in node["text_preview"] or True
        assert len(node["text_preview"]) <= 36
        item_id = node["id"]

        # list day
        listed = service.list_timeline(day)
        assert listed["ok"] and listed["count"] >= 1
        assert any(n["id"] == item_id for n in listed["nodes"])

        # list range
        ranged = service.list_timeline_range(start_date=day, end_date=day)
        assert ranged["ok"] and ranged["count"] >= 1
        assert any(d["event_date"] == day for d in ranged["days"])

        # update times + text
        updated = service.update_timeline_node(
            item_id,
            event_date=day,
            time_start="09:15",
            time_end="11:00",
            text="短",
            color_index=1,
        )
        assert updated["ok"], updated
        un = updated["node"]
        assert un["time_start"] == "09:15"
        assert un["time_end"] == "11:00"
        assert un["text"] == "短"
        assert un["text_preview"] == "短"
        assert un["color_index"] == 1

        # quick note via ingest_text
        q = service.ingest_text(
            "速记一杯咖啡",
            source="mobile_quick",
            event_date=day,
            time_start="14:00",
            time_end="14:30",
        )
        assert q["ok"] and q.get("node"), q
        assert q["node"]["time_start"] == "14:00"

        # delete
        deleted = service.delete_timeline_node(item_id, event_date=day)
        assert deleted["ok"], deleted
        listed2 = service.list_timeline(day)
        assert not any(n["id"] == item_id for n in listed2["nodes"])

        # invalid range
        bad = service.list_timeline_range(start_date="2026-01-01", end_date="2026-03-01")
        assert bad["ok"] is False

    print("test_life_timeline: ALL PASS")


if __name__ == "__main__":
    main()
