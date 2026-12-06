#!/usr/bin/env python3
"""Scenario tests for life event observation + multi-day preference promotion.

Loads promote.py by path to avoid full app bootstrap (dotenv etc.).
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import types
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
PROMOTE_PATH = REPO_ROOT / "server/app/core_tool/services/life_events/promote.py"


def _load_promote(tmp_data: Path):
    """Load promote module with DATA_PATH patched via fake global_params."""
    # Minimal package stubs
    for name in (
        "server",
        "server.app",
        "server.app.core_tool",
        "server.app.core_tool.core",
        "server.app.core_tool.services",
        "server.app.core_tool.services.life_events",
        "server.app.core_tool.core.global_params",
        "server.app.core_tool.core.tinydb_util",
    ):
        if name not in sys.modules:
            sys.modules[name] = types.ModuleType(name)

    gp = sys.modules["server.app.core_tool.core.global_params"]
    gp.DATA_PATH = str(tmp_data)  # type: ignore

    tinydb = sys.modules["server.app.core_tool.core.tinydb_util"]

    facts: list[dict] = []

    class FakeDb:
        def upsert_semantic_fact(self, fact):
            facts.append(dict(fact))
            return len(facts)

    tinydb.db_manager = FakeDb()  # type: ignore

    spec = importlib.util.spec_from_file_location(
        "life_events_promote_under_test",
        PROMOTE_PATH,
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    # Ensure relative imports in promote resolve to stubs
    sys.modules["life_events_promote_under_test"] = mod
    spec.loader.exec_module(mod)

    # Point candidates file under tmp
    mod._CANDIDATES_PATH = tmp_data / "life" / "pref_candidates.json"  # type: ignore
    return mod, facts, FakeDb


def _day(offset: int, base: date | None = None) -> str:
    base = base or date(2026, 7, 10)
    return (base + timedelta(days=offset)).isoformat()


def main() -> None:
    failures: list[str] = []

    with tempfile.TemporaryDirectory(prefix="life_pref_test_") as tmp:
        tmp_path = Path(tmp)
        with mock.patch.dict(
            os.environ,
            {
                "CHACO_LIFE_FACT_PROMOTE": "1",
                "CHACO_PREF_WINDOW_DAYS": "30",
                "CHACO_PREF_MIN_DAYS": "4",
                "CHACO_PREF_SOFT_NOTE_MIN_DAYS": "2",
                "CHACO_PREF_HARD_CONSTRAINT_MIN_DAYS": "1",
            },
            clear=False,
        ):
            promote_mod, facts, FakeDb = _load_promote(tmp_path)

            def entity_by_name(name: str):
                if not promote_mod._CANDIDATES_PATH.exists():
                    return None
                store = json.loads(promote_mod._CANDIDATES_PATH.read_text(encoding="utf-8"))
                for v in store.get("entities", {}).values():
                    if isinstance(v, dict) and v.get("name") == name:
                        return v
                return None

            def entity_by_kind(kind: str):
                if not promote_mod._CANDIDATES_PATH.exists():
                    return None
                store = json.loads(promote_mod._CANDIDATES_PATH.read_text(encoding="utf-8"))
                return [
                    v
                    for v in store.get("entities", {}).values()
                    if isinstance(v, dict) and v.get("kind") == kind
                ]

            # A: same day 3x Starbucks = 1 day
            day0 = _day(0)
            promote_mod.observe_structured_day(
                day0,
                {
                    "accounts": [
                        {"name": "星巴克", "money": 32, "type": 0},
                        {"name": "星巴克", "money": 18, "type": 0},
                        {"name": "星巴克", "money": 25, "type": 0},
                    ],
                    "diet": [],
                    "notes": [],
                },
            )
            ent = entity_by_name("星巴克")
            if not ent:
                failures.append("A: missing 星巴克 entity")
            elif ent.get("days") != [day0]:
                failures.append(f"A: expected days=[{day0}], got {ent.get('days')}")
            else:
                print("PASS A: same-day multi purchase → 1 day")

            # B: 3 days total < 4 → no promote
            facts.clear()
            for off in (1, 2):
                promote_mod.observe_structured_day(
                    _day(off),
                    {"accounts": [{"name": "星巴克", "money": 30, "type": 0}], "diet": [], "notes": []},
                )
            out = promote_mod.consolidate_preferences(as_of=_day(2))
            ent = entity_by_name("星巴克")
            if out.get("promoted", 0) != 0 or (ent and ent.get("status") == "promoted"):
                failures.append(f"B: should not promote at 3 days, out={out}, ent={ent}")
            else:
                print("PASS B: 3 days < 4 → no promotion", {"promoted": out.get("promoted"), "observing": out.get("observing")})

            # C: 4th day → promote routine
            facts.clear()
            promote_mod.observe_structured_day(
                _day(3),
                {"accounts": [{"name": "星巴克", "money": 30, "type": 0}], "diet": [], "notes": []},
            )
            out = promote_mod.consolidate_preferences(as_of=_day(3))
            ent = entity_by_name("星巴克")
            if not facts and not (ent and ent.get("status") == "promoted"):
                failures.append(f"C: expected promote at 4 days, out={out}, ent={ent}, facts={facts}")
            else:
                role = facts[0].get("memory_role") if facts else "routine"
                level = facts[0].get("evidence_level") if facts else "observed_aggregated"
                if facts and role != "routine":
                    failures.append(f"C: role={role}")
                if facts and level != "observed_aggregated":
                    failures.append(f"C: level={level}")
                print("PASS C: 4 days → promote", {"promoted": out.get("promoted"), "role": role, "level": level})

            # D: hard constraint 1 day
            facts.clear()
            d_hard = _day(5)
            promote_mod.observe_structured_day(
                d_hard,
                {
                    "accounts": [],
                    "diet": [],
                    "notes": [{"summary": "用户对花生过敏，不能吃花生"}],
                },
            )
            out = promote_mod.consolidate_preferences(as_of=d_hard)
            hard_ents = entity_by_kind("constraint_note")
            hard_facts = [f for f in facts if f.get("memory_role") == "constraint"]
            if not hard_facts and not (hard_ents and hard_ents[0].get("status") == "promoted"):
                failures.append(f"D: hard constraint not promoted out={out} ents={hard_ents}")
            else:
                print("PASS D: hard constraint 1 day →", (hard_facts[0].get("text") if hard_facts else hard_ents[0].get("status")))

            # E: soft pref needs 2 days
            facts.clear()
            note = {"summary": "用户喜欢喝美式咖啡"}
            promote_mod.observe_structured_day(_day(6), {"accounts": [], "diet": [], "notes": [note]})
            out1 = promote_mod.consolidate_preferences(as_of=_day(6))
            soft_facts = [f for f in facts if f.get("memory_role") == "preference"]
            soft_ents = entity_by_kind("pref_note")
            if soft_facts or (soft_ents and soft_ents[0].get("status") == "promoted"):
                failures.append(f"E1: soft pref should not promote day1, facts={soft_facts}, ents={soft_ents}")
            else:
                print("PASS E1: soft pref day1 no promote")

            facts.clear()
            promote_mod.observe_structured_day(_day(7), {"accounts": [], "diet": [], "notes": [note]})
            out2 = promote_mod.consolidate_preferences(as_of=_day(7))
            soft_facts = [f for f in facts if f.get("memory_role") == "preference"]
            soft_ents = entity_by_kind("pref_note")
            if soft_facts or (soft_ents and any(e.get("status") == "promoted" for e in soft_ents)):
                print("PASS E2: soft pref day2 promotes", out2.get("promoted"))
            else:
                failures.append(f"E2: soft pref day2 failed out={out2} ents={soft_ents}")

            # F: standards
            std = promote_mod.get_promotion_standards()
            if std.get("day_end_writes_preference_facts") is not False:
                failures.append("F: day_end should not write preference facts")
            elif std.get("min_days_routine_merchant_or_food") != 4:
                failures.append(f"F: min_days_routine expected 4 got {std.get('min_days_routine_merchant_or_food')}")
            else:
                print("PASS F: standards", {k: std[k] for k in list(std)[:5]})

            # G: food double meal same day still 1 day; 4 days promote
            facts.clear()
            for off in (10, 11, 12, 13):
                promote_mod.observe_structured_day(
                    _day(off),
                    {
                        "accounts": [],
                        "diet": [
                            {"name": "黄焖鸡", "value": 600},
                            {"name": "黄焖鸡", "value": 500},
                        ],
                        "notes": [],
                    },
                )
            out = promote_mod.consolidate_preferences(as_of=_day(13))
            food = entity_by_name("黄焖鸡")
            if not food:
                failures.append("G: missing 黄焖鸡")
            elif len(food.get("days") or []) != 4:
                failures.append(f"G: expected 4 days, got {food.get('days')}")
            elif food.get("status") != "promoted" and out.get("promoted", 0) < 1:
                failures.append(f"G: food not promoted {food} {out}")
            else:
                print("PASS G: food 4 days (double meal/day still 1) →", food.get("days"))

            # H: observe does not write facts
            facts.clear()
            n_before = len(facts)
            promote_mod.observe_structured_day(
                _day(20),
                {"accounts": [{"name": "新店", "money": 1, "type": 0}], "diet": [], "notes": []},
            )
            if len(facts) != n_before:
                failures.append("H: observe_structured_day must not write semantic facts")
            else:
                print("PASS H: day-end observe writes 0 semantic facts")

    if failures:
        print("\nFAILED:")
        for item in failures:
            print(" -", item)
        raise SystemExit(1)
    print("\nAll preference scenario tests passed.")


if __name__ == "__main__":
    main()
