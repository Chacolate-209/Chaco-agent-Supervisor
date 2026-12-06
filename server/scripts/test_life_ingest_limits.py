#!/usr/bin/env python3
"""Tests for life ingest limits, batch status, and OCR claim helpers (mocked OCR)."""

from __future__ import annotations

import io
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))


class FakeStorage:
    def __init__(self, filename: str, data: bytes):
        self.filename = filename
        self._data = data

    def read(self):
        return self._data

    def seek(self, *_a, **_k):
        return 0


def main() -> None:
    import server.app.core_tool.services.life_events.store as store
    import server.app.core_tool.services.life_events.service as service

    with tempfile.TemporaryDirectory(prefix="life_ingest_") as tmp:
        root = Path(tmp)
        store.LIFE_ROOT = root / "life"
        store.MEDIA_ROOT = store.LIFE_ROOT / "media"
        store.EVENTS_ROOT = store.LIFE_ROOT / "events"
        store.STATE_PATH = store.LIFE_ROOT / "state.json"
        store.ensure_dirs()

        # Monkeypatch OCR to deterministic
        service.ocr_image_file = lambda path, **k: "hello bill 12.5"

        # 1) happy path
        files = [FakeStorage("a.jpg", b"\xff\xd8\xff" + b"x" * 100)]
        res = service.ingest_images(files, source="test", client_batch_id="batchdemo01", event_date="2026-07-18")
        assert res["ok"] is True, res
        assert res["accepted"] == 1, res
        assert res["batch_id"] == "batchdemo01"
        assert res["event_date"] == "2026-07-18"

        # 2) invalid date
        bad = service.ingest_images(files, event_date="not-a-date")
        assert bad["ok"] is False and "event_date" in str(bad.get("error"))

        # 3) too large file
        service.MAX_BYTES_PER_FILE = 50
        big = service.ingest_images([FakeStorage("big.jpg", b"y" * 200)], client_batch_id="b2")
        assert big["accepted"] == 0
        assert any("exceeds" in e for e in big.get("errors") or [])
        service.MAX_BYTES_PER_FILE = 8 * 1024 * 1024

        # 4) heic rejected
        heic = service.ingest_images([FakeStorage("x.heic", b"abc")], client_batch_id="b3")
        assert heic["accepted"] == 0
        assert any("HEIC" in e for e in heic.get("errors") or [])

        # 5) batch status
        st = service.get_batch_status("batchdemo01", day="2026-07-18")
        assert st["ok"] and st["counts"]["total"] == 1

        # 6) OCR process
        ocr = service.process_pending_ocr("2026-07-18")
        assert ocr["processed"] >= 1 or ocr["claimed"] >= 0
        # after OCR
        events = store.load_day_events("2026-07-18")
        assert events
        assert events[0].get("ocr_status") in {"done", "failed", "running", "pending"}

        # force done check
        service.ocr_image_file = lambda path, **k: "ok text"
        # re-pending
        store.update_event("2026-07-18", events[0]["id"], {"ocr_status": "pending", "ocr_attempts": 0})
        ocr2 = service.process_pending_ocr("2026-07-18")
        assert ocr2["processed"] >= 1
        events2 = store.load_day_events("2026-07-18")
        assert events2[0].get("ocr_status") == "done"

        day_st = service.get_day_status("2026-07-18")
        assert day_st["counts"]["total"] >= 1
        assert "label" in day_st

        # 7) text ingest
        tres = service.ingest_text("午饭 35 咖啡", source="mobile_text", event_date="2026-07-18")
        assert tres["ok"] and tres["accepted"] == 1
        assert tres["items"][0]["kind"] == "text"
        empty = service.ingest_text("   ")
        assert empty["ok"] is False

    print("test_life_ingest_limits: ALL PASS")


if __name__ == "__main__":
    main()
