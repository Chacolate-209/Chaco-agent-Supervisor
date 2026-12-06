from __future__ import annotations

import json
import time
from pathlib import Path
from threading import Lock
from typing import Any, Dict

from .storage import TopicNewsStorage, write_json


class SourceHealthRegistry:
    """Small persistent circuit breaker for unreliable external sources."""

    def __init__(self, storage: TopicNewsStorage | None = None) -> None:
        self.storage = storage or TopicNewsStorage()
        self.path = self.storage.cache_dir / "source_health.json"
        self._lock = Lock()

    def should_skip(self, source: str) -> tuple[bool, str]:
        with self._lock:
            record = self._load().get(str(source), {})
            until = float(record.get("cooldown_until") or 0.0)
            if until > time.time():
                seconds = max(1, int(until - time.time()))
                return True, f"circuit open for {seconds}s after repeated failures"
        return False, ""

    def record_success(self, source: str, *, elapsed_ms: int) -> None:
        self._record(source, ok=True, elapsed_ms=elapsed_ms, error="")

    def record_failure(self, source: str, *, elapsed_ms: int, error: str) -> None:
        self._record(source, ok=False, elapsed_ms=elapsed_ms, error=error)

    def _record(self, source: str, *, ok: bool, elapsed_ms: int, error: str) -> None:
        key = str(source or "").strip()
        if not key:
            return
        with self._lock:
            rows = self._load()
            previous = dict(rows.get(key) or {})
            failures = 0 if ok else int(previous.get("consecutive_failures") or 0) + 1
            # Only open after two failures; the first one can be a transient
            # proxy/network hiccup.  Back off up to one hour.
            cooldown = 0.0
            if failures >= 2:
                cooldown = time.time() + min(3600, 300 * (2 ** (failures - 2)))
            rows[key] = {
                "last_checked_at": int(time.time()),
                "last_ok": bool(ok),
                "last_elapsed_ms": max(0, int(elapsed_ms)),
                "last_error": str(error or "")[:500],
                "consecutive_failures": failures,
                "cooldown_until": cooldown,
            }
            write_json(self.path, rows)

    def _load(self) -> Dict[str, Dict[str, Any]]:
        if not self.path.exists():
            return {}
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
            return dict(payload) if isinstance(payload, dict) else {}
        except Exception:
            return {}


source_health_registry = SourceHealthRegistry()
