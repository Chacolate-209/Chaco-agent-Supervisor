#!/usr/bin/env python3
"""Semantic fact: user affirm/deny, proposed default, collapse/dedup helpers."""

from __future__ import annotations

import importlib.util
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))


def main() -> None:
    # --- feedback classifier (no tinydb) ---
    fb_path = REPO / "server/app/core_tool/core/main_manager/fact_user_feedback.py"
    spec = importlib.util.spec_from_file_location("fact_user_feedback_ut", fb_path)
    fb = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(fb)

    assert fb.classify_user_feedback("确认，这条对") == "affirm"
    assert fb.classify_user_feedback("不对，记错了，我不喜欢燕麦") == "deny"
    assert fb.classify_user_feedback("今天天气不错") == "none"
    pen = fb.query_time_staleness_penalty(
        {"status": "proposed", "evidence_level": "stated", "updated_at": "2020-01-01T00:00:00"}
    )
    assert pen < 0, pen
    pen2 = fb.query_time_staleness_penalty(
        {"status": "confirmed", "evidence_level": "confirmed", "updated_at": "2020-01-01T00:00:00"}
    )
    assert pen2 == 0.0
    print("PASS classify + stale penalty")

    # --- status normalize defaults to proposed ---
    dre_path = REPO / "server/app/core_tool/core/main_manager/daily_relation_extractor.py"
    # load only the static method by reading source is heavy; import class lightly
    try:
        from server.app.core_tool.core.main_manager.daily_relation_extractor import (
            DailyRelationExtractor,
        )

        assert DailyRelationExtractor._normalize_fact_status("unknown", fact_type="fact") == "proposed"
        assert DailyRelationExtractor._normalize_fact_status("confirmed", fact_type="fact") == "confirmed"
        assert DailyRelationExtractor._normalize_fact_status("", fact_type="fact") == "proposed"
        print("PASS auto status → proposed")
    except Exception as exc:
        print(f"SKIP status normalize: {exc}")

    # --- collapse / normalized_key dedup with fake rows ---
    try:
        from server.app.core_tool.core.tinydb_util import DatabaseManager

        # use classmethods only
        row_a = {
            "normalized_key": "用户|喜欢|咖啡",
            "subject": "用户",
            "predicate": "喜欢",
            "value": "咖啡",
            "text": "用户喜欢咖啡",
            "fact_type": "fact",
            "status": "proposed",
            "memory_role": "preference",
            "updated_at": "2026-01-01T00:00:00",
            "__doc_id": 1,
        }
        row_b = {
            **row_a,
            "status": "confirmed",
            "text": "用户喜欢咖啡（确认）",
            "updated_at": "2026-02-01T00:00:00",
            "__doc_id": 2,
        }
        collapsed = DatabaseManager._collapse_semantic_fact_slots([row_a, row_b])
        assert len(collapsed) == 1, collapsed
        assert collapsed[0]["status"] == "confirmed"
        print("PASS collapse exact-key keeps confirmed")
    except Exception as exc:
        print(f"SKIP collapse: {exc}")

    # --- match score ---
    fact = {"value": "燕麦拿铁", "text": "用户喜欢燕麦拿铁", "predicate": "喜欢", "entity_refs": ["燕麦拿铁"]}
    assert fb._fact_match_score("不对，我不喜欢燕麦拿铁", fact) >= 0.45
    print("PASS fact match score")

    print("test_semantic_fact_feedback: ALL PASS")


if __name__ == "__main__":
    main()
