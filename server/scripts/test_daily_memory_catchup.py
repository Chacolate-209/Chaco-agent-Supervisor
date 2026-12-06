#!/usr/bin/env python3
"""Calendar-day chat memory consolidation stays disabled."""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from server.app.core_tool.core.main_manager.daily_relation_extractor import DailyRelationExtractor


def main() -> None:
    extractor = DailyRelationExtractor()
    extractor._process_unprocessed_chat_records_locked = (  # type: ignore[method-assign]
        lambda: (_ for _ in ()).throw(AssertionError("daily chat extraction must not run"))
    )
    result = extractor.process_unprocessed_chat_records()
    assert result == {
        "disabled": True,
        "reason": "memory_is_committed_by_extraction_pool",
    }, result
    print("daily memory consolidation disabled test passed")


if __name__ == "__main__":
    main()
