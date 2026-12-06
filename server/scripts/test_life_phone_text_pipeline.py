#!/usr/bin/env python3
"""E2E smoke: simulate phone text → life ingest → day structure → DB/charts paths.

Uses an isolated future date (2099-06-15) so it does not mix with real days.
Cleans up written rows/files at the end unless --keep.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def _load_dotenv() -> None:
    env = ROOT / "server" / ".env"
    if not env.exists():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        text = line.strip()
        if not text or text.startswith("#") or "=" not in text:
            continue
        key, value = text.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--keep", action="store_true", help="do not delete test rows/files")
    parser.add_argument("--mock-llm", action="store_true", help="force mock structure JSON (no API)")
    args = parser.parse_args()
    _load_dotenv()

    from server.app.core_tool.core.global_params import DATA_PATH, DIET_PATH
    from server.app.core_tool.core.main_manager.SQLite_manage import get_account_record, init_db
    from server.app.core_tool.services.life_events import store
    from server.app.core_tool.services.life_events.service import ingest_text, run_day_structure
    import server.app.core_tool.services.life_events.structure as structure_mod

    test_day = "2099-06-15"
    account_db = Path(DATA_PATH) / "account_data.db"
    diet_file = Path(DIET_PATH) / f"{test_day}.json"
    events_file = Path(DATA_PATH) / "life" / "events" / f"{test_day}.json"

    print(f"DATA_PATH={DATA_PATH}")
    print(f"test_day={test_day}")
    init_db()

    # --- optional mock LLM ---
    used_mock = False
    original_chat = structure_mod.Chat_llm_raw

    mock_payload = {
        "accounts": [
            {
                "name": "餐饮",
                "bz": "午饭麦当劳",
                "type": 0,
                "money": 42.5,
                "year": 2099,
                "month": 6,
                "day": 15,
                "source_item_ids": [],
            },
            {
                "name": "交通",
                "bz": "地铁",
                "type": 0,
                "money": 4.0,
                "year": 2099,
                "month": 6,
                "day": 15,
                "source_item_ids": [],
            },
        ],
        "diet": [
            {
                "name": "巨无霸套餐",
                "value": 860.0,
                "date": test_day,
                "time": "12:30:00",
                "source_item_ids": [],
            }
        ],
        "notes": [
            {
                "summary": "我对花生过敏，不要花生酱",
                "source_item_ids": [],
            }
        ],
    }

    def mock_chat_llm_raw(message="", prompt="", history=None, flag=0, **kwargs):
        return json.dumps(mock_payload, ensure_ascii=False)

    if args.mock_llm:
        structure_mod.Chat_llm_raw = mock_chat_llm_raw  # type: ignore
        used_mock = True
        print("LLM=mock")
    else:
        # Probe real LLM once; fall back to mock if unavailable.
        try:
            probe = original_chat(message="只回复：pong", prompt="简短回复一个词。", flag=0)
            if "失败" in str(probe) or "未配置" in str(probe) or not str(probe).strip():
                raise RuntimeError(str(probe)[:200])
            print("LLM=real probe=", repr(str(probe)[:80]))
        except Exception as exc:
            print("LLM=real failed → mock:", exc)
            structure_mod.Chat_llm_raw = mock_chat_llm_raw  # type: ignore
            used_mock = True

    # --- 1) ingest phone-like texts ---
    samples = [
        "中午在麦当劳吃了巨无霸套餐，花了42.5元。",
        "下午坐地铁花了4块钱。",
        "备注一下：我对花生过敏，不要花生酱。",
    ]
    ingest_results = []
    for text in samples:
        result = ingest_text(
            text,
            source="mobile_test",
            event_date=test_day,
        )
        ingest_results.append(result)
        item = result.get("item") or result.get("node") or {}
        print(
            "INGEST",
            "ok=" + str(result.get("ok")),
            "accepted=",
            result.get("accepted"),
            "id=",
            item.get("id"),
            "text=",
            text[:40],
        )

    assert events_file.exists(), f"events file missing: {events_file}"
    events = json.loads(events_file.read_text(encoding="utf-8"))
    assert isinstance(events, list) and len(events) >= 3, events
    print(f"EVENTS_FILE {events_file} count={len(events)}")

    # --- 2) day structure ---
    before_accounts = get_account_record({"year": 2099, "month": 6, "day": 15}) or []
    before_diet = []
    if diet_file.exists():
        before_diet = json.loads(diet_file.read_text(encoding="utf-8")) or []

    struct = run_day_structure(test_day, force=True)
    print("STRUCTURE", json.dumps({k: struct.get(k) for k in (
        "ok", "event_date", "items", "accounts_written", "diet_written", "notes", "skipped_empty"
    )}, ensure_ascii=False))
    if struct.get("promote"):
        print("PROMOTE", json.dumps(struct.get("promote"), ensure_ascii=False)[:400])
    if struct.get("memory_bridge"):
        print("MEMORY_BRIDGE", json.dumps(struct.get("memory_bridge"), ensure_ascii=False)[:500])

    assert struct.get("ok") is True, struct

    # --- 3) account DB ---
    after_accounts = get_account_record({"year": 2099, "month": 6, "day": 15}) or []
    new_accounts = len(after_accounts) - len(before_accounts)
    print(f"ACCOUNT_DB new_rows={new_accounts} total_on_day={len(after_accounts)}")
    for row in after_accounts[-5:]:
        # sqlite row: id,name,bz,time,year,month,day,type,money
        print("  account", row)

    # --- 4) diet file ---
    after_diet = []
    if diet_file.exists():
        after_diet = json.loads(diet_file.read_text(encoding="utf-8")) or []
    new_diet = len(after_diet) - len(before_diet)
    print(f"DIET_FILE {diet_file} new_rows={new_diet} total={len(after_diet)}")
    for row in after_diet[-5:]:
        print("  diet", row)
    # Meal without explicit kcal should still get a model-estimated reference > 0.
    estimated_meals = [
        r for r in after_diet
        if "巨无霸" in str((r or {}).get("name") or "")
    ]
    if estimated_meals:
        kcal = float(estimated_meals[-1].get("value") or 0)
        print(
            "DIET_ESTIMATE",
            "kcal=",
            kcal,
            "estimated=",
            estimated_meals[-1].get("estimated"),
            "source=",
            estimated_meals[-1].get("source"),
        )
        if kcal <= 0:
            print("WARN: diet kcal still 0 after structure (model should estimate)")

    # --- 5) charts path (same stores the UI reads) ---
    from server.app.core_tool.core.main_manager.SQLite_manage import get_account_records_by_range
    from server.app.core_tool.services.diet_utils import get_diet_records

    chart_accounts = get_account_records_by_range(test_day, test_day)
    chart_diet = get_diet_records(test_day)
    print(f"CHARTS_SOURCE accounts={len(chart_accounts)} diet={len(chart_diet)}")

    # --- 6) semantic facts / promote observability (best-effort) ---
    try:
        from server.app.core_tool.core.tinydb_util import db_manager

        facts = db_manager.list_semantic_facts(limit=20, time_scope=None, sort_by="created_at")
        # look for peanut allergy note influence if promoted
        allergy_hits = [
            f for f in facts
            if "花生" in str(f.get("text") or "") or "过敏" in str(f.get("text") or "")
        ]
        print(f"SEMANTIC_FACTS sample_total_listed={len(facts)} allergy_related={len(allergy_hits)}")
        for f in allergy_hits[:3]:
            print("  fact", f.get("state") or f.get("status"), (f.get("text") or "")[:80])
    except Exception as exc:
        print("SEMANTIC_FACTS skip:", exc)

    # success criteria
    ok_write = int(struct.get("accounts_written") or 0) > 0 or new_accounts > 0
    ok_diet = int(struct.get("diet_written") or 0) > 0 or new_diet > 0
    print("RESULT", {
        "used_mock_llm": used_mock,
        "accounts_ok": ok_write,
        "diet_ok": ok_diet,
        "events_ok": True,
        "charts_accounts": len(chart_accounts),
        "charts_diet": len(chart_diet),
    })

    # cleanup
    if not args.keep:
        # delete diet file for test day if we created/appended — rewrite without test foods if mixed
        if diet_file.exists():
            kept = [r for r in after_diet if "巨无霸" not in str((r or {}).get("name") or "")]
            if kept:
                diet_file.write_text(json.dumps(kept, ensure_ascii=False, indent=2), encoding="utf-8")
            else:
                diet_file.unlink(missing_ok=True)
        # delete account rows for test day
        if account_db.exists():
            conn = sqlite3.connect(str(account_db))
            try:
                conn.execute(
                    "DELETE FROM account_data WHERE year=? AND month=? AND day=?",
                    (2099, 6, 15),
                )
                conn.commit()
            finally:
                conn.close()
        if events_file.exists():
            events_file.unlink()
        print("CLEANUP done for", test_day)
    else:
        print("KEEP artifacts for", test_day)

    structure_mod.Chat_llm_raw = original_chat  # type: ignore

    if not (ok_write and ok_diet):
        print("PIPELINE_PARTIAL_OR_FAILED")
        return 1
    print("PIPELINE_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
