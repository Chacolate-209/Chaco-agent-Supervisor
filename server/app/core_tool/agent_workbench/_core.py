from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from server.app.core_tool.core.global_params import DATA_PATH
from server.app.core_tool.file.file_agent.tools.file_text_reader import read_file_text

logger = logging.getLogger("AgentWorkbenchService")

class CoreMixin:
    def __init__(self) -> None:
        self.data_root = Path(DATA_PATH).resolve()
        self.agents_file = self.data_root / "agents.json"
        self.run_root = self.data_root / "agent_workbench" / "runs"
        self.conversation_file = self.data_root / "agent_workbench" / "conversations.json"
        self.avatar_root = self.data_root / "agent_workbench" / "avatars"
        self.builtin_avatar_root = self.avatar_root / "builtin"
        self.upload_avatar_root = self.avatar_root / "uploads"
        self._lock = threading.Lock()
        self._role_run_locks: dict[str, threading.Lock] = {}
        self._role_run_locks_guard = threading.Lock()
        self._inbox_cleanup_stop = threading.Event()
        self._inbox_cleanup_thread: Optional[threading.Thread] = None
        self._inbox_cleanup_interval_seconds = float(self.DEFAULT_INBOX_CLEANUP_INTERVAL_SECONDS)

    def _inbox_cleanup_loop(self) -> None:
        while not self._inbox_cleanup_stop.is_set():
            try:
                self.cleanup_expired_inbox_files()
            except Exception as exc:
                logger.warning("Agent inbox cleanup failed: %s", exc)
            self._inbox_cleanup_stop.wait(self._inbox_cleanup_interval_seconds)

    @staticmethod
    def _safe_read_preview(path: Path, *, max_chars: int = 220, max_bytes: int = 4096) -> str:
        try:
            text, source = read_file_text(path, max_chars=max_chars, max_bytes=max_bytes)
            if not str(source).startswith("file:"):
                return ""
            return str(text or "").strip()
        except Exception:
            return ""

    @staticmethod
    def _open_local_path(target: Path) -> None:
        resolved = target.resolve()
        if os.name == "nt":
            os.startfile(str(resolved))  # type: ignore[attr-defined]
            return
        if sys.platform == "darwin":
            subprocess.Popen(["open", str(resolved)])
            return
        subprocess.Popen(["xdg-open", str(resolved)])

    @staticmethod
    def _reveal_local_path(target: Path) -> None:
        resolved = target.resolve()
        if os.name == "nt":
            if resolved.is_file():
                subprocess.Popen(["explorer.exe", f"/select,{resolved}"])
                return
            os.startfile(str(resolved))  # type: ignore[attr-defined]
            return
        if sys.platform == "darwin":
            if resolved.is_file():
                subprocess.Popen(["open", "-R", str(resolved)])
                return
            subprocess.Popen(["open", str(resolved)])
            return
        reveal_target = resolved.parent if resolved.is_file() else resolved
        subprocess.Popen(["xdg-open", str(reveal_target)])

    @staticmethod
    def _has_tool_prefix(keys: Any, prefix: str) -> bool:
        return any(str(item or "").strip().startswith(prefix) for item in (keys or []))

    @classmethod
    def _has_any_tool_prefix(cls, keys: Any, prefixes: List[str]) -> bool:
        return any(cls._has_tool_prefix(keys, prefix) for prefix in prefixes)

    @staticmethod
    def _extract_final_text(result: Any) -> str:
        if not isinstance(result, dict):
            return str(result or "").strip()
        for key in ("final_text", "output_text", "message", "summary"):
            text = str(result.get(key) or "").strip()
            if text:
                return text
        structured = ((result.get("artifacts") or {}).get("structured_data") or {}) if isinstance(result.get("artifacts"), dict) else {}
        if isinstance(structured, dict):
            agent_result = structured.get("result") if isinstance(structured.get("result"), dict) else {}
            text = str(agent_result.get("final_assistant") or "").strip()
            if text:
                return text
        return ""

    @classmethod
    def _extract_execution_steps(cls, run: Dict[str, Any]) -> List[Dict[str, Any]]:
        result = run.get("result") if isinstance(run.get("result"), dict) else {}
        candidates: List[Any] = []
        if isinstance(result.get("steps"), list):
            candidates = list(result.get("steps") or [])
        structured = ((result.get("result") or {}) if isinstance(result.get("result"), dict) else {})
        if not candidates and isinstance(structured.get("execution_history"), list):
            candidates = list(structured.get("execution_history") or [])
        task_out = structured.get("task_out") if isinstance(structured.get("task_out"), dict) else {}
        if not candidates and isinstance(task_out.get("steps"), list):
            candidates = list(task_out.get("steps") or [])

        steps: List[Dict[str, Any]] = []
        route_decision = run.get("route_decision") if isinstance(run.get("route_decision"), dict) else {}
        if route_decision:
            steps.append(
                {
                    "index": len(steps) + 1,
                    "message_index": 0,
                    "action": "route",
                    "title": "工作台路由",
                    "detail": cls._truncate_text(
                        f"{route_decision.get('action') or 'act'}：{route_decision.get('reason') or ''}",
                        520,
                    ),
                }
            )
        for index, item in enumerate(candidates[:60], start=1):
            if not isinstance(item, dict):
                continue
            action = str(item.get("action") or item.get("type") or "").strip()
            source_index = item.get("index") if item.get("index") is not None else index
            if action == "tool_call":
                raw_tools = item.get("tools") or item.get("tool_names") or []
                if not isinstance(raw_tools, list):
                    raw_tools = [raw_tools]
                tools = [
                    str(tool or "").strip()
                    for tool in raw_tools
                    if str(tool or "").strip()
                ]
                title = "调用工具"
                detail = "、".join(tools)
                steps.append(
                    {
                        "index": len(steps) + 1,
                        "message_index": source_index,
                        "action": action,
                        "title": title,
                        "detail": cls._truncate_text(detail, 240),
                        "tools": tools[:8],
                    }
                )
                continue
            if action == "tool_result":
                tool_name = str(item.get("tool") or item.get("tool_name") or item.get("name") or "").strip()
                output = cls._truncate_text(item.get("output") or item.get("content") or item.get("result"), 520)
                steps.append(
                    {
                        "index": len(steps) + 1,
                        "message_index": source_index,
                        "action": action,
                        "title": f"{tool_name or '工具'} 返回",
                        "detail": output,
                        "tool": tool_name,
                    }
                )
                continue
            title = str(item.get("title") or item.get("name") or action or "执行步骤").strip()
            detail = cls._truncate_text(item.get("detail") or item.get("summary") or item.get("message") or item.get("content"), 520)
            steps.append(
                {
                    "index": len(steps) + 1,
                    "message_index": source_index,
                    "action": action or "step",
                    "title": title,
                    "detail": detail,
                }
            )
        return steps

    @staticmethod
    def _truncate_text(value: Any, limit: int = 500) -> str:
        text = str(value or "").strip()
        if len(text) <= limit:
            return text
        return text[:limit].rstrip() + "..."

    @classmethod
    def _compact_run(cls, run: Dict[str, Any]) -> Dict[str, Any]:
        user_message = run.get("user_message") or run.get("task")
        assistant_message = run.get("assistant_message") or run.get("final_text")
        return {
            "run_id": run.get("run_id"),
            "conversation_id": run.get("conversation_id") or run.get("agent_id"),
            "source_context": run.get("source_context") if isinstance(run.get("source_context"), dict) else {},
            "agent_id": run.get("agent_id"),
            "agent_name": run.get("agent_name"),
            "task": user_message,
            "user_message": user_message,
            "core_goal": run.get("core_goal"),
            "task_goal_id": run.get("task_goal_id"),
            "task_goal_title": run.get("task_goal_title"),
            "task_goal": run.get("task_goal") if isinstance(run.get("task_goal"), dict) else None,
            "task_goal_ids": run.get("task_goal_ids") if isinstance(run.get("task_goal_ids"), list) else [],
            "task_goal_titles": run.get("task_goal_titles") if isinstance(run.get("task_goal_titles"), list) else [],
            "task_goals": run.get("task_goals") if isinstance(run.get("task_goals"), list) else [],
            "task_goal_selection": run.get("task_goal_selection") if isinstance(run.get("task_goal_selection"), dict) else {},
            "route_decision": run.get("route_decision") if isinstance(run.get("route_decision"), dict) else {},
            "status": run.get("status"),
            "message": run.get("message"),
            "final_text": run.get("final_text"),
            "assistant_message": assistant_message,
            "error": run.get("error"),
            "created_at": run.get("created_at"),
            "updated_at": run.get("updated_at"),
            "started_at": run.get("started_at"),
            "finished_at": run.get("finished_at"),
            "work_dir": run.get("work_dir"),
            "workspace_root": run.get("workspace_root"),
            "materials_dir": run.get("materials_dir"),
            "process_dir": run.get("process_dir"),
            "results_dir": run.get("results_dir"),
            "execution_mode": run.get("execution_mode") or "collaborative",
            "cli_provider": run.get("cli_provider"),
            "turn_summary": run.get("turn_summary") if isinstance(run.get("turn_summary"), dict) else None,
            "execution_steps": cls._extract_execution_steps(run),
        }
