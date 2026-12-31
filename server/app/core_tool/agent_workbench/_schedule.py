"""Role-level scheduled tasks.

Workbench keeps a single schedule per role (``profile["schedule"]``).
A lightweight ticker wakes up on an interval, evaluates those schedules and
starts a normal workbench run with the configured message, so a scheduled task
uses exactly the same single-CLI conversation as a manual message.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

logger = logging.getLogger("AgentWorkbenchService")


def _parse_datetime(value: Any) -> Optional[datetime]:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M", "%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _parse_clock(value: Any) -> Optional[Tuple[int, int]]:
    text = str(value or "").strip()
    for fmt in ("%H:%M", "%H:%M:%S"):
        try:
            parsed = datetime.strptime(text, fmt)
            return parsed.hour, parsed.minute
        except ValueError:
            continue
    return None


class RoleScheduleMixin:
    def _role_schedule_state_path(self) -> Path:
        return self.data_root / "agent_workbench" / "role_schedule_state.json"

    def _read_role_schedule_state(self) -> Dict[str, Any]:
        path = self._role_schedule_state_path()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return {}
        return raw if isinstance(raw, dict) else {}

    def _write_role_schedule_state(self, state: Dict[str, Any]) -> None:
        path = self._role_schedule_state_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(f".{path.name}.tmp")
        temp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temp.replace(path)

    @staticmethod
    def _schedule_slot_key(
        schedule: Dict[str, Any],
        state_entry: Dict[str, Any],
        now: datetime,
    ) -> str:
        if not bool(schedule.get("enabled")):
            return ""
        schedule_type = str(schedule.get("schedule_type") or "weekly").strip().lower()
        if schedule_type == "once":
            run_at = _parse_datetime(schedule.get("run_at"))
            if not run_at or now < run_at:
                return ""
            return f"once:{run_at.isoformat()}"
        if schedule_type == "interval":
            try:
                minutes = max(5, int(schedule.get("interval_minutes") or 60))
            except (TypeError, ValueError):
                minutes = 60
            start_at = _parse_datetime(schedule.get("start_at"))
            if start_at and now < start_at:
                return ""
            last_fired = _parse_datetime(state_entry.get("last_fired_at"))
            if last_fired and now < last_fired + timedelta(minutes=minutes):
                return ""
            return f"interval:{now.strftime('%Y%m%d%H%M')}"
        clock = _parse_clock(schedule.get("time") or "09:00")
        if not clock:
            return ""
        if (now.hour, now.minute) < clock:
            return ""
        if schedule_type == "daily":
            return f"daily:{now.date().isoformat()}"
        try:
            weekday = int(schedule.get("weekday") or 0)
        except (TypeError, ValueError):
            weekday = 0
        if now.weekday() != weekday:
            return ""
        iso = now.isocalendar()
        return f"weekly:{iso[0]}-{iso[1]}"

    def run_due_role_schedules(self, *, now: Optional[datetime] = None) -> Dict[str, Any]:
        """Start a run for every role whose schedule is due.

        Public so tests and the floor refresh can force one evaluation without
        waiting for the background tick.
        """
        current = (now or datetime.now()).replace(tzinfo=None)
        lock = getattr(self, "_role_schedule_lock", None)
        if lock is None:
            lock = threading.Lock()
            self._role_schedule_lock = lock
        fired = []
        with lock:
            state = self._read_role_schedule_state()
            changed = False
            for profile in self._read_agents():
                if not isinstance(profile, dict):
                    continue
                agent_id = str(profile.get("id") or "").strip()
                schedule = profile.get("schedule")
                if not agent_id or not isinstance(schedule, dict):
                    continue
                message = str(schedule.get("message") or "").strip()
                if not message:
                    continue
                entry = state.get(agent_id) if isinstance(state.get(agent_id), dict) else {}
                key = self._schedule_slot_key(schedule, entry, current)
                if not key or str(entry.get("last_key") or "") == key:
                    continue
                payload = {
                    "agent_id": agent_id,
                    "message": message,
                    "conversation_id": str(profile.get("conversation_id") or f"role-{agent_id}").strip(),
                    "source_context": {"source": "role_schedule", "schedule_key": key},
                }
                try:
                    run = self.start_run(payload)
                except Exception as exc:
                    logger.exception("role schedule failed: %s", agent_id)
                    state[agent_id] = {
                        **entry,
                        "last_key": key,
                        "last_fired_at": current.isoformat(timespec="seconds"),
                        "error": str(exc),
                    }
                    changed = True
                    fired.append({"agent_id": agent_id, "status": "failed", "error": str(exc)})
                    continue
                state[agent_id] = {
                    "last_key": key,
                    "last_fired_at": current.isoformat(timespec="seconds"),
                    "run_id": str((run or {}).get("run_id") or ""),
                    "status": "queued",
                }
                changed = True
                fired.append({"agent_id": agent_id, "status": "queued", "run_id": str((run or {}).get("run_id") or "")})
            if changed:
                self._write_role_schedule_state(state)
        return {"now": current.isoformat(timespec="seconds"), "fired": fired}

    def start_role_schedule_scheduler(self, *, interval_seconds: Optional[float] = None) -> Dict[str, Any]:
        interval = interval_seconds
        if interval is None:
            try:
                interval = float(os.getenv("CHACO_WORKBENCH_SCHEDULE_INTERVAL_SECONDS") or "")
            except Exception:
                interval = None
        if not interval or interval <= 0:
            interval = 30.0
        interval = max(10.0, float(interval))
        self._role_schedule_interval_seconds = interval
        thread = getattr(self, "_role_schedule_thread", None)
        if thread is not None and thread.is_alive():
            return {"success": True, "running": True, "interval_seconds": interval}
        stop = getattr(self, "_role_schedule_stop", None)
        if stop is None:
            stop = threading.Event()
            self._role_schedule_stop = stop
        stop.clear()
        self._role_schedule_thread = threading.Thread(
            target=self._role_schedule_loop,
            name="agent-workbench-role-schedule",
            daemon=True,
        )
        self._role_schedule_thread.start()
        return {"success": True, "running": True, "interval_seconds": interval}

    def _role_schedule_loop(self) -> None:
        stop = self._role_schedule_stop
        while not stop.wait(self._role_schedule_interval_seconds):
            try:
                self.run_due_role_schedules()
            except Exception:
                logger.exception("role schedule tick failed")
            try:
                self.tick_base()
            except Exception:
                logger.exception("base tick failed")

    def stop_role_schedule_scheduler(self) -> Dict[str, Any]:
        thread = getattr(self, "_role_schedule_thread", None)
        stop = getattr(self, "_role_schedule_stop", None)
        if thread is None or stop is None:
            return {"success": True, "running": False}
        stop.set()
        thread.join(timeout=2)
        return {"success": True, "running": thread.is_alive()}
