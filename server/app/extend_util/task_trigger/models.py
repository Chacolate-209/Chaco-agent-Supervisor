from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Dict, List


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def normalize_text_list(value: Any) -> List[str]:
    if value is None:
        return []
    items = [value] if isinstance(value, str) else value
    if not isinstance(items, (list, tuple, set)):
        return []
    out: List[str] = []
    seen: set[str] = set()
    for item in items:
        text = str(item or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        out.append(text)
    return out


def normalize_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "y", "on", "enable", "enabled"}:
        return True
    if text in {"0", "false", "no", "n", "off", "disable", "disabled"}:
        return False
    return default


def normalize_dict(value: Any) -> Dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


@dataclass
class TaskTrigger:
    id: str
    name: str
    role_id: str
    task_goal_ids: List[str] = field(default_factory=list)
    source_type: str = "manual"
    platform: str = ""
    match_rules: Dict[str, Any] = field(default_factory=dict)
    run_policy: Dict[str, Any] = field(default_factory=dict)
    output_policy: Dict[str, Any] = field(default_factory=dict)
    enabled: bool = True
    description: str = ""
    created_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TaskTrigger":
        source_type = str(data.get("source_type") or "manual").strip() or "manual"
        output_policy = {
            "reply_source": True,
            "save_results": True,
            "submit_knowledge": False,
            "require_review": True,
            **normalize_dict(data.get("output_policy")),
        }
        run_policy = {
            "auto_run": True,
            "manual_confirm": False,
            "dedupe_window_seconds": 300,
            "max_concurrent": 1,
            **normalize_dict(data.get("run_policy")),
        }
        return cls(
            id=str(data.get("id") or "").strip(),
            name=str(data.get("name") or "").strip(),
            role_id=str(data.get("role_id") or data.get("agent_id") or "").strip(),
            task_goal_ids=normalize_text_list(data.get("task_goal_ids") or data.get("task_goal_id") or data.get("task_ids")),
            source_type=source_type,
            platform=str(data.get("platform") or "").strip().lower(),
            match_rules=normalize_dict(data.get("match_rules")),
            run_policy=run_policy,
            output_policy=output_policy,
            enabled=normalize_bool(data.get("enabled"), True),
            description=str(data.get("description") or "").strip(),
            created_at=str(data.get("created_at") or now_iso()),
            updated_at=str(data.get("updated_at") or now_iso()),
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "role_id": self.role_id,
            "task_goal_ids": list(self.task_goal_ids),
            "source_type": self.source_type,
            "platform": self.platform,
            "match_rules": dict(self.match_rules),
            "run_policy": dict(self.run_policy),
            "output_policy": dict(self.output_policy),
            "enabled": self.enabled,
            "description": self.description,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass
class TaskEvent:
    id: str
    trigger_id: str
    source_type: str
    platform: str
    source_event_id: str
    conversation_id: str = ""
    conversation_type: str = ""
    sender_id: str = ""
    sender_name: str = ""
    text: str = ""
    attachments: List[Dict[str, Any]] = field(default_factory=list)
    raw_payload: Dict[str, Any] = field(default_factory=dict)
    status: str = "received"
    run_id: str = ""
    delivery_ids: List[str] = field(default_factory=list)
    error: str = ""
    created_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TaskEvent":
        attachments = data.get("attachments") if isinstance(data.get("attachments"), list) else []
        return cls(
            id=str(data.get("id") or "").strip(),
            trigger_id=str(data.get("trigger_id") or "").strip(),
            source_type=str(data.get("source_type") or "manual").strip() or "manual",
            platform=str(data.get("platform") or "").strip().lower(),
            source_event_id=str(data.get("source_event_id") or "").strip(),
            conversation_id=str(data.get("conversation_id") or "").strip(),
            conversation_type=str(data.get("conversation_type") or "").strip(),
            sender_id=str(data.get("sender_id") or "").strip(),
            sender_name=str(data.get("sender_name") or "").strip(),
            text=str(data.get("text") or "").strip(),
            attachments=[item for item in attachments if isinstance(item, dict)],
            raw_payload=normalize_dict(data.get("raw_payload") or data.get("payload")),
            status=str(data.get("status") or "received").strip() or "received",
            run_id=str(data.get("run_id") or "").strip(),
            delivery_ids=normalize_text_list(data.get("delivery_ids") or data.get("output_delivery_ids")),
            error=str(data.get("error") or "").strip(),
            created_at=str(data.get("created_at") or now_iso()),
            updated_at=str(data.get("updated_at") or now_iso()),
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "trigger_id": self.trigger_id,
            "source_type": self.source_type,
            "platform": self.platform,
            "source_event_id": self.source_event_id,
            "conversation_id": self.conversation_id,
            "conversation_type": self.conversation_type,
            "sender_id": self.sender_id,
            "sender_name": self.sender_name,
            "text": self.text,
            "attachments": list(self.attachments),
            "raw_payload": dict(self.raw_payload),
            "status": self.status,
            "run_id": self.run_id,
            "delivery_ids": list(self.delivery_ids),
            "error": self.error,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass
class OutputDelivery:
    id: str
    event_id: str
    trigger_id: str
    run_id: str
    target: str
    status: str = "planned"
    message: str = ""
    payload: Dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "OutputDelivery":
        return cls(
            id=str(data.get("id") or "").strip(),
            event_id=str(data.get("event_id") or "").strip(),
            trigger_id=str(data.get("trigger_id") or "").strip(),
            run_id=str(data.get("run_id") or "").strip(),
            target=str(data.get("target") or "").strip(),
            status=str(data.get("status") or "planned").strip() or "planned",
            message=str(data.get("message") or "").strip(),
            payload=normalize_dict(data.get("payload")),
            created_at=str(data.get("created_at") or now_iso()),
            updated_at=str(data.get("updated_at") or now_iso()),
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "event_id": self.event_id,
            "trigger_id": self.trigger_id,
            "run_id": self.run_id,
            "target": self.target,
            "status": self.status,
            "message": self.message,
            "payload": dict(self.payload),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }
