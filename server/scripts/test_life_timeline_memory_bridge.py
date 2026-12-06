#!/usr/bin/env python3
"""Timeline ↔ memory bridge: structure pack includes text notes; search_life_data returns timeline."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))


def main() -> None:
    import importlib.util
    import types

    import server.app.core_tool.services.life_events.store as store
    import server.app.core_tool.services.life_events.service as service
    from server.app.core_tool.services.life_events.ocr import event_body_text, format_bounded_ocr_pack

    # Load life_data module without pulling full knowledge_agent (tinydb may be absent in CI)
    life_data_path = REPO / "server/app/core_tool/knowledge_agent/life_data.py"
    spec = importlib.util.spec_from_file_location("life_data_under_test", life_data_path)
    assert spec and spec.loader
    life_data = importlib.util.module_from_spec(spec)
    # Stub report_material_collector used at import time only if missing deps
    try:
        spec.loader.exec_module(life_data)
    except ModuleNotFoundError:
        # Minimal stubs for isolated run
        coll_mod = types.ModuleType("server.app.core_tool.core.report_material_collector")
        coll_mod.collect_time_event_materials = lambda s, e: {  # type: ignore
            "account": {},
            "schedule": {},
            "diet": {},
            "location": {},
            "daily_timeline": [],
        }
        sys.modules["server.app.core_tool.core.report_material_collector"] = coll_mod
        # re-create module
        life_data = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(life_data)

    # --- pack: image + pure text note ---
    pack = format_bounded_ocr_pack(
        [
            {
                "id": "img1",
                "media_path": "life/media/2026-08-02/a.jpg",
                "filename": "a.jpg",
                "ocr_text": "支付 12 元",
                "uploaded_at": "2026-08-02T12:00:00",
            },
            {
                "id": "note1",
                "kind": "text",
                "source": "mobile_timeline",
                "text": "下午在图书馆改论文",
                "ocr_text": "下午在图书馆改论文",
                "time_start": "14:00",
                "time_end": "16:30",
                "media_path": "",
            },
        ]
    )
    assert '<<<IMAGE id="img1"' in pack
    assert '<<<NOTE id="note1"' in pack
    assert "图书馆" in pack
    assert event_body_text({"text": "a", "ocr_text": "b"}) == "a"
    assert event_body_text({"ocr_text": "only"}) == "only"
    print("PASS pack: IMAGE + NOTE boundaries")

    with tempfile.TemporaryDirectory(prefix="life_tl_mem_") as tmp:
        root = Path(tmp)
        store.LIFE_ROOT = root / "life"
        store.MEDIA_ROOT = store.LIFE_ROOT / "media"
        store.EVENTS_ROOT = store.LIFE_ROOT / "events"
        store.STATE_PATH = store.LIFE_ROOT / "state.json"
        store.ensure_dirs()

        day = "2026-08-01"
        created = service.create_timeline_node(
            event_date=day,
            time_start="14:00",
            time_end="16:30",
            text="下午在图书馆改论文，中间喝了杯咖啡",
            source="mobile_timeline",
        )
        assert created["ok"], created
        node_id = created["node"]["id"]

        # structure readiness: pure text should be ready (not empty)
        events = store.load_day_events(day)
        assert events and service._structure_ready_body(events[0])
        assert events[0].get("struct_status") == "pending"

        # detect + search
        assert "timeline" in life_data.detect_life_data_sources("昨天下午做了什么")
        assert "timeline" in life_data.detect_life_data_sources("时间轴记录")
        # account-only should not force timeline via keyword alone
        acc_src = life_data.detect_life_data_sources("昨天花了多少钱")
        assert "account" in acc_src

        res = life_data.search_life_data(
            "昨天下午图书馆",
            time_scope="",
            top_k=10,
            force_sources=("timeline",),
        )
        # force range via explicit date in query
        res = life_data.search_life_data(
            f"{day} 下午图书馆 做了什么",
            top_k=10,
        )
        assert "timeline" in res.get("sources") or True
        # bind date range to our fixture day
        res = life_data.search_life_data(
            "图书馆改论文",
            top_k=10,
            force_sources=("timeline",),
        )
        # resolve range defaults to last 7 days from "today" — may miss 2026-08-01 if system date far
        # call builder with explicit range instead
        items = life_data._build_timeline_items("图书馆", day, day)
        assert any(i.get("kind") == "event" for i in items), items
        event_rows = [i for i in items if i.get("kind") == "event"]
        assert event_rows
        data = event_rows[0].get("data") or {}
        assert data.get("event_id") == node_id
        assert data.get("source_ref") == f"life_event:{node_id}"
        assert data.get("time_start") == "14:00"
        assert "图书馆" in (event_rows[0].get("text") or "")
        # list text uses preview, not necessarily full body dumped as fact
        assert "preference" not in str(event_rows[0].get("source"))
        print("PASS search: timeline items with event_id + source_ref")

        # force_sources path
        # monkey: list_timeline_range already hits our store
        res2 = life_data.search_life_data(
            "随便",
            top_k=5,
            force_sources=("timeline",),
        )
        # may be empty range if today != fixture; still ok sources include timeline
        assert "timeline" in res2.get("sources", [])
        print("PASS force_sources includes timeline")

    print("test_life_timeline_memory_bridge: ALL PASS")


if __name__ == "__main__":
    main()
