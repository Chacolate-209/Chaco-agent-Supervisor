"""Independent day-end life structure scheduler (not bound to daily report).

Settles **yesterday** (and older pending days) once per local calendar day.
Default fire time: 00:30 Asia/Shanghai (overridable via env).
Also catch-up on process start if yesterday is still pending.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from datetime import date, datetime, timedelta
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

_thread: Optional[threading.Thread] = None
_stop = threading.Event()
_lock = threading.Lock()


def _tz_name() -> str:
    return str(os.getenv("CHACO_LIFE_STRUCTURE_TZ", "Asia/Shanghai")).strip() or "Asia/Shanghai"


def _hour_minute() -> tuple[int, int]:
    raw = str(os.getenv("CHACO_LIFE_STRUCTURE_AT", "00:30")).strip() or "00:30"
    try:
        parts = raw.split(":")
        return max(0, min(23, int(parts[0]))), max(0, min(59, int(parts[1] if len(parts) > 1 else 0)))
    except Exception:
        return 0, 30


def _now_local() -> datetime:
    try:
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo(_tz_name()))
    except Exception:
        try:
            from pytz import timezone

            return datetime.now(timezone(_tz_name()))
        except Exception:
            return datetime.now()


def _seconds_until_next_fire() -> float:
    now = _now_local()
    hour, minute = _hour_minute()
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if now >= target:
        target = target + timedelta(days=1)
    return max(5.0, (target - now).total_seconds())


def run_structure_job(*, reason: str = "scheduled") -> Dict[str, Any]:
    """Structure past days, then consolidate multi-day preference candidates."""
    with _lock:
        from server.app.core_tool.services.life_events.service import (
            run_pending_structure_up_to_yesterday,
        )
        from server.app.core_tool.services.life_events.promote import consolidate_preferences

        logger.info("life structure job start reason=%s", reason)
        structure_result = run_pending_structure_up_to_yesterday()
        try:
            promote_result = consolidate_preferences()
        except Exception as prom_exc:
            logger.exception("life preference consolidate failed")
            promote_result = {"ok": False, "error": str(prom_exc)}
        result = {
            "ok": True,
            "reason": reason,
            "structure": structure_result if isinstance(structure_result, dict) else {"result": structure_result},
            "preferences": promote_result,
        }
        logger.info("life structure job done reason=%s result=%s", reason, result)
        return result


def _loop() -> None:
    # Startup catch-up: if process was down over midnight, settle pending past days.
    try:
        run_structure_job(reason="startup_catchup")
    except Exception:
        logger.exception("life structure startup catch-up failed")

    while not _stop.is_set():
        delay = _seconds_until_next_fire()
        logger.info("life structure next fire in %.0fs", delay)
        if _stop.wait(delay):
            break
        try:
            run_structure_job(reason="daily")
        except Exception:
            logger.exception("life structure daily job failed")


def start_life_structure_scheduler() -> None:
    global _thread
    if _thread is not None and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="life-structure-scheduler", daemon=True)
    _thread.start()
    logger.info(
        "life structure scheduler started tz=%s at=%s:%02d",
        _tz_name(),
        *_hour_minute(),
    )


def stop_life_structure_scheduler() -> None:
    _stop.set()
    global _thread
    if _thread is not None:
        _thread.join(timeout=2.0)
        _thread = None
