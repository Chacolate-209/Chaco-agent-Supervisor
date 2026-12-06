#!/usr/bin/env python3
"""Smoke tests: OCR preprocess/boundaries + life records list (mocked stores)."""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def main() -> None:
    ocr = _load(
        REPO_ROOT / "server/app/core_tool/services/life_events/ocr.py",
        "life_ocr_under_test",
    )
    text = ocr.preprocess_ocr_text("支付成功\n\n\n￥１２.００\n*")
    assert "12" in text or "¥" in text, text
    pack = ocr.format_bounded_ocr_pack(
        [
            {"id": "a", "uploaded_at": "t1", "filename": "1.jpg", "media_path": "x/1.jpg", "ocr_text": "hello"},
            {"id": "b", "uploaded_at": "t2", "filename": "2.jpg", "media_path": "x/2.jpg", "ocr_text": "world"},
            {
                "id": "n1",
                "kind": "text",
                "source": "mobile_timeline",
                "text": "下午写代码",
                "time_start": "14:00",
                "time_end": "15:00",
                "media_path": "",
            },
        ]
    )
    assert '<<<IMAGE id="a"' in pack and '<<<END_IMAGE id="a">>>' in pack
    assert '<<<IMAGE id="b"' in pack
    assert '<<<NOTE id="n1"' in pack and "下午写代码" in pack
    print("PASS OCR: preprocess + image/note boundaries")

    # records.py needs more stubs
    for name in (
        "server",
        "server.app",
        "server.app.core_tool",
        "server.app.core_tool.core",
        "server.app.core_tool.core.global_params",
        "server.app.core_tool.core.main_manager",
        "server.app.core_tool.core.main_manager.SQLite_manage",
        "server.app.core_tool.services",
        "server.app.core_tool.services.life_events",
        "server.app.core_tool.services.life_events.store",
    ):
        if name not in sys.modules:
            sys.modules[name] = types.ModuleType(name)

    gp = sys.modules["server.app.core_tool.core.global_params"]
    gp.DIET_PATH = "/tmp/nonexistent_diet_path_for_test"  # type: ignore

    sql = sys.modules["server.app.core_tool.core.main_manager.SQLite_manage"]

    def get_account_record(conditions=None):
        # id, name, bz, time, year, month, day, type, money
        return [
            (1, "餐饮", "午饭", "2026-07-10", 2026, 7, 10, 0, 32.0),
            (2, "工资", "", "2026-07-10", 2026, 7, 10, 1, 1000.0),
        ]

    def get_account_records_by_range(start, end):
        return []

    sql.get_account_record = get_account_record  # type: ignore
    sql.get_account_records_by_range = get_account_records_by_range  # type: ignore

    store = sys.modules["server.app.core_tool.services.life_events.store"]
    store.load_day_events = lambda day: [  # type: ignore
        {
            "id": "e1",
            "filename": "pay.jpg",
            "ocr_status": "done",
            "struct_status": "done",
            "char_count": 10,
            "media_path": "media/x.jpg",
        }
    ]

    records = _load(
        REPO_ROOT / "server/app/core_tool/services/life_events/records.py",
        "life_records_under_test",
    )
    # reload dependencies already stubbed
    out = records.list_life_records(date="2026-07-10", type="all", limit=50)
    types_found = {r["type"] for r in out["records"]}
    assert "bill" in types_found, out
    assert "event" in types_found, out
    bills = [r for r in out["records"] if r["type"] == "bill"]
    assert any(r.get("direction") == "expense" for r in bills)
    assert any(r.get("direction") == "income" for r in bills)
    print("PASS records: unified bill+event list", out["summary"])

    only_bill = records.list_life_records(date="2026-07-10", type="bill")
    assert all(r["type"] == "bill" for r in only_bill["records"])
    print("PASS records: type=bill filter")

    print("\nAll OCR/records smoke tests passed.")


if __name__ == "__main__":
    main()
