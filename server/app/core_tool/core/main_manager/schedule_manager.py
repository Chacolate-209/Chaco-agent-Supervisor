"""
ScheduleManager - unified persistence layer for schedule records.
"""

from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import datetime, timedelta
from typing import List, Optional

from .schedule_time_parser import schedule_now


class ScheduleManager:
    STATUS_PENDING = "pending"
    STATUS_RUNNING = "running"
    STATUS_COMPLETED = "completed"
    STATUS_FAILED = "failed"
    STATUS_CANCELLED = "cancelled"
    STATUS_EXPIRED = "expired"

    VALID_STATUSES = {
        STATUS_PENDING,
        STATUS_RUNNING,
        STATUS_COMPLETED,
        STATUS_FAILED,
        STATUS_CANCELLED,
        STATUS_EXPIRED,
    }
    VALID_ACTIONS = {"reminder", "agent"}
    VALID_KINDS = {"schedule", "wake"}
    VALID_REPEAT_TYPES = {"none", "daily", "weekly", "weekdays", "weekends"}
    VALID_PRIORITIES = {"high", "normal", "low"}

    def __init__(self, data_path: str):
        self.file_path = os.path.join(data_path, "schedules.json")
        self.history_path = os.path.join(data_path, "schedules_history.json")
        self._lock = threading.RLock()
        self._ensure_file(self.file_path)
        self._ensure_file(self.history_path)
        self._migrate_storage()

    def _ensure_file(self, file_path: str) -> None:
        os.makedirs(os.path.dirname(file_path), exist_ok=True)
        if not os.path.exists(file_path):
            with open(file_path, "w", encoding="utf-8") as f:
                json.dump([], f, ensure_ascii=False, indent=2)

    def _load_raw_file(self, file_path: str):
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            return []

    def _migrate_file(self, file_path: str) -> None:
        raw_payload = self._load_raw_file(file_path)
        changed = not isinstance(raw_payload, list)
        raw_items = raw_payload if isinstance(raw_payload, list) else []
        normalized: List[dict] = []
        for item in raw_items:
            record = self._normalize_schedule(item)
            if record:
                normalized.append(record)
            else:
                changed = True
        if normalized != raw_items:
            changed = True
        if changed:
            self._write_file(file_path, normalized)

    def _migrate_storage(self) -> None:
        with self._lock:
            self._migrate_file(self.file_path)
            self._migrate_file(self.history_path)

    def _read_file(self, file_path: str) -> List[dict]:
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                payload = json.load(f)
            if not isinstance(payload, list):
                return []
            normalized: List[dict] = []
            for item in payload:
                record = self._normalize_schedule(item)
                if record:
                    normalized.append(record)
            return normalized
        except (FileNotFoundError, json.JSONDecodeError):
            return []

    def _write_file(self, file_path: str, payload: List[dict]) -> None:
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)

    def _read(self) -> List[dict]:
        return self._read_file(self.file_path)

    def _write(self, schedules: List[dict]) -> None:
        self._write_file(self.file_path, schedules)

    def _read_history(self) -> List[dict]:
        return self._read_file(self.history_path)

    def _write_history(self, history: List[dict]) -> None:
        self._write_file(self.history_path, history)

    @staticmethod
    def _normalize_weekdays(value) -> List[int]:
        if value is None:
            return []
        if isinstance(value, str):
            source = [part.strip() for part in value.split(",")]
        elif isinstance(value, (list, tuple, set)):
            source = list(value)
        else:
            source = [value]

        weekdays: List[int] = []
        for item in source:
            try:
                weekday = int(item)
            except (TypeError, ValueError):
                continue
            if 0 <= weekday <= 6 and weekday not in weekdays:
                weekdays.append(weekday)
        weekdays.sort()
        return weekdays

    @staticmethod
    def _parse_datetime(value: str | None) -> Optional[datetime]:
        if not isinstance(value, str):
            return None
        raw = value.strip()
        if not raw:
            return None
        for fmt in (
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d %H:%M",
            "%Y/%m/%d %H:%M:%S",
            "%Y/%m/%d %H:%M",
            "%Y-%m-%d",
            "%Y/%m/%d",
        ):
            try:
                return datetime.strptime(raw, fmt)
            except ValueError:
                continue
        try:
            return datetime.fromisoformat(raw.replace("Z", ""))
        except ValueError:
            pass
        return None

    @staticmethod
    def _string_or_none(value) -> Optional[str]:
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    def _normalize_schedule(self, schedule: dict | None) -> Optional[dict]:
        if not isinstance(schedule, dict):
            return None

        affairs = self._string_or_none(
            schedule.get("affairs")
            or schedule.get("content")
            or schedule.get("task")
            or schedule.get("text")
        )
        date = self._string_or_none(schedule.get("date") or schedule.get("datetime"))
        if not affairs or not date:
            return None

        parsed_date = self._parse_datetime(date)
        if parsed_date is None:
            return None

        repeat_type = str(
            schedule.get("repeat_type")
            if schedule.get("repeat_type") is not None
            else schedule.get("repeatType") or "none"
        ).strip().lower()
        if repeat_type not in self.VALID_REPEAT_TYPES:
            repeat_type = "none"

        repeat_weekdays = self._normalize_weekdays(
            schedule.get("repeat_weekdays")
            if schedule.get("repeat_weekdays") is not None
            else schedule.get("repeatWeekdays")
        )
        if repeat_type == "weekly":
            if not repeat_weekdays:
                repeat_weekdays = [parsed_date.weekday()]
        else:
            repeat_weekdays = []

        raw_kind = str(schedule.get("kind") or "").strip().lower()
        action = str(
            schedule.get("action")
            or schedule.get("schedule_action")
            or schedule.get("action_type")
            or "reminder"
        ).strip().lower()
        if raw_kind in self.VALID_KINDS:
            action = "agent" if raw_kind == "wake" else "reminder"
        if action not in self.VALID_ACTIONS:
            action = "reminder"
        kind = "wake" if action == "agent" else "schedule"

        agent_target = self._string_or_none(
            schedule.get("agent_target")
            or schedule.get("agentTarget")
            or schedule.get("target")
        )
        agent_task = self._string_or_none(
            schedule.get("agent_task")
            or schedule.get("agentTask")
        )
        if action == "agent":
            agent_target = agent_target or "task_processor"
            agent_task = agent_task or affairs
        else:
            agent_target = None
            agent_task = None

        try:
            remind_before_minutes = int(schedule.get("remind_before_minutes", 30))
        except (TypeError, ValueError):
            remind_before_minutes = 30
        if remind_before_minutes < 0:
            remind_before_minutes = 0

        priority = str(schedule.get("priority") or "normal").strip().lower()
        if priority not in self.VALID_PRIORITIES:
            priority = "normal"

        status = str(schedule.get("status") or self.STATUS_PENDING).strip().lower()
        if status not in self.VALID_STATUSES:
            status = self.STATUS_PENDING

        tags = schedule.get("tags") if isinstance(schedule.get("tags"), list) else []
        reminded_at = self._string_or_none(schedule.get("reminded_at"))
        execution_started_at = self._string_or_none(schedule.get("execution_started_at"))
        execution_finished_at = self._string_or_none(schedule.get("execution_finished_at"))
        execution_error = self._string_or_none(schedule.get("execution_error"))
        execution_result = self._string_or_none(schedule.get("execution_result"))
        execution_boot_id = self._string_or_none(schedule.get("execution_boot_id"))
        execution_heartbeat_at = self._string_or_none(schedule.get("execution_heartbeat_at"))
        run_id = self._string_or_none(schedule.get("run_id"))
        origin_conversation_id = self._string_or_none(
            schedule.get("origin_conversation_id")
            or schedule.get("conversation_id")
        )
        try:
            wake_depth = max(0, int(schedule.get("wake_depth") or 0))
        except (TypeError, ValueError):
            wake_depth = 0

        return {
            "id": self._string_or_none(schedule.get("id")) or uuid.uuid4().hex[:12],
            "affairs": affairs,
            "date": parsed_date.strftime("%Y-%m-%d %H:%M:%S"),
            "repeat_type": repeat_type,
            "repeat_weekdays": repeat_weekdays,
            "kind": kind,
            "action": action,
            "agent_target": agent_target,
            "agent_task": agent_task,
            "remind_before_minutes": remind_before_minutes,
            "priority": priority,
            "status": status,
            "notified": bool(reminded_at),
            "source": self._string_or_none(schedule.get("source")) or "manual",
            "tags": [str(tag).strip() for tag in tags if str(tag).strip()],
            "created_at": self._string_or_none(schedule.get("created_at")) or schedule_now().isoformat(),
            "completed_at": self._string_or_none(schedule.get("completed_at")),
            "reminded_at": reminded_at,
            "execution_started_at": execution_started_at,
            "execution_finished_at": execution_finished_at,
            "execution_error": execution_error,
            "execution_result": execution_result,
            "execution_boot_id": execution_boot_id,
            "execution_heartbeat_at": execution_heartbeat_at,
            "run_id": run_id,
            "origin_conversation_id": origin_conversation_id,
            "wake_chain_id": self._string_or_none(schedule.get("wake_chain_id")),
            "wake_depth": wake_depth,
            "wake_why": self._string_or_none(schedule.get("wake_why")),
            "wake_mode": ("report" if str(schedule.get("wake_mode") or "").strip().lower() == "report" else "execute"),
            "rolled_over_at": self._string_or_none(schedule.get("rolled_over_at")),
            "archived_at": self._string_or_none(schedule.get("archived_at")),
        }

    def _build_schedule(
        self,
        *,
        affairs: str,
        date: str,
        repeat_type: str = "none",
        repeat_weekdays: Optional[List[int]] = None,
        action: str = "reminder",
        agent_target: Optional[str] = None,
        agent_task: Optional[str] = None,
        remind_before_minutes: int = 30,
        priority: str = "normal",
        tags: Optional[List[str]] = None,
        source: str = "manual",
        origin_conversation_id: Optional[str] = None,
        wake_chain_id: Optional[str] = None,
        wake_depth: int = 0,
        wake_why: Optional[str] = None,
        wake_mode: str = "execute",
    ) -> dict:
        record = {
            "id": uuid.uuid4().hex[:12],
            "affairs": affairs,
            "date": date,
            "repeat_type": repeat_type,
            "repeat_weekdays": repeat_weekdays or [],
            "kind": "wake" if action == "agent" else "schedule",
            "action": action,
            "agent_target": agent_target,
            "agent_task": agent_task,
            "remind_before_minutes": remind_before_minutes,
            "priority": priority,
            "status": self.STATUS_PENDING,
            "source": source,
            "tags": tags or [],
            "created_at": schedule_now().isoformat(),
            "completed_at": None,
            "reminded_at": None,
            "execution_started_at": None,
            "execution_finished_at": None,
            "execution_error": None,
            "execution_result": None,
            "execution_boot_id": None,
            "execution_heartbeat_at": None,
            "run_id": None,
            "origin_conversation_id": origin_conversation_id,
            "wake_chain_id": wake_chain_id,
            "wake_depth": int(wake_depth or 0),
            "wake_why": wake_why,
            "wake_mode": "report" if str(wake_mode or "").strip().lower() == "report" else "execute",
            "rolled_over_at": None,
            "archived_at": None,
        }
        normalized = self._normalize_schedule(record)
        if not normalized:
            raise ValueError("Invalid schedule payload.")
        return normalized

    def _archive_to_history(self, schedule: dict) -> None:
        history = self._read_history()
        archived = dict(schedule)
        archived["archived_at"] = archived.get("archived_at") or schedule_now().isoformat()
        history.append(archived)
        history = history[-500:]
        self._write_history(history)

    def add(
        self,
        affairs: str,
        date: str,
        repeat_type: str = "none",
        repeat_weekdays: Optional[List[int]] = None,
        action: str = "reminder",
        agent_target: Optional[str] = None,
        agent_task: Optional[str] = None,
        remind_before_minutes: int = 30,
        priority: str = "normal",
        tags: Optional[List[str]] = None,
        source: str = "manual",
        origin_conversation_id: Optional[str] = None,
        wake_chain_id: Optional[str] = None,
        wake_depth: int = 0,
        wake_why: Optional[str] = None,
        wake_mode: str = "execute",
    ) -> dict:
        schedule = self._build_schedule(
            affairs=affairs,
            date=date,
            repeat_type=repeat_type,
            repeat_weekdays=repeat_weekdays,
            action=action,
            agent_target=agent_target,
            agent_task=agent_task,
            remind_before_minutes=remind_before_minutes,
            priority=priority,
            tags=tags,
            source=source,
            origin_conversation_id=origin_conversation_id,
            wake_chain_id=wake_chain_id,
            wake_depth=wake_depth,
            wake_why=wake_why,
            wake_mode=wake_mode,
        )
        with self._lock:
            schedules = self._read()
            schedules.append(schedule)
            self._write(schedules)
        self._sync_timeline_marker(schedule)
        return schedule

    @staticmethod
    def _sync_timeline_marker(schedule: dict) -> None:
        """Keep the reminder projection in the life timeline current.

        The timeline is only for user-facing reminder reservations.  Agent
        schedules deliberately have no timeline node.
        """
        try:
            from server.app.core_tool.services.life_events.schedule_bridge import (
                upsert_planned_marker,
            )

            upsert_planned_marker(schedule)
        except Exception:
            # A schedule must remain usable even if the optional timeline
            # projection cannot be written.
            pass

    def list_all(self) -> List[dict]:
        with self._lock:
            schedules = self._read()
        active = [
            item
            for item in schedules
            if item.get("status") in {self.STATUS_PENDING, self.STATUS_RUNNING, self.STATUS_FAILED}
        ]
        active.sort(key=lambda item: item.get("date", ""))
        return active

    def list_all_raw(self) -> List[dict]:
        with self._lock:
            schedules = self._read()
        schedules.sort(key=lambda item: item.get("date", ""))
        return schedules

    def get_by_id(self, schedule_id: str) -> Optional[dict]:
        with self._lock:
            schedules = self._read()
        for schedule in schedules:
            if schedule.get("id") == schedule_id:
                return schedule
        return None

    @staticmethod
    def display_id(schedule: dict | str) -> str:
        raw = schedule.get("id") if isinstance(schedule, dict) else schedule
        text = str(raw or "").strip()
        return f"S-{text[:6]}" if text else "S-?"

    def resolve_reference(self, reference: str) -> Optional[dict]:
        """Resolve a full id or the compact S-xxxxxx id shown to the supervisor."""
        raw = str(reference or "").strip().lower()
        if raw.startswith("s-"):
            raw = raw[2:]
        elif raw.startswith("s") and len(raw) > 1:
            raw = raw[1:]
        raw = raw.strip(" _-#[]()（）")
        if not raw:
            return None
        matches = [
            item
            for item in self.list_all_raw()
            if str(item.get("id") or "").lower() == raw
            or str(item.get("id") or "").lower().startswith(raw)
        ]
        return matches[0] if len(matches) == 1 else None

    def render_pending_today_brief(self, limit: int = 10) -> str:
        now = schedule_now()
        rows: List[str] = []
        for item in self.list_today():
            if item.get("status") != self.STATUS_PENDING:
                continue
            when = self._parse_datetime(item.get("date"))
            if when is None or when < now:
                continue
            label = "计划唤醒" if item.get("kind") == "wake" else "日程"
            affair = " ".join(str(item.get("affairs") or "日程").split())
            if len(affair) > 40:
                affair = affair[:39].rstrip() + "…"
            rows.append(
                f"- {self.display_id(item)} {when.strftime('%H:%M')} {label} · {affair}"
            )
            if len(rows) >= max(1, int(limit)):
                break
        if not rows:
            return "今日尚未触发的日程：无"
        return "今日尚未触发的日程（调整/取消：引用 S-编号，或说明时间与事项）：\n" + "\n".join(rows)

    def list_today(self) -> List[dict]:
        today = schedule_now().strftime("%Y-%m-%d")
        return [item for item in self.list_all() if item.get("date", "").startswith(today)]

    def list_upcoming(self, hours: float = 24) -> List[dict]:
        now = schedule_now()
        cutoff = now + timedelta(hours=hours)
        result = []
        for schedule in self.list_all():
            schedule_time = self._parse_datetime(schedule.get("date"))
            if schedule_time and now <= schedule_time <= cutoff:
                result.append(schedule)
        return result

    def list_history(self, limit: int = 50) -> List[dict]:
        with self._lock:
            history = self._read_history()
        history.sort(
            key=lambda item: item.get("completed_at") or item.get("archived_at") or "",
            reverse=True,
        )
        return history[:limit]

    def update(self, schedule_id: str, updates: dict) -> Optional[dict]:
        if not isinstance(updates, dict):
            return None
        protected_keys = {"id", "created_at"}
        with self._lock:
            schedules = self._read()
            for index, schedule in enumerate(schedules):
                if schedule.get("id") != schedule_id:
                    continue
                merged = dict(schedule)
                for key, value in updates.items():
                    if key not in protected_keys:
                        merged[key] = value
                normalized = self._normalize_schedule(merged)
                if not normalized:
                    raise ValueError("Invalid schedule update payload.")
                schedules[index] = normalized
                self._write(schedules)
                result = normalized
                break
            else:
                result = None
        if result is not None:
            self._sync_timeline_marker(result)
            return result
        return None

    def mark_reminded(self, schedule_id: str) -> Optional[dict]:
        return self.update(schedule_id, {"reminded_at": schedule_now().isoformat()})

    def mark_rolled_over(self, schedule_id: str) -> Optional[dict]:
        return self.update(schedule_id, {"rolled_over_at": schedule_now().isoformat()})

    def mark_running(
        self,
        schedule_id: str,
        *,
        run_id: Optional[str] = None,
        boot_id: Optional[str] = None,
    ) -> Optional[dict]:
        """Claim a pending agent schedule exactly once before starting its worker.

        ``boot_id`` identifies the process that owns the run so a later process
        can tell "still running" from "the owner died".
        """
        with self._lock:
            schedules = self._read()
            for index, schedule in enumerate(schedules):
                if schedule.get("id") != schedule_id or schedule.get("status") != self.STATUS_PENDING:
                    continue
                started_at = schedule_now().isoformat()
                target = dict(schedule)
                target["status"] = self.STATUS_RUNNING
                target["execution_started_at"] = started_at
                target["execution_finished_at"] = None
                target["execution_error"] = None
                target["execution_result"] = None
                target["execution_boot_id"] = self._string_or_none(boot_id)
                target["execution_heartbeat_at"] = started_at
                target["run_id"] = self._string_or_none(run_id)
                schedules[index] = self._normalize_schedule(target) or target
                self._write(schedules)
                return schedules[index]
        return None

    def heartbeat(self, schedule_id: str, *, boot_id: Optional[str] = None) -> bool:
        """Refresh the lease of a run owned by ``boot_id`` (cheap liveness)."""
        with self._lock:
            schedules = self._read()
            for index, schedule in enumerate(schedules):
                if schedule.get("id") != schedule_id or schedule.get("status") != self.STATUS_RUNNING:
                    continue
                owner = str(schedule.get("execution_boot_id") or "").strip()
                if boot_id and owner and owner != str(boot_id):
                    return False
                target = dict(schedule)
                target["execution_heartbeat_at"] = schedule_now().isoformat()
                schedules[index] = self._normalize_schedule(target) or target
                self._write(schedules)
                return True
        return False

    def mark_failed(
        self,
        schedule_id: str,
        error: str,
        *,
        execution_result: Optional[str] = None,
    ) -> Optional[dict]:
        """Persist a failed execution without discarding the schedule, so it can be retried."""
        summary = self._string_or_none(error) or "代理任务执行失败"
        with self._lock:
            schedules = self._read()
            for index, schedule in enumerate(schedules):
                if schedule.get("id") != schedule_id or schedule.get("status") != self.STATUS_RUNNING:
                    continue
                target = dict(schedule)
                target["status"] = self.STATUS_FAILED
                target["execution_finished_at"] = schedule_now().isoformat()
                target["execution_error"] = summary[:4000]
                if execution_result:
                    target["execution_result"] = str(execution_result).strip()[:4000]
                schedules[index] = self._normalize_schedule(target) or target
                self._write(schedules)
                return schedules[index]
        return None

    def retry_agent(self, schedule_id: str) -> Optional[dict]:
        """Queue a failed agent schedule for the next scheduler tick.

        Retrying is deliberate and never happens automatically: an agent task can
        have already produced external side effects before its failure was known.
        """
        with self._lock:
            schedules = self._read()
            for index, schedule in enumerate(schedules):
                if schedule.get("id") != schedule_id or schedule.get("status") != self.STATUS_FAILED:
                    continue
                target = dict(schedule)
                target["status"] = self.STATUS_PENDING
                target["date"] = schedule_now().strftime("%Y-%m-%d %H:%M:%S")
                target["execution_started_at"] = None
                target["execution_finished_at"] = None
                target["execution_error"] = None
                target["execution_result"] = None
                target["execution_boot_id"] = None
                target["execution_heartbeat_at"] = None
                target["run_id"] = None
                schedules[index] = self._normalize_schedule(target) or target
                self._write(schedules)
                return schedules[index]
        return None

    def mark_completed(self, schedule_id: str, *, execution_result: Optional[str] = None) -> Optional[dict]:
        with self._lock:
            schedules = self._read()
            target = None
            remaining = []
            for schedule in schedules:
                if schedule.get("id") == schedule_id:
                    target = dict(schedule)
                    target["status"] = self.STATUS_COMPLETED
                    target["completed_at"] = schedule_now().isoformat()
                    target["execution_finished_at"] = target["completed_at"]
                    if execution_result:
                        target["execution_result"] = str(execution_result).strip()[:4000]
                    target["execution_error"] = None
                    target["archived_at"] = target["completed_at"]
                else:
                    remaining.append(schedule)
            if target is None:
                return None
            self._write(remaining)
            self._archive_to_history(target)
        self._sync_timeline_marker_completed(target)
        return target

    @staticmethod
    def _sync_timeline_marker_completed(schedule: dict) -> None:
        try:
            from server.app.core_tool.services.life_events.schedule_bridge import (
                mark_planned_marker_completed,
            )

            mark_planned_marker_completed(str((schedule or {}).get("id") or ""))
        except Exception:
            pass

    def mark_cancelled(self, schedule_id: str) -> Optional[dict]:
        with self._lock:
            schedules = self._read()
            target = None
            remaining = []
            for schedule in schedules:
                if schedule.get("id") == schedule_id:
                    target = dict(schedule)
                    target["status"] = self.STATUS_CANCELLED
                    target["completed_at"] = schedule_now().isoformat()
                    target["archived_at"] = target["completed_at"]
                else:
                    remaining.append(schedule)
            if target is None:
                return None
            self._write(remaining)
            self._archive_to_history(target)
        self._sync_timeline_marker(target)
        return target

    def mark_expired(self, schedule_id: str, reason: str = "missed_trigger_window") -> Optional[dict]:
        with self._lock:
            schedules = self._read()
            target = None
            remaining = []
            for schedule in schedules:
                if schedule.get("id") == schedule_id:
                    target = dict(schedule)
                    target["status"] = self.STATUS_EXPIRED
                    target["completed_at"] = schedule_now().isoformat()
                    target["execution_error"] = str(reason or "missed_trigger_window")[:4000]
                    target["archived_at"] = target["completed_at"]
                else:
                    remaining.append(schedule)
            if target is None:
                return None
            self._write(remaining)
            self._archive_to_history(target)
        self._sync_timeline_marker(target)
        return target

    def recover_stale_running(
        self,
        *,
        boot_id: Optional[str] = None,
        lease_minutes: int = 30,
        stale_after_minutes: Optional[int] = None,
    ) -> List[dict]:
        """Reap runs whose owner process is gone or whose lease expired.

        A run is stale when (a) its recorded owner boot id is not this process
        — i.e. a previous process died mid-run — or (b) its heartbeat is older
        than the lease.  Reaping never re-runs the work: an interrupted agent
        may already have produced external side effects.  The reaped rows are
        returned so the caller can tell the user exactly once.
        """
        lease = max(1, int(stale_after_minutes if stale_after_minutes is not None else lease_minutes))
        cutoff = schedule_now() - timedelta(minutes=lease)
        current_boot = str(boot_id or "").strip()
        recovered: List[dict] = []
        with self._lock:
            schedules = self._read()
            changed = False
            for index, schedule in enumerate(schedules):
                if schedule.get("status") != self.STATUS_RUNNING:
                    continue
                owner = str(schedule.get("execution_boot_id") or "").strip()
                heartbeat = self._parse_datetime(
                    schedule.get("execution_heartbeat_at") or schedule.get("execution_started_at")
                )
                if current_boot and (not owner or owner != current_boot):
                    reason = "程序在计划唤醒执行期间退出；为避免重复副作用，未自动重试。"
                elif heartbeat is None or heartbeat <= cutoff:
                    reason = "计划唤醒执行超过租约仍未结束；已标记中断，未自动重试。"
                else:
                    continue
                target = dict(schedule)
                target["status"] = self.STATUS_FAILED
                target["execution_finished_at"] = schedule_now().isoformat()
                target["execution_error"] = reason
                schedules[index] = self._normalize_schedule(target) or target
                recovered.append(schedules[index])
                changed = True
            if changed:
                self._write(schedules)
        return recovered

    def delete(self, schedule_id: str) -> bool:
        with self._lock:
            schedules = self._read()
            remaining = [item for item in schedules if item.get("id") != schedule_id]
            if len(remaining) == len(schedules):
                return False
            self._write(remaining)
            return True

    def cleanup_expired(self, archive: bool = True) -> int:
        now = schedule_now()
        expired_count = 0
        repeats_to_create: List[dict] = []

        with self._lock:
            schedules = self._read()
            remaining: List[dict] = []
            wake_grace = timedelta(
                hours=max(1, int(os.getenv("CHACO_SCHEDULE_LATE_GRACE_HOURS", "72")))
            )
            for schedule in schedules:
                if schedule.get("status") != self.STATUS_PENDING:
                    remaining.append(schedule)
                    continue

                schedule_time = self._parse_datetime(schedule.get("date"))
                if not schedule_time or schedule_time >= now:
                    remaining.append(schedule)
                    continue

                # A late planned wake must stay available to the scheduler,
                # which runs it inside its grace window and notifies after it.
                is_wake = (
                    schedule.get("kind") == "wake" or schedule.get("action") == "agent"
                )
                if is_wake and now - schedule_time <= wake_grace:
                    remaining.append(schedule)
                    continue

                if schedule.get("repeat_type") != "none" and not schedule.get("rolled_over_at"):
                    repeats_to_create.append(dict(schedule))

                expired_count += 1
                if archive:
                    archived = dict(schedule)
                    archived["status"] = self.STATUS_EXPIRED
                    archived["completed_at"] = now.isoformat()
                    archived["archived_at"] = archived["completed_at"]
                    self._archive_to_history(archived)
            self._write(remaining)

        for schedule in repeats_to_create:
            self.create_next_repeat(schedule)
        return expired_count

    def create_next_repeat(self, schedule: dict) -> Optional[dict]:
        repeat_type = str(schedule.get("repeat_type") or "none").strip().lower()
        if repeat_type == "none":
            return None

        current_time = self._parse_datetime(schedule.get("date"))
        if current_time is None:
            return None

        weekdays = self._normalize_weekdays(schedule.get("repeat_weekdays"))
        next_time = self.next_repeat_after(
            current_time,
            repeat_type,
            weekdays,
            now=schedule_now(),
        )
        if next_time is None:
            return None

        return self.add(
            affairs=schedule.get("affairs", ""),
            date=next_time.strftime("%Y-%m-%d %H:%M:%S"),
            repeat_type=repeat_type,
            repeat_weekdays=weekdays,
            action=schedule.get("action", "reminder"),
            agent_target=schedule.get("agent_target"),
            agent_task=schedule.get("agent_task") or schedule.get("affairs"),
            remind_before_minutes=schedule.get("remind_before_minutes", 30),
            priority=schedule.get("priority", "normal"),
            tags=schedule.get("tags", []),
            source="repeat",
            origin_conversation_id=schedule.get("origin_conversation_id"),
        )

    @staticmethod
    def _repeat_matches(
        moment: datetime,
        repeat_type: str,
        repeat_weekdays: Optional[List[int]] = None,
    ) -> bool:
        if repeat_type == "daily":
            return True
        if repeat_type == "weekdays":
            return moment.weekday() < 5
        if repeat_type == "weekends":
            return moment.weekday() >= 5
        if repeat_type == "weekly":
            weekdays = set(repeat_weekdays or [])
            return moment.weekday() in weekdays if weekdays else False
        return False

    @classmethod
    def next_repeat_after(
        cls,
        current_time: datetime,
        repeat_type: str,
        repeat_weekdays: Optional[List[int]] = None,
        *,
        now: Optional[datetime] = None,
    ) -> Optional[datetime]:
        """First legal occurrence of a repeating schedule strictly after ``now``.

        Every path that advances a repeat (normal firing, startup compensation,
        ``cleanup_expired``) goes through this one function: the old "add one
        period to the previous date" could never catch up after downtime and
        silently parked the chain in the past forever.
        """
        repeat_type = str(repeat_type or "none").strip().lower()
        if repeat_type not in {"daily", "weekly", "weekdays", "weekends"}:
            return None
        anchor = now or schedule_now()
        if current_time is None:
            return None
        if repeat_type == "weekly" and not repeat_weekdays:
            repeat_weekdays = [current_time.weekday()]

        candidate = current_time
        # Fast-forward in whole weeks so the weekday pattern is preserved; the
        # loop below then only crosses at most one week boundary.
        if candidate <= anchor:
            days_ahead = (anchor.date() - candidate.date()).days
            if days_ahead > 0:
                weeks, rest = divmod(days_ahead, 7)
                candidate += timedelta(weeks=weeks)
                candidate += timedelta(days=rest)

        for _ in range(15):
            if candidate > anchor and cls._repeat_matches(candidate, repeat_type, repeat_weekdays):
                return candidate
            candidate += timedelta(days=1)
        return None

    def get_pending_schedules_for_report(self) -> List[dict]:
        now = schedule_now()
        result = []
        for schedule in self.list_all():
            if schedule.get("status") != self.STATUS_PENDING:
                continue
            if schedule.get("reminded_at"):
                continue
            schedule_time = self._parse_datetime(schedule.get("date"))
            if schedule_time is None:
                continue
            today = now.replace(hour=0, minute=0, second=0, microsecond=0)
            schedule_day = schedule_time.replace(hour=0, minute=0, second=0, microsecond=0)
            days_diff = (schedule_day - today).days
            if days_diff == 0:
                day_text = "今天"
            elif days_diff > 0:
                day_text = f"{days_diff}天后"
            else:
                day_text = f"{abs(days_diff)}天前"
            result.append({
                "日期": f"{schedule_time.strftime('%Y-%m-%d %H:%M')}（{day_text}）",
                "事务": schedule.get("affairs", ""),
            })
        return result

    def get_completion_stats(self, days: int = 7) -> dict:
        cutoff = (schedule_now() - timedelta(days=days)).isoformat()
        history = self._read_history()
        recent = [
            item for item in history
            if (item.get("completed_at") or item.get("archived_at") or "") >= cutoff
        ]
        completed = sum(1 for item in recent if item.get("status") == self.STATUS_COMPLETED)
        cancelled = sum(1 for item in recent if item.get("status") == self.STATUS_CANCELLED)
        expired = sum(1 for item in recent if item.get("status") == self.STATUS_EXPIRED)
        total = completed + cancelled + expired
        return {
            "total": total,
            "completed": completed,
            "cancelled": cancelled,
            "expired": expired,
            "completion_rate": round(completed / total, 2) if total else 0,
        }

    def list_history_in_range(self, start_date: str, end_date: str) -> List[dict]:
        start_dt = self._parse_datetime(start_date)
        end_dt = self._parse_datetime(end_date)
        if start_dt is None or end_dt is None:
            return []
        start_dt = start_dt.replace(hour=0, minute=0, second=0, microsecond=0)
        end_boundary = end_dt.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)

        with self._lock:
            history = self._read_history()

        filtered: List[dict] = []
        for item in history:
            event_time = self._parse_datetime(
                item.get("completed_at") or item.get("archived_at") or item.get("date")
            )
            if event_time is None:
                continue
            if start_dt <= event_time < end_boundary:
                filtered.append(item)

        filtered.sort(
            key=lambda item: item.get("completed_at") or item.get("archived_at") or item.get("date") or "",
            reverse=True,
        )
        return filtered

    def list_active_in_range(self, start_date: str, end_date: str) -> List[dict]:
        start_dt = self._parse_datetime(start_date)
        end_dt = self._parse_datetime(end_date)
        if start_dt is None or end_dt is None:
            return []
        start_dt = start_dt.replace(hour=0, minute=0, second=0, microsecond=0)
        end_boundary = end_dt.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)

        with self._lock:
            schedules = self._read()

        filtered: List[dict] = []
        for item in schedules:
            schedule_time = self._parse_datetime(item.get("date"))
            if schedule_time is None:
                continue
            if start_dt <= schedule_time < end_boundary:
                filtered.append(item)

        filtered.sort(key=lambda item: item.get("date") or "")
        return filtered


from server.app.core_tool.core.global_params import DATA_PATH

schedule_manager = ScheduleManager(DATA_PATH)
