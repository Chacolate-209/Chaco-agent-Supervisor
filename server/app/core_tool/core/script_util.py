from __future__ import annotations

import os
import re
import time
from typing import Any, Callable

from server.app.core_tool.core.global_params import TEMP_PATH


def _clean_text(value: Any) -> str:
    return str(value or "").strip()


def _coalesce_text(*values: Any) -> str:
    for value in values:
        text = _clean_text(value)
        if text:
            return text
    return ""


def _extract_app_name_from_text(query_text: str) -> str:
    text = _clean_text(query_text)
    if not text:
        return ""

    english_match = re.search(r"\b(?:open|launch|start)\b\s+(.+)$", text, flags=re.IGNORECASE)
    if english_match:
        return english_match.group(1).strip(" :\u3000\uff0c\u3002")

    chinese_match = re.search(
        r"(?:\u8bf7|\u5e2e\u6211|\u9ebb\u70e6|\u53ef\u4ee5|\u80fd\u4e0d\u80fd)?"
        r"(?:\u6253\u5f00|\u542f\u52a8|\u8fd0\u884c)(.+)$",
        text,
    )
    if chinese_match:
        return chinese_match.group(1).strip(" :\u3000\uff0c\u3002")

    prefixes = (
        "open ",
        "launch ",
        "start ",
        "\u6253\u5f00",
        "\u542f\u52a8",
        "\u8fd0\u884c",
    )
    lowered = text.lower()
    for prefix in prefixes:
        if lowered.startswith(prefix.lower()):
            return text[len(prefix):].strip(" :\u3000\uff0c\u3002")
    return text


class ScriptManager:
    """Compatibility wrapper for the remaining base desktop operations."""

    def __init__(self) -> None:
        self.current_input = ""
        self.operation_handlers: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
            "a1": self._handle_screenshot,
            "a2": self._handle_schedule,
            "a3": self._handle_open_app,
        }

    def execute_operation(self, operation: dict[str, Any]) -> dict[str, Any]:
        operation_id = operation.get("operation")
        params = operation.get("params") or {}
        if not isinstance(params, dict):
            params = {}
        params = self._normalize_operation_params(operation_id, params)

        print(f"Executing operation: {operation_id} with params: {params}")
        handler = self.operation_handlers.get(operation_id)
        if handler is None:
            print(f"Unknown operation: {operation_id}")
            return {"success": False, "message": f"Unsupported operation: {operation_id}"}
        return handler(params)

    def _normalize_operation_params(self, operation_id: str, params: dict[str, Any]) -> dict[str, Any]:
        normalized = dict(params)
        if operation_id == "a1":
            return self._normalize_screenshot_params(normalized)
        if operation_id == "a2":
            return self._normalize_schedule_params(normalized)
        if operation_id == "a3":
            return self._normalize_open_app_params(normalized)
        return normalized

    def _normalize_screenshot_params(self, params: dict[str, Any]) -> dict[str, Any]:
        normalized = dict(params)
        if "region" not in normalized and "bbox" in normalized:
            normalized["region"] = normalized.get("bbox")
        return normalized

    def _normalize_schedule_params(self, params: dict[str, Any]) -> dict[str, Any]:
        normalized = dict(params)
        reference_text = _coalesce_text(
            normalized.get("query"),
            normalized.get("text"),
            normalized.get("affairs"),
            self.current_input,
        )
        affairs = _coalesce_text(
            normalized.get("affairs"),
            normalized.get("text"),
            reference_text,
        )
        time_text = _coalesce_text(
            normalized.get("time_text"),
            normalized.get("date"),
            normalized.get("datetime"),
            normalized.get("schedule_date"),
            reference_text,
            self.current_input,
        )

        if affairs:
            normalized["affairs"] = affairs
            normalized.setdefault("text", affairs)
        if time_text:
            normalized["time_text"] = time_text
        if reference_text:
            normalized["_current_input"] = reference_text
        return normalized

    def _normalize_open_app_params(self, params: dict[str, Any]) -> dict[str, Any]:
        normalized = dict(params)
        app_name = _coalesce_text(
            normalized.pop("app_name", None),
            normalized.get("param"),
            normalized.get("app"),
            normalized.get("application"),
        )
        if not app_name:
            app_name = _extract_app_name_from_text(
                _coalesce_text(
                    normalized.get("query"),
                    normalized.get("text"),
                    self.current_input,
                )
            )
        if app_name:
            normalized["param"] = app_name
        return normalized

    def _handle_screenshot(self, params: dict[str, Any]) -> dict[str, Any]:
        return screenshot(params.get("region"))

    def _handle_schedule(self, params: dict[str, Any]) -> dict[str, Any]:
        return schedule(
            params.get("affairs") or params.get("text") or "",
            time_text=params.get("time_text") or params.get("date") or params.get("datetime") or params.get("schedule_date"),
            repeat_type=params.get("repeat_type") or params.get("repeatType") or "none",
            repeat_weekdays=params.get("repeat_weekdays") or params.get("repeatWeekdays"),
            action=params.get("action") or params.get("schedule_action") or params.get("action_type"),
            agent_target=params.get("agent_target") or params.get("agentTarget") or params.get("target"),
            agent_task=params.get("agent_task") or params.get("agentTask") or params.get("task"),
            kind=params.get("kind"),
            origin_conversation_id=params.get("origin_conversation_id") or params.get("conversation_id"),
            current_input=params.get("_current_input") or self.current_input,
        )

    def _handle_open_app(self, params: dict[str, Any]) -> dict[str, Any]:
        result = open_app(params.get("param", ""))
        if result.get("success"):
            time.sleep(3)
        return result


def open_app(app_name: str) -> dict[str, Any]:
    if not app_name:
        return {"success": False, "message": "Missing app name"}

    try:
        import keyboard
        import pyautogui
    except Exception as exc:
        return {"success": False, "message": f"Open app dependency error: {exc}"}
    pyautogui.hotkey("win", "s")
    time.sleep(0.3)
    keyboard.write(app_name)
    time.sleep(1)
    keyboard.press_and_release("enter")
    return {"success": True, "message": f"Opened app: {app_name}"}


def screenshot(region: Any = None) -> dict[str, Any]:
    try:
        from PIL import ImageGrab
    except Exception as exc:
        return {"success": False, "message": f"Screenshot dependency error: {exc}"}

    try:
        os.makedirs(TEMP_PATH, exist_ok=True)
        image = ImageGrab.grab(bbox=region) if region else ImageGrab.grab()
        output_path = os.path.join(TEMP_PATH, "screen.png")
        image.save(output_path)
        print(f"Screenshot saved to {output_path}")
        return {"success": True, "message": "Screenshot captured", "path": output_path}
    except Exception as exc:
        return {"success": False, "message": f"Screenshot failed: {exc}"}


def schedule(
    affairs: str,
    *,
    time_text: str | None = None,
    repeat_type: str = "none",
    repeat_weekdays: Any = None,
    action: str | None = None,
    agent_target: str | None = None,
    agent_task: str | None = None,
    kind: str | None = None,
    origin_conversation_id: str | None = None,
    wake_mode: str | None = None,
    current_input: str | None = None,
) -> dict[str, Any]:
    from server.app.core_tool.core.main_manager.schedule_service import create_schedule_from_payload

    try:
        schedule_data = create_schedule_from_payload(
            {
                "affairs": affairs,
                "text": affairs,
                "time_text": time_text,
                "repeat_type": repeat_type,
                "repeat_weekdays": repeat_weekdays,
                "action": action,
                "agent_target": agent_target,
                "agent_task": agent_task,
                "kind": kind,
                "origin_conversation_id": origin_conversation_id,
                "wake_mode": wake_mode,
                "source": "chat",
            },
            current_input=_coalesce_text(current_input, affairs),
            default_source="chat",
        )
    except ValueError as exc:
        return {
            "success": False,
            "message": str(exc),
            "error": "invalid_schedule",
        }

    action_label = "日程" if schedule_data.get("kind") != "wake" else "计划唤醒"
    repeat_labels = {
        "daily": "每天",
        "weekly": "每周",
        "weekdays": "工作日",
        "weekends": "周末",
        "none": "仅此一次",
    }
    repeat_label = repeat_labels.get(str(schedule_data.get("repeat_type") or "none"), "仅此一次")
    return {
        "success": True,
        "message": (
            f"已设置日程：{schedule_data['affairs']}；"
            f"首次触发 {schedule_data['date'][:16]}，{repeat_label}，{action_label}。"
        ),
        "result": schedule_data,
    }


task_scheduler = ScriptManager()
