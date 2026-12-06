from __future__ import annotations

import hashlib
import os
import re
import threading
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from server.app.core_tool.agent_workbench import agent_workbench_service
from server.app.core_tool.file.chaco_file_manager import chaco_manager
from server.app.extend_util.task_trigger.models import (
    OutputDelivery,
    TaskEvent,
    TaskTrigger,
    normalize_bool,
    normalize_dict,
    normalize_text_list,
    now_iso,
)
from server.app.extend_util.task_trigger.store import TaskTriggerStore


class _InMemoryUploadFile:
    def __init__(self, filename: str, data: bytes) -> None:
        self.filename = filename
        self._data = data

    def read(self) -> bytes:
        return self._data


class _InMemoryUploadFiles:
    def __init__(self, items: List[Dict[str, Any]]) -> None:
        self._items = [
            _InMemoryUploadFile(
                str(item.get("filename") or "attachment"),
                bytes(item.get("data") or b""),
            )
            for item in items
        ]

    def getlist(self, _key: str) -> List[_InMemoryUploadFile]:
        return list(self._items)


class TaskTriggerService:
    EVENT_TERMINAL_STATUSES = {"completed", "failed", "ignored", "cancelled"}
    DELIVERY_TARGETS = {"reply_source", "results", "knowledge_base"}

    def __init__(self) -> None:
        self.store = TaskTriggerStore()
        self._lock = threading.Lock()
        self._scheduler_stop = threading.Event()
        self._scheduler_thread: Optional[threading.Thread] = None
        self._scheduler_interval_seconds = 30.0

    def list_triggers(self) -> List[Dict[str, Any]]:
        items = self._load_triggers()
        items.sort(key=lambda item: (not item.enabled, item.source_type, item.platform, item.name, item.id))
        return [item.to_dict() for item in items]

    def get_trigger(self, trigger_id: str) -> Optional[Dict[str, Any]]:
        trigger = self._get_trigger_model(trigger_id)
        return trigger.to_dict() if trigger else None

    def upsert_trigger(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        incoming = self._normalize_trigger_payload(payload)
        with self._lock:
            items = self._load_stored_triggers()
            if incoming.source_type == "schedule":
                duplicate = next(
                    (
                        item for item in items
                        if item.source_type == "schedule"
                        and item.role_id == incoming.role_id
                        and item.id != incoming.id
                    ),
                    None,
                )
                if duplicate is not None:
                    raise ValueError("each role may only have one schedule")
                profile = next(
                    (
                        item for item in agent_workbench_service.list_profiles()
                        if str(item.get("id") or "") == incoming.role_id
                    ),
                    None,
                )
                if isinstance(profile, dict) and isinstance(profile.get("schedule"), dict):
                    raise ValueError("configure this role's single schedule on the role settings page")
            index = next((i for i, item in enumerate(items) if item.id == incoming.id), -1)
            if index >= 0:
                incoming.created_at = items[index].created_at
                incoming.updated_at = now_iso()
                items[index] = incoming
            else:
                items.append(incoming)
            self._save_triggers(items)
        return incoming.to_dict()

    def delete_trigger(self, trigger_id: str) -> bool:
        key = str(trigger_id or "").strip()
        if not key:
            return False
        with self._lock:
            items = self._load_stored_triggers()
            next_items = [item for item in items if item.id != key]
            if len(next_items) == len(items):
                return False
            self._save_triggers(next_items)
        return True

    def ingest_webhook_event(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        event = self._normalize_standard_event(payload, default_source_type="webhook", generate_missing_id=False)
        return self._ingest_event(
            event,
            explicit_trigger_id=str(payload.get("trigger_id") or "").strip(),
            synchronous=normalize_bool(payload.get("synchronous"), False),
        )

    def trigger_manual(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        event = self._normalize_standard_event(payload, default_source_type="manual", generate_missing_id=True)
        return self._ingest_event(
            event,
            explicit_trigger_id=str(payload.get("trigger_id") or "").strip(),
            synchronous=normalize_bool(payload.get("synchronous"), False),
        )

    def confirm_event(self, event_id: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        payload = payload or {}
        key = str(event_id or "").strip()
        if not key:
            raise ValueError("event_id is required")
        with self._lock:
            events = self._load_events()
            event = next((item for item in events if item.id == key), None)
        if event is None:
            raise ValueError("event not found")
        if event.status not in {"pending_confirm", "received", "pending_capacity"}:
            return {"success": True, "event": event.to_dict(), "run": self._compact_run_for_event(event)}
        trigger = self._get_trigger_model(event.trigger_id)
        if trigger is None:
            raise ValueError("trigger not found")
        return self._start_run_for_event(
            trigger,
            event,
            synchronous=normalize_bool(payload.get("synchronous"), False),
        )

    def list_events(
        self,
        *,
        trigger_id: str = "",
        source_type: str = "",
        platform: str = "",
        status: str = "",
        limit: int = 50,
        sync: bool = True,
    ) -> List[Dict[str, Any]]:
        if sync:
            self.sync_events()
        max_items = min(max(int(limit or 50), 1), 300)
        trigger_key = str(trigger_id or "").strip()
        source_key = str(source_type or "").strip()
        platform_key = str(platform or "").strip().lower()
        status_key = str(status or "").strip()
        items = self._load_events()
        if trigger_key:
            items = [item for item in items if item.trigger_id == trigger_key]
        if source_key:
            items = [item for item in items if item.source_type == source_key]
        if platform_key:
            items = [item for item in items if item.platform == platform_key]
        if status_key:
            items = [item for item in items if item.status == status_key]
        items.sort(key=lambda item: item.created_at, reverse=True)
        return [item.to_dict() for item in items[:max_items]]

    def sync_events(self) -> Dict[str, Any]:
        updated = 0
        planned_count = 0
        events = self._load_events()
        triggers = {item.id: item for item in self._load_triggers()}
        for event in events:
            if not event.run_id or event.status in self.EVENT_TERMINAL_STATUSES:
                continue
            run = agent_workbench_service.get_compact_run(event.run_id)
            if not isinstance(run, dict):
                continue
            next_status = self._event_status_from_run(run, fallback=event.status)
            if event.status != next_status:
                event.status = next_status
                event.updated_at = now_iso()
                if next_status == "failed":
                    event.error = str(run.get("error") or run.get("message") or "run failed")
                updated += 1
            if next_status == "completed" and not event.delivery_ids:
                trigger = triggers.get(event.trigger_id)
                if trigger:
                    self._submit_scheduled_result_files(trigger, event)
                    planned = self._plan_output_deliveries(trigger, event, run)
                    event.delivery_ids = [item.id for item in planned]
                    if planned:
                        planned_count += len(planned)
                        event.updated_at = now_iso()
        if updated or planned_count:
            self._save_events(events)
        dispatched_pending = self._dispatch_pending_capacity_events()
        return {
            "success": True,
            "updated": updated,
            "planned_deliveries": planned_count,
            "dispatched_pending": dispatched_pending,
        }

    def list_deliveries(
        self,
        *,
        event_id: str = "",
        trigger_id: str = "",
        source_type: str = "",
        platform: str = "",
        status: str = "",
        target: str = "",
        limit: int = 100,
        sync: bool = True,
    ) -> List[Dict[str, Any]]:
        if sync:
            self.sync_events()
        max_items = min(max(int(limit or 100), 1), 500)
        event_key = str(event_id or "").strip()
        trigger_key = str(trigger_id or "").strip()
        source_key = str(source_type or "").strip()
        platform_key = str(platform or "").strip().lower()
        status_key = str(status or "").strip()
        target_key = str(target or "").strip()
        items = self._load_deliveries()
        events_by_id: Dict[str, TaskEvent] = {}
        if source_key or platform_key:
            events_by_id = {item.id: item for item in self._load_events()}
        if event_key:
            items = [item for item in items if item.event_id == event_key]
        if trigger_key:
            items = [item for item in items if item.trigger_id == trigger_key]
        if source_key:
            items = [item for item in items if events_by_id.get(item.event_id) and events_by_id[item.event_id].source_type == source_key]
        if platform_key:
            items = [item for item in items if events_by_id.get(item.event_id) and events_by_id[item.event_id].platform == platform_key]
        if status_key:
            items = [item for item in items if item.status == status_key]
        if target_key:
            items = [item for item in items if item.target == target_key]
        items.sort(key=lambda item: item.created_at, reverse=True)
        return [item.to_dict() for item in items[:max_items]]

    def mark_delivery_sent(self, delivery_id: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        payload = payload or {}
        key = str(delivery_id or "").strip()
        if not key:
            raise ValueError("delivery_id is required")
        status = str(payload.get("status") or "sent").strip() or "sent"
        with self._lock:
            deliveries = self._load_deliveries()
            for item in deliveries:
                if item.id != key:
                    continue
                item.status = status
                item.updated_at = now_iso()
                if isinstance(payload.get("payload"), dict):
                    item.payload.update(payload["payload"])
                if payload.get("message") is not None:
                    item.message = str(payload.get("message") or "").strip()
                self._save_deliveries(deliveries)
                return {"success": True, "delivery": item.to_dict()}
        raise ValueError("delivery not found")

    def mark_delivery_ready(self, delivery_id: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        payload = payload or {}
        key = str(delivery_id or "").strip()
        if not key:
            raise ValueError("delivery_id is required")
        with self._lock:
            deliveries = self._load_deliveries()
            for item in deliveries:
                if item.id != key:
                    continue
                if item.status not in {"planned", "ready"}:
                    raise ValueError(f"delivery cannot be marked ready from status {item.status}")
                item.status = "ready"
                item.updated_at = now_iso()
                if isinstance(payload.get("payload"), dict):
                    item.payload.update(payload["payload"])
                if payload.get("message") is not None:
                    item.message = str(payload.get("message") or "").strip()
                self._save_deliveries(deliveries)
                return {"success": True, "delivery": item.to_dict()}
        raise ValueError("delivery not found")

    def scheduler_tick_from_payload(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        now = self._parse_datetime(payload.get("now")) or datetime.now()
        return self.scheduler_tick(now=now, synchronous=normalize_bool(payload.get("synchronous"), False))

    def scheduler_tick(self, *, now: Optional[datetime] = None, synchronous: bool = False) -> Dict[str, Any]:
        current = now or datetime.now()
        self.sync_events()
        state = self.store.get_scheduler_state()
        triggered: List[Dict[str, Any]] = []
        skipped: List[Dict[str, Any]] = []
        for trigger in self._load_triggers():
            if not trigger.enabled or trigger.source_type != "schedule":
                continue
            schedule = self._resolve_schedule(trigger, now=current, state=state)
            if not schedule:
                skipped.append({"trigger_id": trigger.id, "reason": "invalid_schedule"})
                continue
            if not schedule.get("due"):
                skipped.append(
                    {
                        "trigger_id": trigger.id,
                        "reason": "not_due",
                        "next_fire_at": schedule.get("next_fire_at", ""),
                    }
                )
                continue
            event = self._build_schedule_event(trigger, schedule)
            result = self._ingest_event(event, explicit_trigger_id=trigger.id, synchronous=synchronous)
            triggered.append(
                {
                    "trigger_id": trigger.id,
                    "event_id": result.get("event", {}).get("id", ""),
                    "deduplicated": bool(result.get("deduplicated")),
                    "status": result.get("event", {}).get("status", ""),
                }
            )
            entry = state.get(trigger.id) if isinstance(state.get(trigger.id), dict) else {}
            entry["last_fire_at"] = current.isoformat(timespec="seconds")
            entry["next_fire_at"] = str(schedule.get("next_fire_at") or "")
            state[trigger.id] = entry
        self.store.write_scheduler_state(state)
        return {"success": True, "triggered": triggered, "skipped": skipped, "now": current.isoformat(timespec="seconds")}

    def start_scheduler(self, *, interval_seconds: Optional[float] = None) -> Dict[str, Any]:
        if interval_seconds is None:
            try:
                interval_seconds = float(os.getenv("CHACO_TASK_TRIGGER_SCHEDULER_INTERVAL_SECONDS") or "")
            except Exception:
                interval_seconds = None
        interval = max(float(interval_seconds or 30.0), 1.0)
        self._scheduler_interval_seconds = interval
        if self._scheduler_thread is not None and self._scheduler_thread.is_alive():
            return {"success": True, "running": True, "already_running": True, "interval_seconds": interval}
        self._scheduler_stop.clear()
        self._scheduler_thread = threading.Thread(
            target=self._scheduler_loop,
            name="task-trigger-scheduler",
            daemon=True,
        )
        self._scheduler_thread.start()
        return {"success": True, "running": True, "already_running": False, "interval_seconds": interval}

    def stop_scheduler(self) -> Dict[str, Any]:
        thread = self._scheduler_thread
        if thread is None or not thread.is_alive():
            return {"success": True, "running": False}
        self._scheduler_stop.set()
        thread.join(timeout=2.0)
        return {"success": True, "running": thread.is_alive()}

    def _scheduler_loop(self) -> None:
        while not self._scheduler_stop.is_set():
            try:
                self.scheduler_tick()
            except Exception:
                pass
            self._scheduler_stop.wait(self._scheduler_interval_seconds)

    def get_scheduler_status(self) -> Dict[str, Any]:
        state = self.store.get_scheduler_state()
        now = datetime.now()
        schedules: List[Dict[str, Any]] = []
        for trigger in self._load_triggers():
            if trigger.source_type != "schedule":
                continue
            entry = state.get(trigger.id) if isinstance(state.get(trigger.id), dict) else {}
            next_fire = self._next_fire_after(trigger, now, entry)
            schedules.append(
                {
                    "trigger_id": trigger.id,
                    "name": trigger.name,
                    "enabled": trigger.enabled,
                    "last_fire_at": str(entry.get("last_fire_at") or ""),
                    "next_fire_at": next_fire.isoformat(timespec="seconds") if next_fire else "",
                }
            )
        return {
            "success": True,
            "running": self._scheduler_thread is not None and self._scheduler_thread.is_alive(),
            "interval_seconds": self._scheduler_interval_seconds,
            "schedules": schedules,
            "now": now.isoformat(timespec="seconds"),
        }

    def _ingest_event(
        self,
        event: TaskEvent,
        *,
        explicit_trigger_id: str = "",
        synchronous: bool = False,
        uploaded_files: Any = None,
    ) -> Dict[str, Any]:
        trigger, match_info = self._resolve_trigger_for_event(event, explicit_trigger_id=explicit_trigger_id)
        if trigger is None:
            event.status = "ignored"
            event.error = "no matching trigger"
            event.raw_payload.setdefault("match_info", match_info)
            stored, duplicate = self._store_new_event(event)
            return {
                "success": True,
                "ignored": True,
                "deduplicated": duplicate,
                "reason": "no_matching_trigger",
                "event": stored.to_dict(),
                "run": None,
            }

        event.trigger_id = trigger.id
        event.raw_payload.setdefault("match_info", match_info)
        manual_confirm = normalize_bool(trigger.run_policy.get("manual_confirm"), False) or not normalize_bool(
            trigger.run_policy.get("auto_run"),
            True,
        )
        if manual_confirm:
            event.status = "pending_confirm"
            stored, duplicate = self._store_new_event(event)
            if not duplicate and uploaded_files:
                stored.attachments = self._store_uploaded_files_for_event(trigger, stored, uploaded_files)
                self._replace_event(stored)
            return {
                "success": True,
                "pending_confirm": True,
                "deduplicated": duplicate,
                "event": stored.to_dict(),
                "run": self._compact_run_for_event(stored),
            }

        return self._dispatch_new_event(trigger, event, synchronous=synchronous, uploaded_files=uploaded_files)

    def _dispatch_new_event(
        self,
        trigger: TaskTrigger,
        event: TaskEvent,
        *,
        synchronous: bool = False,
        uploaded_files: Any = None,
    ) -> Dict[str, Any]:
        event.status = "received"
        stored, duplicate = self._store_new_event(event)
        if duplicate:
            return {
                "success": True,
                "deduplicated": True,
                "event": stored.to_dict(),
                "run": self._compact_run_for_event(stored),
            }
        if uploaded_files:
            stored.attachments = self._store_uploaded_files_for_event(trigger, stored, uploaded_files)
            self._replace_event(stored)
        elif stored.attachments:
            stored.attachments = self._store_event_attachments(trigger, stored)
            self._replace_event(stored)
        return self._start_run_for_event(trigger, stored, synchronous=synchronous)

    def _start_run_for_event(self, trigger: TaskTrigger, event: TaskEvent, *, synchronous: bool = False) -> Dict[str, Any]:
        if self._is_trigger_at_capacity(trigger, exclude_event_id=event.id):
            event.status = "pending_capacity"
            event.error = ""
            event.updated_at = now_iso()
            event.raw_payload.setdefault(
                "capacity",
                {
                    "max_concurrent": self._max_concurrent_for_trigger(trigger),
                    "queued_at": event.updated_at,
                },
            )
            self._replace_event(event)
            return {
                "success": True,
                "queued_capacity": True,
                "deduplicated": False,
                "event": event.to_dict(),
                "run": None,
            }
        try:
            run_payload = {
                "agent_id": trigger.role_id,
                "conversation_id": self._run_conversation_id_for_event(trigger, event),
                "source_context": self._source_context_for_event(trigger, event),
                "message": self._build_workbench_message(trigger, event),
            }
            if trigger.task_goal_ids:
                run_payload["task_goal_id"] = trigger.task_goal_ids[0]
                run_payload["task_goal_ids"] = list(trigger.task_goal_ids)
            run = agent_workbench_service.start_run(run_payload, synchronous=synchronous)
            run_id = str(run.get("run_id") or "")
            compact_run = agent_workbench_service.get_compact_run(run_id) or run
            event.run_id = run_id
            event.status = self._event_status_from_run(compact_run, fallback="queued")
            event.updated_at = now_iso()
            if event.status == "failed":
                event.error = str(compact_run.get("error") or compact_run.get("message") or "run failed")
        except Exception as exc:
            event.status = "failed"
            event.error = str(exc)
            event.updated_at = now_iso()
            self._replace_event(event)
            raise

        if event.status == "completed" and not event.delivery_ids:
            self._submit_scheduled_result_files(trigger, event)
            planned = self._plan_output_deliveries(trigger, event, compact_run)
            event.delivery_ids = [item.id for item in planned]
        self._replace_event(event)
        return {"success": True, "deduplicated": False, "event": event.to_dict(), "run": compact_run}

    def _submit_scheduled_result_files(self, trigger: TaskTrigger, event: TaskEvent) -> None:
        """Put fresh scheduled deliverables into the normal warehouse review inbox."""
        if event.source_type != "schedule" or not normalize_bool(trigger.output_policy.get("save_results"), True):
            return
        try:
            listing = agent_workbench_service.list_profile_results(trigger.role_id)
            rows = listing.get("files") if isinstance(listing.get("files"), list) else []
            created_at = self._parse_datetime(event.created_at) or datetime.now()
            threshold = created_at - timedelta(minutes=2)
            paths: List[str] = []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                updated = self._parse_datetime(row.get("updated_at"))
                path = str(row.get("path") or "").strip()
                if path and updated is not None and updated >= threshold:
                    paths.append(path)
            if not paths:
                return
            submitted = agent_workbench_service.submit_profile_results(trigger.role_id, paths)
            event.raw_payload["warehouse_submission"] = {
                "delivery_id": str(submitted.get("delivery_id") or ""),
                "submitted_count": int(submitted.get("submitted_count") or 0),
                "review_status": str(submitted.get("review_status") or ""),
            }
            event.updated_at = now_iso()
        except Exception as exc:
            event.raw_payload["warehouse_submission_error"] = self._truncate(exc, limit=300)
            event.updated_at = now_iso()

    def _resolve_trigger_for_event(self, event: TaskEvent, *, explicit_trigger_id: str = "") -> Tuple[Optional[TaskTrigger], Dict[str, Any]]:
        triggers = [item for item in self._load_triggers() if item.enabled]
        if explicit_trigger_id:
            trigger = next((item for item in triggers if item.id == explicit_trigger_id), None)
            if trigger is None:
                raise ValueError("trigger not found")
            if trigger.source_type != event.source_type:
                raise ValueError("trigger source_type does not match event")
            if trigger.platform and trigger.platform != event.platform:
                raise ValueError("trigger platform does not match event")
            return trigger, {"mode": "explicit", "score": 999}

        candidates: List[Tuple[int, TaskTrigger, Dict[str, Any]]] = []
        for trigger in triggers:
            matched, score, detail = self._match_trigger(trigger, event)
            if matched:
                candidates.append((score, trigger, detail))
        if not candidates:
            return None, {"mode": "auto", "matched": False}
        candidates.sort(key=lambda item: (-item[0], item[1].created_at, item[1].id))
        score, trigger, detail = candidates[0]
        detail.update({"mode": "auto", "score": score, "matched": True})
        return trigger, detail

    def _match_trigger(self, trigger: TaskTrigger, event: TaskEvent) -> Tuple[bool, int, Dict[str, Any]]:
        if trigger.source_type != event.source_type:
            return False, 0, {"reason": "source_type"}
        if trigger.platform and trigger.platform != event.platform:
            return False, 0, {"reason": "platform"}

        rules = normalize_dict(trigger.match_rules)
        text = event.text or ""
        score = 1
        reasons: List[str] = ["source_type"]
        if trigger.platform:
            score += 1
            reasons.append("platform")

        ignored_senders = set(normalize_text_list(rules.get("ignore_sender_ids") or rules.get("ignore_sender_id")))
        if event.sender_id and event.sender_id in ignored_senders:
            return False, 0, {"reason": "ignored_sender"}

        bot_ids = set(normalize_text_list(rules.get("bot_ids") or rules.get("bot_id")))
        if bot_ids:
            event_bot_id = str(event.raw_payload.get("bot_id") or "default").strip() or "default"
            if event_bot_id not in bot_ids:
                return False, 0, {"reason": "bot_id"}
            score += 2
            reasons.append("bot_id")

        conversation_ids = set(
            normalize_text_list(
                rules.get("conversation_ids")
                or rules.get("conversation_id")
                or rules.get("chat_ids")
                or rules.get("chat_id")
            )
        )
        if conversation_ids:
            if event.conversation_id not in conversation_ids:
                return False, 0, {"reason": "conversation"}
            score += 3
            reasons.append("conversation")

        sender_ids = set(normalize_text_list(rules.get("sender_ids") or rules.get("sender_id")))
        if sender_ids:
            if event.sender_id not in sender_ids:
                return False, 0, {"reason": "sender"}
            score += 3
            reasons.append("sender")

        prefixes = normalize_text_list(rules.get("command_prefixes") or rules.get("command_prefix"))
        if prefixes:
            if not any(text.startswith(prefix) for prefix in prefixes):
                return False, 0, {"reason": "prefix"}
            score += 5
            reasons.append("prefix")

        keywords = normalize_text_list(rules.get("keywords") or rules.get("keyword"))
        if keywords:
            lowered = text.lower()
            matched_keywords = [item for item in keywords if item.lower() in lowered]
            if not matched_keywords:
                return False, 0, {"reason": "keyword"}
            score += 2 + len(matched_keywords)
            reasons.append("keyword")

        if normalize_bool(rules.get("mention_required"), False):
            if not self._event_mentions_bot(event, rules):
                return False, 0, {"reason": "mention"}
            score += 2
            reasons.append("mention")

        return True, score, {"reasons": reasons}

    @staticmethod
    def _event_mentions_bot(event: TaskEvent, rules: Dict[str, Any]) -> bool:
        raw = event.raw_payload if isinstance(event.raw_payload, dict) else {}
        if normalize_bool(raw.get("mention_required_satisfied") or raw.get("at_bot") or raw.get("mentioned_bot"), False):
            return True
        mentions = raw.get("mentions")
        bot_id = str(raw.get("bot_id") or "").strip()
        if bot_id and isinstance(mentions, list) and any(str(item or "").strip() == bot_id for item in mentions):
            return True
        bot_names = normalize_text_list(rules.get("bot_names") or raw.get("bot_name"))
        return bool(bot_names and any(name in event.text for name in bot_names))

    def _normalize_trigger_payload(self, payload: Dict[str, Any]) -> TaskTrigger:
        raw_id = str(payload.get("id") or payload.get("trigger_id") or payload.get("name") or "").strip()
        trigger_id = self._safe_id(raw_id) or f"trigger-{int(time.time() * 1000)}"
        name = str(payload.get("name") or trigger_id).strip()
        role_id = str(payload.get("role_id") or payload.get("agent_id") or "").strip()
        if not role_id:
            raise ValueError("role_id is required")

        profiles = agent_workbench_service.list_profiles()
        profile = next((item for item in profiles if str(item.get("id") or "") == role_id), None)
        if profile is None:
            raise ValueError("role not found")

        task_goal_ids = normalize_text_list(payload.get("task_goal_ids") or payload.get("task_goal_id") or payload.get("task_ids"))
        if task_goal_ids:
            goals = profile.get("task_goals") if isinstance(profile, dict) else []
            goal_ids = {str(item.get("id") or "") for item in (goals or []) if isinstance(item, dict)}
            missing = [item for item in task_goal_ids if item not in goal_ids]
            if missing:
                raise ValueError(f"task goal not found: {', '.join(missing)}")

        output_policy = normalize_dict(payload.get("output_policy"))
        output_targets = normalize_text_list(payload.get("output_targets"))
        if output_targets:
            output_policy.setdefault("reply_source", "reply_source" in output_targets)
            output_policy.setdefault("save_results", "results" in output_targets)
            output_policy.setdefault("submit_knowledge", "knowledge_base" in output_targets)

        run_policy = normalize_dict(payload.get("run_policy"))
        mode = str(payload.get("mode") or "").strip()
        if mode == "manual_confirm":
            run_policy.setdefault("manual_confirm", True)
            run_policy.setdefault("auto_run", False)

        return TaskTrigger.from_dict(
            {
                **payload,
                "id": trigger_id,
                "name": name,
                "role_id": role_id,
                "task_goal_ids": task_goal_ids,
                "source_type": str(payload.get("source_type") or "manual").strip() or "manual",
                "platform": str(payload.get("platform") or "").strip().lower(),
                "match_rules": normalize_dict(payload.get("match_rules") or payload.get("source_config")),
                "run_policy": run_policy,
                "output_policy": output_policy,
            }
        )

    def _normalize_standard_event(
        self,
        payload: Dict[str, Any],
        *,
        default_source_type: str,
        generate_missing_id: bool,
    ) -> TaskEvent:
        if not isinstance(payload, dict):
            raise ValueError("payload must be a JSON object")
        source_type = str(payload.get("source_type") or default_source_type).strip() or default_source_type
        platform = str(payload.get("platform") or payload.get("channel") or "").strip().lower()
        text = str(payload.get("text") or payload.get("message") or payload.get("content") or "").strip()
        attachments = payload.get("attachments") if isinstance(payload.get("attachments"), list) else []
        if not text and attachments:
            text = "Received external attachments."
        if not text:
            raise ValueError("event text is required")

        source_event_id = str(
            payload.get("source_event_id")
            or payload.get("message_id")
            or payload.get("event_id")
            or payload.get("id")
            or ""
        ).strip()
        if not source_event_id and generate_missing_id:
            source_event_id = f"{source_type}-{int(time.time() * 1000)}-{uuid.uuid4().hex[:8]}"

        raw_payload = dict(payload.get("raw")) if isinstance(payload.get("raw"), dict) else {}
        for key in (
            "bot_id",
            "message_id",
            "event_id",
            "conversation_type",
            "conversation_id",
            "sender_id",
            "sender_name",
            "channel",
        ):
            if key in payload and key not in raw_payload:
                raw_payload[key] = payload[key]
        if not raw_payload:
            raw_payload = dict(payload)
        for key in {"synchronous"}:
            raw_payload.pop(key, None)

        return TaskEvent(
            id=f"evt-{int(time.time() * 1000)}-{uuid.uuid4().hex[:8]}",
            trigger_id=str(payload.get("trigger_id") or "").strip(),
            source_type=source_type,
            platform=platform,
            source_event_id=source_event_id,
            conversation_id=str(payload.get("conversation_id") or payload.get("chat_id") or "").strip(),
            conversation_type=str(payload.get("conversation_type") or payload.get("chat_type") or "").strip(),
            sender_id=str(payload.get("sender_id") or payload.get("user_id") or payload.get("from") or "").strip(),
            sender_name=str(payload.get("sender_name") or payload.get("sender") or "").strip(),
            text=text,
            attachments=[item for item in attachments if isinstance(item, dict)],
            raw_payload=raw_payload,
        )

    def _build_schedule_event(self, trigger: TaskTrigger, schedule: Dict[str, Any]) -> TaskEvent:
        rules = trigger.match_rules if isinstance(trigger.match_rules, dict) else {}
        text = str(schedule.get("message") or rules.get("message") or "Run scheduled task.").strip()
        event_id = self._schedule_event_id(trigger, schedule)
        return TaskEvent(
            id=f"evt-{int(time.time() * 1000)}-{uuid.uuid4().hex[:8]}",
            trigger_id=trigger.id,
            source_type="schedule",
            platform=trigger.platform,
            source_event_id=event_id,
            sender_id="scheduler",
            sender_name="scheduler",
            text=text,
            raw_payload={"schedule": dict(schedule)},
        )

    def _store_new_event(self, event: TaskEvent) -> Tuple[TaskEvent, bool]:
        with self._lock:
            events = self._load_events()
            duplicate = self._find_duplicate_event(events, event)
            if duplicate:
                return duplicate, True
            events.append(event)
            self._save_events(events)
        return event, False

    def _replace_event(self, event: TaskEvent) -> None:
        with self._lock:
            events = self._load_events()
            replaced = False
            for index, item in enumerate(events):
                if item.id == event.id:
                    events[index] = event
                    replaced = True
                    break
            if not replaced:
                events.append(event)
            self._save_events(events)

    def _find_duplicate_event(self, events: List[TaskEvent], event: TaskEvent) -> Optional[TaskEvent]:
        for item in events:
            if item.trigger_id != event.trigger_id:
                continue
            if item.source_type != event.source_type or item.platform != event.platform:
                continue
            if event.source_event_id and item.source_event_id == event.source_event_id:
                return item
        fingerprint = self._event_fingerprint(event)
        if not fingerprint:
            return None
        window = self._dedupe_window_seconds(event.trigger_id)
        if window <= 0:
            return None
        created = self._parse_datetime(event.created_at) or datetime.now()
        for item in events:
            if item.trigger_id != event.trigger_id or item.source_type != event.source_type or item.platform != event.platform:
                continue
            if item.source_event_id:
                continue
            if self._event_fingerprint(item) != fingerprint:
                continue
            item_created = self._parse_datetime(item.created_at) or created
            if abs((created - item_created).total_seconds()) <= window:
                return item
        return None

    def _dedupe_window_seconds(self, trigger_id: str) -> int:
        trigger = self._get_trigger_model(trigger_id)
        if trigger is None:
            return 300
        try:
            return max(0, int(trigger.run_policy.get("dedupe_window_seconds") or 300))
        except (TypeError, ValueError):
            return 300

    @staticmethod
    def _event_fingerprint(event: TaskEvent) -> str:
        if not event.text:
            return ""
        source = "\n".join(
            [
                event.source_type,
                event.platform,
                event.conversation_id,
                event.sender_id,
                event.text,
            ]
        )
        return hashlib.sha256(source.encode("utf-8")).hexdigest()

    def _plan_output_deliveries(
        self,
        trigger: TaskTrigger,
        event: TaskEvent,
        run: Dict[str, Any],
    ) -> List[OutputDelivery]:
        targets = self._delivery_targets_from_policy(trigger.output_policy)
        if not targets:
            return []
        require_review = normalize_bool(trigger.output_policy.get("require_review"), True)
        status = "planned" if require_review else "ready"
        with self._lock:
            deliveries = self._load_deliveries()
            existing = [item for item in deliveries if item.event_id == event.id]
            if existing:
                return existing
            planned: List[OutputDelivery] = []
            for target in targets:
                delivery = OutputDelivery(
                    id=f"od-{int(time.time() * 1000)}-{uuid.uuid4().hex[:8]}",
                    event_id=event.id,
                    trigger_id=trigger.id,
                    run_id=event.run_id,
                    target=target,
                    status=status,
                    message=self._delivery_message(target, run),
                    payload={
                        "source_type": event.source_type,
                        "platform": event.platform,
                        "bot_id": str(event.raw_payload.get("bot_id") or ""),
                        "unified_msg_origin": str(event.raw_payload.get("unified_msg_origin") or ""),
                        "conversation_id": event.conversation_id,
                        "conversation_type": event.conversation_type,
                        "sender_id": event.sender_id,
                        "sender_name": event.sender_name,
                        "source_event_id": event.source_event_id,
                        "agent_id": trigger.role_id,
                        "task_goal_ids": list(trigger.task_goal_ids),
                        "results_dir": str(run.get("results_dir") or ""),
                        "final_text_preview": self._truncate(run.get("final_text") or run.get("assistant_message") or ""),
                    },
                )
                deliveries.append(delivery)
                planned.append(delivery)
            self._save_deliveries(deliveries)
        return planned

    @classmethod
    def _delivery_targets_from_policy(cls, output_policy: Dict[str, Any]) -> List[str]:
        targets: List[str] = []
        if normalize_bool(output_policy.get("reply_source"), True):
            targets.append("reply_source")
        if normalize_bool(output_policy.get("save_results"), True):
            targets.append("results")
        if normalize_bool(output_policy.get("submit_knowledge"), False):
            targets.append("knowledge_base")
        return [item for item in targets if item in cls.DELIVERY_TARGETS]

    @staticmethod
    def _delivery_message(target: str, run: Dict[str, Any]) -> str:
        final_text = TaskTriggerService._truncate(run.get("final_text") or run.get("assistant_message") or "", limit=800)
        if target == "reply_source":
            return final_text or "Run completed. Prepare reply for the source conversation."
        if target == "results":
            return "Run results are available in the role results directory."
        if target == "knowledge_base":
            return "Knowledge-base submission is planned and requires explicit confirmation."
        return "Output delivery planned."

    def _store_uploaded_files_for_event(self, trigger: TaskTrigger, event: TaskEvent, files: Any) -> List[Dict[str, Any]]:
        next_items = list(event.attachments)
        try:
            imported = agent_workbench_service.import_profile_materials(trigger.role_id, files, inbox=True)
        except ValueError:
            raise
        except Exception as exc:
            next_items.append({"type": "attachment_store_error", "error": str(exc)})
            return next_items
        stored_files = imported.get("imported") if isinstance(imported.get("imported"), list) else []
        next_items.extend(self._attachment_records_from_imported(stored_files))
        return next_items

    def _store_event_attachments(self, trigger: TaskTrigger, event: TaskEvent) -> List[Dict[str, Any]]:
        next_items: List[Dict[str, Any]] = []
        pending_files: List[Dict[str, Any]] = []
        for item in event.attachments:
            if not isinstance(item, dict):
                continue
            if item.get("workspace_path") or item.get("stored_path"):
                next_items.append(item)
                continue
            data_b64 = str(item.get("content_base64") or "").strip()
            if not data_b64:
                next_items.append(item)
                continue
            try:
                import base64

                data = base64.b64decode(data_b64, validate=True)
            except Exception:
                next_items.append(item)
                continue
            filename = str(item.get("filename") or item.get("name") or "attachment").strip() or "attachment"
            pending_files.append({"filename": filename, "data": data})
            clean_item = dict(item)
            clean_item.pop("content_base64", None)
            next_items.append(clean_item)

        if not pending_files:
            return next_items

        try:
            imported = agent_workbench_service.import_profile_materials(
                trigger.role_id,
                _InMemoryUploadFiles(pending_files),
                inbox=True,
            )
        except Exception as exc:
            next_items.append({"type": "attachment_store_error", "error": str(exc)})
            return next_items
        stored_files = imported.get("imported") if isinstance(imported.get("imported"), list) else []
        next_items.extend(self._attachment_records_from_imported(stored_files))
        return next_items

    @staticmethod
    def _attachment_records_from_imported(stored_files: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        records: List[Dict[str, Any]] = []
        for item in stored_files:
            if not isinstance(item, dict):
                continue
            path = str(item.get("path") or "").strip()
            workspace_path = str(item.get("workspace_path") or (f"materials/{path}" if path else "")).strip()
            if not workspace_path:
                continue
            records.append(
                {
                    "type": "stored_file",
                    "name": str(item.get("name") or path).strip(),
                    "path": path,
                    "workspace_path": workspace_path,
                    "size": item.get("size"),
                    "storage": "agent_materials_inbox",
                }
            )
        return records

    @staticmethod
    def _build_workbench_message(trigger: TaskTrigger, event: TaskEvent) -> str:
        output_targets = ", ".join(TaskTriggerService._delivery_targets_from_policy(trigger.output_policy)) or "results"
        attachment_lines = []
        for item in event.attachments:
            name = str(item.get("name") or item.get("filename") or item.get("url") or "").strip()
            workspace_path = str(item.get("workspace_path") or "").strip()
            if workspace_path:
                label = name or workspace_path
                attachment_lines.append(f"- {label} -> {workspace_path}")
            elif name:
                attachment_lines.append(f"- {name}")
        lines = [
            "A task-trigger event was received. Handle it using the current role and task modules.",
            f"Trigger: {trigger.name or trigger.id}",
            f"Source: {event.source_type}",
            f"Platform: {event.platform or '-'}",
            f"Conversation: {event.conversation_type or '-'} / {event.conversation_id or '-'}",
            f"Sender: {event.sender_name or '-'} / {event.sender_id or '-'}",
            f"Source event id: {event.source_event_id or '-'}",
            f"Expected output targets: {output_targets}",
            "",
            "File rules:",
            "- Put process notes and intermediate files under work/.",
            "- Incoming external files are stored under materials/inbox/ when available; read them as source materials.",
            "- Treat materials/inbox/ as the original received-file backup; do not move, delete, or overwrite those files. Inbox backups are retained for 7 days by default.",
            "- If the user wants the received file to be handed off, archived, or submitted as an output, copy the relevant file or write a concise delivery manifest under results/.",
            "- Put final deliverables and reply drafts under results/.",
            "- If a source reply is needed, write the final reply draft clearly in results/.",
        ]
        if trigger.task_goal_ids:
            lines.extend(["", f"Preferred task goal ids: {', '.join(trigger.task_goal_ids)}"])
        if trigger.description:
            lines.extend(["", f"Trigger description: {trigger.description}"])
        rules = trigger.match_rules if isinstance(trigger.match_rules, dict) else {}
        warehouse_scope = str(rules.get("warehouse_scope") or "").strip().strip("/\\")
        if event.source_type == "schedule" and warehouse_scope:
            warehouse_root = Path(chaco_manager.chaco_folder).resolve()
            source_root = (warehouse_root / warehouse_scope).resolve()
            try:
                source_root.relative_to(warehouse_root)
            except ValueError:
                source_root = warehouse_root
            lines.extend(
                [
                    "",
                    "Scheduled warehouse source:",
                    f"- Read source materials from: {source_root}",
                    "- Prefer material from the last 7 days and use the newest item when reports conflict.",
                    "- Deduplicate repeated stories, group them by topic, and preserve source title/date/link when available.",
                    "- Write the final Markdown deliverable under results/. It will enter the normal warehouse review inbox and then the role's configured archive space.",
                ]
            )
        if attachment_lines:
            lines.extend(["", "Attachments:", *attachment_lines])
            lines.extend(
                [
                    "",
                    "Received-file handling:",
                    "- Treat this as an external file intake only when the user's intent is about the attached file.",
                    "- First inspect the file name and type, then use file_system---extract_file_text when text extraction is appropriate.",
                    "- Produce a concise content summary before doing any further organization or handoff.",
                    "- If the user asks to organize, archive, forward, or submit the file, keep the original in materials/inbox/ and write a short manifest, cleaned copy, or deliverable under results/.",
                    "- If the file cannot be parsed by available tools, explain the limitation briefly and keep the original backup available in materials/inbox/.",
                ]
            )
        lines.extend(["", "User message:", event.text])
        return "\n".join(lines).strip()

    def _compact_run_for_event(self, event: TaskEvent) -> Optional[Dict[str, Any]]:
        if not event.run_id:
            return None
        return agent_workbench_service.get_compact_run(event.run_id)

    @staticmethod
    def _event_status_from_run(run: Dict[str, Any], *, fallback: str = "queued") -> str:
        status = str(run.get("status") or fallback or "queued").strip()
        if status in {"queued", "running", "completed", "failed"}:
            return status
        return fallback or "queued"

    def _dispatch_pending_capacity_events(self) -> int:
        pending = [item for item in self._load_events() if item.status == "pending_capacity"]
        pending.sort(key=lambda item: item.created_at)
        dispatched = 0
        for event in pending:
            trigger = self._get_trigger_model(event.trigger_id)
            if trigger is None:
                continue
            if self._is_trigger_at_capacity(trigger, exclude_event_id=event.id):
                continue
            result = self._start_run_for_event(trigger, event, synchronous=False)
            if result.get("queued_capacity"):
                continue
            dispatched += 1
        return dispatched

    def _is_trigger_at_capacity(self, trigger: TaskTrigger, *, exclude_event_id: str = "") -> bool:
        max_concurrent = self._max_concurrent_for_trigger(trigger)
        if max_concurrent <= 0:
            return False
        return self._active_run_count_for_trigger(trigger.id, exclude_event_id=exclude_event_id) >= max_concurrent

    def _active_run_count_for_trigger(self, trigger_id: str, *, exclude_event_id: str = "") -> int:
        trigger_key = str(trigger_id or "").strip()
        exclude_key = str(exclude_event_id or "").strip()
        if not trigger_key:
            return 0
        count = 0
        for event in self._load_events():
            if event.trigger_id != trigger_key:
                continue
            if exclude_key and event.id == exclude_key:
                continue
            if event.status in self.EVENT_TERMINAL_STATUSES or event.status in {"pending_confirm", "pending_capacity"}:
                continue
            if event.run_id:
                run = agent_workbench_service.get_compact_run(event.run_id)
                run_status = str((run or {}).get("status") or event.status or "").strip()
                if run_status in {"queued", "running"}:
                    count += 1
                continue
            if event.status in {"received", "queued", "running"}:
                count += 1
        return count

    @staticmethod
    def _max_concurrent_for_trigger(trigger: TaskTrigger) -> int:
        try:
            return max(0, int(trigger.run_policy.get("max_concurrent") or 0))
        except (TypeError, ValueError):
            return 1

    def _run_conversation_id_for_event(self, trigger: TaskTrigger, event: TaskEvent) -> str:
        source_type = self._conversation_component(event.source_type or trigger.source_type or "manual", "manual")
        platform = self._conversation_component(event.platform or trigger.platform or "any", "any")
        bot_id = self._conversation_component(event.raw_payload.get("bot_id") or "default", "default")
        if event.source_type == "schedule":
            return f"task-trigger:schedule:{self._conversation_component(trigger.id, 'trigger')}"
        conversation = event.conversation_id or event.sender_id or event.source_event_id or event.id or trigger.id
        return f"external:{source_type}:{platform}:{bot_id}:{self._conversation_component(conversation, 'conversation')}"

    @staticmethod
    def _source_context_for_event(trigger: TaskTrigger, event: TaskEvent) -> Dict[str, Any]:
        raw = event.raw_payload if isinstance(event.raw_payload, dict) else {}
        return {
            "trigger_id": trigger.id,
            "trigger_name": trigger.name,
            "source_type": event.source_type,
            "platform": event.platform,
            "bot_id": str(raw.get("bot_id") or "default").strip() or "default",
            "conversation_id": event.conversation_id,
            "conversation_type": event.conversation_type,
            "sender_id": event.sender_id,
            "sender_name": event.sender_name,
            "source_event_id": event.source_event_id,
            "unified_msg_origin": str(raw.get("unified_msg_origin") or "").strip(),
        }

    @staticmethod
    def _conversation_component(value: Any, fallback: str) -> str:
        text = str(value or "").strip() or fallback
        text = re.sub(r"\s+", "_", text)
        text = re.sub(r"[^A-Za-z0-9_.:@-]+", "_", text).strip("_")
        return (text or fallback)[:160]

    def _resolve_schedule(
        self,
        trigger: TaskTrigger,
        *,
        now: datetime,
        state: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        config = trigger.match_rules if isinstance(trigger.match_rules, dict) else {}
        schedule_type = str(config.get("schedule_type") or config.get("type") or "interval").strip().lower()
        if schedule_type not in {"once", "interval", "daily", "weekly"}:
            return None
        entry = state.get(trigger.id) if isinstance(state.get(trigger.id), dict) else {}
        message = str(config.get("message") or config.get("text") or "").strip()

        if schedule_type == "once":
            run_at = self._parse_datetime(config.get("run_at") or config.get("at"))
            if run_at is None:
                return None
            fired = bool(entry.get("last_fire_at"))
            return {
                "schedule_type": schedule_type,
                "due": not fired and now >= run_at,
                "scheduled_for": run_at.isoformat(timespec="seconds"),
                "next_fire_at": "" if fired else run_at.isoformat(timespec="seconds"),
                "message": message,
            }

        if schedule_type == "interval":
            interval_seconds = self._parse_positive_int(config.get("interval_seconds"))
            if interval_seconds <= 0:
                try:
                    interval_seconds = int(float(config.get("interval_minutes") or 0) * 60)
                except (TypeError, ValueError):
                    interval_seconds = 0
            if interval_seconds <= 0:
                return None
            last_fire = self._parse_datetime(entry.get("last_fire_at"))
            start_at = self._parse_datetime(config.get("start_at"))
            anchor = last_fire or start_at or now
            next_fire = anchor if last_fire is None and start_at is not None else anchor + timedelta(seconds=interval_seconds)
            if last_fire is None and start_at is None:
                next_fire = now
            return {
                "schedule_type": schedule_type,
                "due": now >= next_fire,
                "scheduled_for": next_fire.isoformat(timespec="seconds"),
                "next_fire_at": (next_fire + timedelta(seconds=interval_seconds)).isoformat(timespec="seconds"),
                "interval_seconds": interval_seconds,
                "message": message,
            }

        fire_time = self._parse_time(config.get("time") or config.get("at_time"))
        if fire_time is None:
            return None
        if schedule_type == "weekly":
            try:
                weekday = max(0, min(int(config.get("weekday") or 0), 6))
            except (TypeError, ValueError):
                weekday = 0
            days_ahead = (weekday - now.weekday()) % 7
            candidate = (now + timedelta(days=days_ahead)).replace(
                hour=fire_time[0], minute=fire_time[1], second=0, microsecond=0
            )
            last_fire = self._parse_datetime(entry.get("last_fire_at"))
            already_candidate_day = bool(last_fire and last_fire.date() == candidate.date())
            due = days_ahead == 0 and now >= candidate and not already_candidate_day
            if due or candidate <= now:
                next_fire = candidate + timedelta(days=7)
            else:
                next_fire = candidate
            return {
                "schedule_type": schedule_type,
                "due": due,
                "scheduled_for": candidate.isoformat(timespec="seconds"),
                "next_fire_at": next_fire.isoformat(timespec="seconds"),
                "weekday": weekday,
                "message": message,
            }
        candidate = now.replace(hour=fire_time[0], minute=fire_time[1], second=0, microsecond=0)
        last_fire = self._parse_datetime(entry.get("last_fire_at"))
        already_today = bool(last_fire and last_fire.date() == now.date())
        due = now >= candidate and not already_today
        next_fire = candidate + timedelta(days=1) if now >= candidate else candidate
        return {
            "schedule_type": schedule_type,
            "due": due,
            "scheduled_for": candidate.isoformat(timespec="seconds"),
            "next_fire_at": next_fire.isoformat(timespec="seconds"),
            "message": message,
        }

    def _next_fire_after(self, trigger: TaskTrigger, now: datetime, state_entry: Dict[str, Any]) -> Optional[datetime]:
        state = {trigger.id: dict(state_entry)}
        resolved = self._resolve_schedule(trigger, now=now, state=state)
        if not resolved:
            return None
        return self._parse_datetime(resolved.get("next_fire_at") or resolved.get("scheduled_for"))

    @staticmethod
    def _schedule_event_id(trigger: TaskTrigger, schedule: Dict[str, Any]) -> str:
        scheduled_for = str(schedule.get("scheduled_for") or "").replace(":", "").replace("-", "").replace("T", "-")
        return f"schedule-{trigger.id}-{scheduled_for}"

    @staticmethod
    def _parse_positive_int(value: Any) -> int:
        try:
            return max(0, int(value or 0))
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _parse_datetime(value: Any) -> Optional[datetime]:
        if not value:
            return None
        text = str(value).strip()
        if not text:
            return None
        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00")).replace(tzinfo=None)
        except ValueError:
            pass
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M"):
            try:
                return datetime.strptime(text, fmt)
            except ValueError:
                continue
        return None

    @staticmethod
    def _parse_time(value: Any) -> Optional[Tuple[int, int]]:
        text = str(value or "").strip()
        if not text:
            return None
        match = re.match(r"^(\d{1,2})[:：](\d{1,2})$", text)
        if not match:
            return None
        hour = int(match.group(1))
        minute = int(match.group(2))
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return hour, minute
        return None

    @staticmethod
    def _safe_id(value: Any) -> str:
        text = str(value or "").strip().lower()
        if not text:
            return ""
        text = re.sub(r"[^a-z0-9_-]+", "-", text).strip("-")
        return text[:80]

    @staticmethod
    def _truncate(value: Any, limit: int = 500) -> str:
        text = str(value or "").strip()
        if len(text) <= limit:
            return text
        return text[:limit].rstrip() + "..."

    def _load_stored_triggers(self) -> List[TaskTrigger]:
        return [TaskTrigger.from_dict(item) for item in self.store.list_triggers() if isinstance(item, dict)]

    def _load_triggers(self) -> List[TaskTrigger]:
        stored = self._load_stored_triggers()
        dynamic = self._load_profile_trigger_bindings()
        seen = {item.id for item in stored}
        return stored + [item for item in dynamic if item.id not in seen]

    def _load_profile_trigger_bindings(self) -> List[TaskTrigger]:
        triggers: List[TaskTrigger] = []
        try:
            profiles = agent_workbench_service.list_profiles()
        except Exception:
            return triggers
        for profile in profiles:
            if not isinstance(profile, dict):
                continue
            role_id = str(profile.get("id") or "").strip()
            if not role_id:
                continue
            role_name = str(profile.get("name") or role_id).strip()
            schedule = profile.get("schedule") if isinstance(profile.get("schedule"), dict) else {}
            if schedule and normalize_bool(schedule.get("enabled"), False):
                triggers.append(
                    TaskTrigger.from_dict(
                        {
                            "id": self._safe_id(f"role-{role_id}-schedule"),
                            "name": f"{role_name} / 定时消息",
                            "role_id": role_id,
                            "task_goal_ids": [],
                            "source_type": "schedule",
                            "platform": "",
                            "match_rules": normalize_dict(schedule),
                            "run_policy": {
                                "auto_run": True,
                                "manual_confirm": False,
                                "dedupe_window_seconds": 300,
                                "max_concurrent": 1,
                            },
                            "output_policy": {
                                "reply_source": False,
                                "save_results": True,
                                "submit_knowledge": False,
                                "require_review": True,
                            },
                            "enabled": True,
                            "description": "role scheduled message",
                            "created_at": str(profile.get("created_at") or profile.get("updated_at") or "profile-schedule"),
                            "updated_at": str(profile.get("updated_at") or profile.get("created_at") or "profile-schedule"),
                        }
                    )
                )
            goals = profile.get("task_goals") if isinstance(profile.get("task_goals"), list) else []
            for goal_index, goal in enumerate(goals):
                if not isinstance(goal, dict):
                    continue
                goal_id = str(goal.get("id") or "").strip()
                if not goal_id:
                    continue
                goal_title = str(goal.get("title") or goal.get("name") or goal_id).strip()
                bindings = goal.get("trigger_bindings") if isinstance(goal.get("trigger_bindings"), list) else []
                for binding_index, binding in enumerate(bindings):
                    if not isinstance(binding, dict) or not normalize_bool(binding.get("enabled"), True):
                        continue
                    source_type = str(binding.get("source_type") or binding.get("type") or "manual").strip() or "manual"
                    if source_type == "schedule":
                        # A role owns at most one schedule. Legacy task-level
                        # schedule bindings are migrated by ProfileMixin.
                        continue
                    platform = str(binding.get("platform") or "").strip().lower()
                    binding_id = str(binding.get("id") or "").strip()
                    trigger_id = self._safe_id(
                        binding_id
                        or f"role-{role_id}-task-{goal_id}-{source_type}-{platform or 'any'}-{binding_index + 1}"
                    )
                    triggers.append(
                        TaskTrigger.from_dict(
                            {
                                "id": trigger_id,
                                "name": f"{role_name} / {goal_title}",
                                "role_id": role_id,
                                "task_goal_ids": [goal_id],
                                "source_type": source_type,
                                "platform": platform,
                                "match_rules": normalize_dict(binding.get("match_rules") or binding),
                                "run_policy": normalize_dict(binding.get("run_policy")),
                                "output_policy": normalize_dict(binding.get("output_policy")),
                                "enabled": True,
                                "description": "profile task_goal trigger binding",
                                "created_at": str(profile.get("created_at") or profile.get("updated_at") or "profile-binding"),
                                "updated_at": str(profile.get("updated_at") or profile.get("created_at") or "profile-binding"),
                            }
                        )
                    )
        return triggers

    def _save_triggers(self, items: List[TaskTrigger]) -> None:
        self.store.write_triggers([item.to_dict() for item in items])

    def _get_trigger_model(self, trigger_id: str) -> Optional[TaskTrigger]:
        key = str(trigger_id or "").strip()
        if not key:
            return None
        return next((item for item in self._load_triggers() if item.id == key), None)

    def _load_events(self) -> List[TaskEvent]:
        return [TaskEvent.from_dict(item) for item in self.store.list_events() if isinstance(item, dict)]

    def _save_events(self, items: List[TaskEvent]) -> None:
        self.store.write_events([item.to_dict() for item in items])

    def _load_deliveries(self) -> List[OutputDelivery]:
        return [OutputDelivery.from_dict(item) for item in self.store.list_deliveries() if isinstance(item, dict)]

    def _save_deliveries(self, items: List[OutputDelivery]) -> None:
        self.store.write_deliveries([item.to_dict() for item in items])


task_trigger_service = TaskTriggerService()
