#!/usr/bin/env python3
"""Life structure → working-memory item mapping (wave-2 bridge, no full LLM)."""

from __future__ import annotations

import importlib.util
import sys
import tempfile
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def main() -> None:
    bridge = _load(
        REPO / "server/app/core_tool/services/life_events/memory_bridge.py",
        "life_memory_bridge_under_test",
    )

    test_date = datetime.now().strftime("%Y-%m-%d")
    items = bridge.build_working_items_from_structure(
        test_date,
        {
            "accounts": [
                {
                    "name": "星巴克",
                    "money": 32,
                    "bz": "拿铁",
                    "source_item_ids": ["ev_a"],
                }
            ],
            "diet": [{"name": "燕麦拿铁", "value": 180, "source_item_ids": ["ev_a"]}],
            "notes": [
                {"summary": "对海鲜过敏不要点", "source_item_ids": ["ev_b"]},
                {"summary": "还是喜欢燕麦拿铁", "source_item_ids": ["ev_a"]},
                {"summary": "下午在图书馆改论文", "source_item_ids": ["ev_c"]},
            ],
        },
    )
    by_type: dict = {}
    for it in items:
        by_type.setdefault(it["type"], []).append(it)

    assert any(i.get("entity", {}).get("name") == "星巴克" for i in by_type.get("entity", [])), items
    assert any(i.get("entity", {}).get("category") == "food" for i in by_type.get("entity", [])), items
    prefs = by_type.get("preference", [])
    assert any(i.get("memory_role") == "constraint" for i in prefs), prefs
    assert any(i.get("memory_role") == "preference" for i in prefs), prefs
    topics = by_type.get("topic", [])
    assert any("图书馆" in str(i.get("text") or "") for i in topics), topics
    assert all(str(i.get("source_type")) == "life_capture" for i in items)
    assert any(str(i.get("source_ref") or "").startswith("life_event:") for i in items)
    print("PASS build_working_items_from_structure mapping")

    # Fallback when structure empty but raw text events exist
    fb = bridge.build_working_items_from_structure(
        test_date,
        {"accounts": [], "diet": [], "notes": []},
        ready_events=[
            {
                "id": "n1",
                "text": "中午散步半小时",
                "time_start": "12:00",
                "time_end": "12:30",
            }
        ],
    )
    assert fb and "散步" in (fb[0].get("text") or "")
    assert fb[0].get("source_ref") == "life_event:n1"
    print("PASS fallback from ready text events")

    # Inject into the real working-memory implementation, isolated to a temp file.
    import server.app.core_tool.core.main_manager.session_entity_extractor as wmod

    with tempfile.TemporaryDirectory(prefix="wm_life_") as tmp:
        wmod.session_entity_extractor._items_file = str(Path(tmp) / "working_memory.json")
        stored = wmod.session_entity_extractor.inject_external_items(
            items,
            conversation_id=bridge.LIFE_CONVERSATION_ID,
            date_str=test_date,
        )
        assert len(stored) >= 3, stored
        listed = wmod.session_entity_extractor.list_items_for_date(
            test_date,
            conversation_id=bridge.LIFE_CONVERSATION_ID,
            statuses=["provisional"],
        )
        assert len(listed) >= 3
        assert all(x.get("source_type") == "life_capture" for x in listed)
        print("PASS inject_external_items into working_memory")

    print("test_life_memory_bridge: ALL PASS")


if __name__ == "__main__":
    main()
