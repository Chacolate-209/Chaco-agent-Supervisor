from __future__ import annotations

import json
import logging
import os
import shutil
import time
import uuid
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from server.app.core_tool.core.execution_lanes import submit_workbench_call
from server.app.core_tool.core.task_io import normalize_text_list
from server.app.core_tool.agent_workbench._role_context import (
    append_work_record,
    classify_task_kind,
    extract_execution_report,
    extract_explicit_preference_signal,
    refresh_preferences_from_work_log,
)

logger = logging.getLogger("AgentWorkbenchService")

class RunMixin:
    def start_run(self, payload: Dict[str, Any], *, synchronous: bool = False) -> Dict[str, Any]:
        run = self._prepare_run(payload)
        self._ensure_role_conversation(
            agent_id=str(run.get("agent_id") or ""),
            conversation_id=str(run.get("conversation_id") or ""),
            title=str(run.get("user_message") or "")[:48],
        )
        self._write_run(run)
        try:
            from server.app.core_tool.delegate_agent.run_controller import cli_run_controller

            if not cli_run_controller.get(run["run_id"]):
                cli_run_controller.create(
                    run["run_id"],
                    scope="workbench",
                    provider=str(run.get("cli_provider") or ""),
                    metadata={
                        "agent_id": str(run.get("agent_id") or ""),
                        "conversation_id": str(run.get("conversation_id") or ""),
                    },
                )
        except Exception:
            logger.debug("failed to create workbench cli controller run", exc_info=True)
        if synchronous:
            return self._execute_run(run["run_id"])
        try:
            submit_workbench_call(self._execute_run, run["run_id"])
        except Exception as exc:
            now = self._now()
            run.update(
                {
                    "status": "failed",
                    "error": str(exc),
                    "message": "消息提交失败",
                    "finished_at": now,
                    "updated_at": now,
                }
            )
            self._write_run(run)
            raise
        return run

    def _read_role_conversations(self) -> List[Dict[str, Any]]:
        rows = self._read_json(getattr(self, "conversation_file", Path()), default=[])
        return [dict(item) for item in rows if isinstance(item, dict)] if isinstance(rows, list) else []

    def _write_role_conversations(self, rows: List[Dict[str, Any]]) -> None:
        path = Path(getattr(self, "conversation_file", self.data_root / "agent_workbench" / "conversations.json"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def _ensure_role_conversation(self, *, agent_id: str, conversation_id: str, title: str = "") -> Dict[str, Any]:
        agent_key = str(agent_id or "").strip()
        conversation_key = str(conversation_id or "").strip()
        if not agent_key or not conversation_key:
            return {}
        now = self._now()
        with self._lock:
            rows = self._read_role_conversations()
            for row in rows:
                if str(row.get("agent_id") or "") == agent_key and str(row.get("conversation_id") or "") == conversation_key:
                    row["updated_at"] = now
                    if title and not str(row.get("title") or "").strip():
                        row["title"] = title
                    self._write_role_conversations(rows)
                    return dict(row)
            row = {
                "agent_id": agent_key,
                "conversation_id": conversation_key,
                "title": title or conversation_key,
                "created_at": now,
                "updated_at": now,
            }
            rows.append(row)
            self._write_role_conversations(rows)
            return dict(row)

    def _remove_role_conversation(self, *, agent_id: str, conversation_id: str) -> None:
        agent_key = str(agent_id or "").strip()
        conversation_key = str(conversation_id or "").strip()
        if not agent_key or not conversation_key:
            return
        with self._lock:
            rows = self._read_role_conversations()
            filtered = [
                row for row in rows
                if not (str(row.get("agent_id") or "") == agent_key and str(row.get("conversation_id") or "") == conversation_key)
            ]
            if len(filtered) != len(rows):
                self._write_role_conversations(filtered)

    def list_runs(self, *, agent_id: str = "", conversation_id: str = "", cli_provider: str = "", limit: int = 20) -> List[Dict[str, Any]]:
        agent_key = str(agent_id or "").strip()
        conversation_key = str(conversation_id or "").strip()
        provider_key = str(cli_provider or "").strip().lower()
        max_items = min(max(int(limit or 20), 1), 100)
        items: List[Dict[str, Any]] = []
        if not self.run_root.exists():
            return items
        for run_file in self.run_root.glob("*/run.json"):
            run = self._read_json(run_file, default={})
            if not isinstance(run, dict):
                continue
            if agent_key and str(run.get("agent_id") or "").strip() != agent_key:
                continue
            run_conversation_id = str(run.get("conversation_id") or run.get("agent_id") or "").strip()
            if conversation_key and run_conversation_id != conversation_key:
                continue
            if provider_key and str(run.get("cli_provider") or "").strip().lower() != provider_key:
                continue
            items.append(self._compact_run(run))
        items.sort(key=lambda item: str(item.get("created_at") or ""), reverse=True)
        return items[:max_items]

    def list_conversations(self, *, agent_id: str = "", cli_provider: str = "", limit: int = 60) -> List[Dict[str, Any]]:
        agent_key = str(agent_id or "").strip()
        provider_key = str(cli_provider or "").strip().lower()
        max_items = min(max(int(limit or getattr(self, "DEFAULT_CONVERSATION_LIST_LIMIT", 60)), 1), 200)
        grouped: Dict[Tuple[str, str], Dict[str, Any]] = {}
        profiles = {str(item.get("id") or ""): item for item in self._read_agents() if isinstance(item, dict)}
        for row in self._read_role_conversations():
            run_agent_id = str(row.get("agent_id") or "").strip()
            conversation_id = str(row.get("conversation_id") or "").strip()
            if not run_agent_id or not conversation_id or (agent_key and run_agent_id != agent_key):
                continue
            grouped[(run_agent_id, conversation_id)] = {
                "agent_id": run_agent_id,
                "agent_name": str((profiles.get(run_agent_id) or {}).get("name") or run_agent_id),
                "conversation_id": conversation_id,
                "title": str(row.get("title") or self._format_conversation_title(agent_id=run_agent_id, conversation_id=conversation_id, source_context={})),
                "source_context": {},
                "run_count": 0,
                "active_count": 0,
                "latest_run_id": "",
                "latest_status": "",
                "latest_user_message": "",
                "latest_assistant_message": "",
                "created_at": str(row.get("created_at") or ""),
                "updated_at": str(row.get("updated_at") or ""),
                "last_at": str(row.get("updated_at") or row.get("created_at") or ""),
                "is_external": conversation_id.startswith("external:"),
                "cli_providers": [],
            }
        for run_file in (self.run_root.glob("*/run.json") if self.run_root.exists() else []):
            run = self._read_json(run_file, default={})
            if not isinstance(run, dict):
                continue
            run_agent_id = str(run.get("agent_id") or "").strip()
            if agent_key and run_agent_id != agent_key:
                continue
            if provider_key and str(run.get("cli_provider") or "").strip().lower() != provider_key:
                continue
            conversation_id = str(run.get("conversation_id") or run_agent_id or "").strip()
            if not run_agent_id or not conversation_id:
                continue
            key = (run_agent_id, conversation_id)
            status = str(run.get("status") or "").strip()
            created_at = str(run.get("created_at") or "").strip()
            updated_at = str(run.get("updated_at") or created_at).strip()
            last_at = updated_at or created_at
            source_context = run.get("source_context") if isinstance(run.get("source_context"), dict) else {}
            item = grouped.get(key)
            if item is None:
                item = {
                    "agent_id": run_agent_id,
                    "agent_name": str(run.get("agent_name") or run_agent_id),
                    "conversation_id": conversation_id,
                    "title": self._format_conversation_title(
                        agent_id=run_agent_id,
                        conversation_id=conversation_id,
                        source_context=source_context,
                    ),
                    "source_context": source_context,
                    "run_count": 0,
                    "active_count": 0,
                    "latest_run_id": "",
                    "latest_status": "",
                    "latest_user_message": "",
                    "latest_assistant_message": "",
                    "created_at": created_at,
                    "updated_at": updated_at,
                    "last_at": last_at,
                    "is_external": conversation_id.startswith("external:"),
                    "cli_providers": [],
                }
                grouped[key] = item
            item["run_count"] = int(item.get("run_count") or 0) + 1
            if status in {"queued", "running"}:
                item["active_count"] = int(item.get("active_count") or 0) + 1
            if created_at and (not item.get("created_at") or created_at < str(item.get("created_at") or "")):
                item["created_at"] = created_at
            if last_at >= str(item.get("last_at") or ""):
                item.update(
                    {
                        "latest_run_id": str(run.get("run_id") or ""),
                        "latest_status": status,
                        "latest_user_message": self._trim_for_context(
                            str(run.get("user_message") or run.get("task") or ""),
                            limit=160,
                        ),
                        "latest_assistant_message": self._trim_for_context(
                            str(run.get("assistant_message") or run.get("final_text") or run.get("message") or ""),
                            limit=160,
                        ),
                        "source_context": source_context or item.get("source_context") or {},
                        "updated_at": updated_at,
                        "last_at": last_at,
                    }
                )
        items = list(grouped.values())
        if agent_key:
            profile = self._get_profile(agent_key) or {}
            sessions = profile.get("cli_sessions") if isinstance(profile.get("cli_sessions"), list) else []
            for row in sessions:
                if not isinstance(row, dict):
                    continue
                cid = str(row.get("conversation_id") or "").strip()
                provider = str(row.get("provider") or profile.get("cli_provider") or "").strip().lower()
                if not cid:
                    continue
                key = (agent_key, cid)
                item = grouped.get(key)
                if item is None:
                    item = {
                        "agent_id": agent_key,
                        "agent_name": str(profile.get("name") or agent_key),
                        "conversation_id": cid,
                        "title": str(row.get("title") or cid),
                        "source_context": {},
                        "run_count": 0,
                        "active_count": 0,
                        "latest_run_id": "",
                        "latest_status": "",
                        "latest_user_message": "",
                        "latest_assistant_message": "",
                        "created_at": str(row.get("created_at") or ""),
                        "updated_at": str(row.get("updated_at") or ""),
                        "last_at": str(row.get("updated_at") or row.get("created_at") or ""),
                        "is_external": cid.startswith("external:"),
                        "cli_providers": [],
                    }
                    grouped[key] = item
                item.setdefault("cli_providers", [])
                if provider and provider not in item["cli_providers"]:
                    item["cli_providers"].append(provider)
                if provider == provider_key:
                    item["native_session_id"] = row.get("native_session_id") or item.get("native_session_id")
                    item["is_cli_session"] = True
                    item["cli_provider"] = provider
                if row.get("title") and not item.get("title"):
                    item["title"] = row.get("title")
        items = list(grouped.values())
        items.sort(key=lambda item: str(item.get("last_at") or ""), reverse=True)
        return items[:max_items]

    def get_run(self, run_id: str) -> Optional[Dict[str, Any]]:
        key = str(run_id or "").strip()
        if not key:
            return None
        run = self._read_json(self._run_file(key), default={})
        return run if isinstance(run, dict) and run else None

    def get_compact_run(self, run_id: str) -> Optional[Dict[str, Any]]:
        run = self.get_run(run_id)
        return self._compact_run(run) if isinstance(run, dict) and run else None

    def delete_conversation(self, *, agent_id: str, conversation_id: str) -> Dict[str, Any]:
        agent_key = str(agent_id or "").strip()
        conversation_key = str(conversation_id or "").strip()
        if not agent_key:
            raise ValueError("agent_id 不能为空")
        if not conversation_key:
            raise ValueError("conversation_id 不能为空")
        run_dirs: List[Path] = []
        active_run_ids: List[str] = []
        for run_file in self.run_root.glob("*/run.json") if self.run_root.exists() else []:
            run = self._read_json(run_file, default={})
            if not isinstance(run, dict):
                continue
            if str(run.get("agent_id") or "").strip() != agent_key:
                continue
            run_conversation_id = str(run.get("conversation_id") or run.get("agent_id") or "").strip()
            if run_conversation_id != conversation_key:
                continue
            status = str(run.get("status") or "").strip()
            if status in {"queued", "running"}:
                active_run_ids.append(str(run.get("run_id") or run_file.parent.name))
                continue
            run_dirs.append(run_file.parent)
        if active_run_ids:
            raise ValueError("会话仍有任务正在排队或运行，完成后再删除")

        deleted_count = 0
        if self.run_root.exists() and run_dirs:
            root = self.run_root.resolve()
            with self._lock:
                for run_dir in run_dirs:
                    target = run_dir.resolve()
                    try:
                        target.relative_to(root)
                    except Exception:
                        continue
                    if not target.exists() or not target.is_dir():
                        continue
                    shutil.rmtree(target)
                    deleted_count += 1
        self._unbind_cli_conversation(agent_key, conversation_key)
        self._remove_role_conversation(agent_id=agent_key, conversation_id=conversation_key)
        return {
            "success": True,
            "agent_id": agent_key,
            "conversation_id": conversation_key,
            "deleted_count": deleted_count,
        }

    def _unbind_cli_conversation(self, agent_id: str, conversation_id: str) -> None:
        from server.app.core_tool.agent_workbench._cli import normalize_cli_sessions

        agent_key = str(agent_id or "").strip()
        conversation_key = str(conversation_id or "").strip()
        if not agent_key or not conversation_key:
            return
        with self._lock:
            agents = self._read_agents()
            changed = False
            for item in agents:
                if not isinstance(item, dict) or str(item.get("id") or "") != agent_key:
                    continue
                sessions = normalize_cli_sessions(item.get("cli_sessions"))
                next_sessions = [row for row in sessions if row.get("conversation_id") != conversation_key]
                if len(next_sessions) != len(sessions):
                    item["cli_sessions"] = next_sessions
                    changed = True
                break
            if changed:
                self._write_agents(agents)

    def _prepare_run(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        agent_id = str(payload.get("agent_id") or "").strip()
        if not agent_id:
            raise ValueError("agent_id 不能为空")
        profile = self._get_profile(agent_id)
        if not profile:
            raise ValueError("智能体不存在")

        user_message = str(payload.get("message") or payload.get("task") or "").strip()
        if not user_message:
            raise ValueError("用户消息不能为空")

        from server.app.core_tool.agent_workbench._cli import resolve_profile_cli_provider

        try:
            selected_cli_provider = resolve_profile_cli_provider(profile, "")
        except ValueError as exc:
            raise ValueError(str(exc)) from exc
        if not selected_cli_provider:
            raise ValueError("角色还没有绑定 CLI")

        # One role, one CLI, one conversation.  The old execution modes and task
        # modules are gone; a run always continues the bound CLI session.
        execution_mode = "direct"
        profile_conversation = str(profile.get("conversation_id") or "").strip()
        conversation_input = str(payload.get("conversation_id") or "").strip() or profile_conversation
        conversation_id = self._normalize_run_conversation_id(conversation_input, agent_id)

        from server.app.core_tool.agent_workbench._cli import normalize_cli_sessions

        contract_version = max(1, int(profile.get("contract_version") or 1))
        session_rows = normalize_cli_sessions(profile.get("cli_sessions"))
        bound_session = next(
            (
                item for item in session_rows
                if str(item.get("conversation_id") or "") == conversation_id
                and str(item.get("provider") or "") == selected_cli_provider
            ),
            None,
        )
        if not str((bound_session or {}).get("native_session_id") or "").strip():
            contract_mode = "bootstrap"
        elif int((bound_session or {}).get("contract_version") or 0) < contract_version:
            contract_mode = "refresh"
        else:
            contract_mode = "continuation"

        core_goal = str(profile.get("core_goal") or profile.get("task_template") or "").strip()
        persona = str(profile.get("persona") or "").strip()
        custom_system_prompt = str(profile.get("system_prompt") or "").strip()
        recent_context: List[str] = []

        dirs = self._ensure_run_workspace(profile)
        work_dir = str(dirs["workspace_root"])
        # No sandbox restrictions in the simplified model: the CLI may read and
        # write anywhere inside the user-chosen workspace.
        file_read_paths = [work_dir]
        file_write_paths = [work_dir]
        system_prompt = "\n".join(
            part for part in (persona, str(profile.get("duties") or "").strip()) if part
        )
        runtime_task = self._build_runtime_task(user_message, recent_context)
        run_time_suffix = time.strftime("%Y%m%d-%H%M%S")

        run_id = f"awr-{run_time_suffix}-{uuid.uuid4().hex[:8]}"
        now = self._now()
        return {
            "run_id": run_id,
            "conversation_id": conversation_id,
            "source_context": payload.get("source_context") if isinstance(payload.get("source_context"), dict) else {},
            "agent_id": agent_id,
            "agent_name": str(profile.get("name") or agent_id),
            "task": user_message,
            "user_message": user_message,
            "runtime_task": runtime_task,
            "core_goal": core_goal,
            "persona": persona,
            "custom_system_prompt": custom_system_prompt,
            "recent_context": recent_context,
            "task_goal_id": "",
            "task_goal_title": "",
            "task_goal": None,
            "task_goal_ids": [],
            "task_goal_titles": [],
            "task_goals": [],
            "task_goal_selection": {},
            "route_decision": {},
            "status": "queued",
            "message": "已接收，等待处理",
            "created_at": now,
            "updated_at": now,
            "started_at": "",
            "finished_at": "",
            "work_dir": work_dir,
            "workspace_root": str(dirs["workspace_root"]),
            "chaco_dir": str(dirs.get("chaco_root") or ""),
            "preferences_path": str(dirs.get("preferences_path") or profile.get("preferences_path") or ""),
            "work_log_path": str(dirs.get("work_log_path") or profile.get("work_log_path") or ""),
            "role_skills_root": str(dirs.get("role_skills_root") or profile.get("role_skills_root") or ""),
            "runtime_skills_root": str(dirs.get("runtime_skills_root") or dirs.get("role_skills_root") or profile.get("role_skills_root") or ""),
            "materials_dir": str(dirs["materials_dir"]),
            "process_dir": str(dirs["work_dir"]),
            "results_dir": str(dirs["results_dir"]),
            "warehouse_source_paths": [],
            "file_system_read_paths": file_read_paths,
            "file_system_write_paths": file_write_paths,
            "allowed_tool_keys": [],
            "function_package_id": "",
            "workspace_skills": [],
            "execution_mode": execution_mode,
            "cli_provider": selected_cli_provider,
            "contract_mode": contract_mode,
            "contract_version": contract_version,
            "system_prompt": system_prompt,
            "run_time_suffix": run_time_suffix,
            "result": None,
            "final_text": "",
            "assistant_message": "",
            "error": "",
        }

    def _execute_run(self, run_id: str) -> Dict[str, Any]:
        run = self.get_run(run_id)
        if not run:
            raise ValueError("run not found")
        agent_id = str(run.get("agent_id") or "").strip() or "__unknown__"
        with self._role_lock(agent_id):
            return self._execute_run_serial(run_id)

    def _role_lock(self, agent_id: str):
        guard = getattr(self, "_role_run_locks_guard", None)
        if guard is None:
            guard = threading.Lock()
            self._role_run_locks_guard = guard
        with guard:
            locks = getattr(self, "_role_run_locks", None)
            if locks is None:
                locks = {}
                self._role_run_locks = locks
            role_lock = locks.setdefault(agent_id, threading.Lock())
        # A role owns one workspace and provider-session set. Keep its runs
        # sequential even while the global workbench lane serves other roles.
        return role_lock

    def _execute_run_serial(self, run_id: str) -> Dict[str, Any]:
        run = self.get_run(run_id)
        if not run:
            raise ValueError("run not found")
        now = self._now()
        run.update({"status": "running", "message": "智能体正在处理消息", "started_at": now, "updated_at": now})
        self._write_run(run)
        try:
            # The simplified workbench has one execution path: the role's
            # bound CLI, always resumed in its workspace.
            result = self._execute_cli_run(run)
            final_text = self._extract_final_text(result)
            final_text, execution_report = extract_execution_report(final_text)
            success = bool(result.get("success", False)) if isinstance(result, dict) else False
            now = self._now()
            run.update(
                {
                    "status": "completed" if success else "failed",
                    "message": final_text or ("处理完成" if success else "处理失败"),
                    "final_text": final_text,
                    "assistant_message": final_text,
                    "result": result,
                    "execution_report": execution_report,
                    "error": "" if success else str((result or {}).get("message") or "处理失败"),
                    "finished_at": now,
                    "updated_at": now,
                }
            )
        except Exception as exc:
            logger.exception("agent workbench run failed: %s", run_id)
            now = self._now()
            run.update(
                {
                    "status": "failed",
                    "message": str(exc),
                    "error": str(exc),
                    "finished_at": now,
                    "updated_at": now,
                }
            )
        # Always record process summary for next-turn schedule context.
        try:
            run["turn_summary"] = self._build_turn_summary(run)
        except Exception:
            logger.debug("turn_summary build failed", exc_info=True)
        try:
            self._append_role_work_record(run)
        except Exception:
            logger.debug("role work record append failed", exc_info=True)
        self._write_run(run)
        self._publish_run_result(run)
        return run

    def _publish_run_result(self, run: Dict[str, Any]) -> None:
        """Push a finished role run to the phone (same channel as schedule results)."""
        try:
            status = str(run.get("status") or "")
            if status not in {"completed", "failed"}:
                return
            agent_name = str(run.get("agent_name") or run.get("agent_id") or "角色").strip()
            text = str(
                run.get("assistant_message") or run.get("final_text") or run.get("message") or ""
            ).strip()
            if not text:
                text = str(run.get("error") or "").strip()
            if not text:
                text = "已完成" if status == "completed" else "处理失败"
            payload = {
                "type": "agent_workbench_result",
                "data": f"{agent_name}：{text[:600]}",
                "affair": agent_name,
                "agent_id": str(run.get("agent_id") or ""),
                "agent_name": agent_name,
                "run_id": str(run.get("run_id") or ""),
                "conversation_id": str(run.get("conversation_id") or ""),
                "run_status": status,
            }
            from server.app.core_tool.core.main_manager.DailyRefreshManager import daily_refresh_manager

            daily_refresh_manager.put_message(json.dumps(payload, ensure_ascii=False), type=2)
        except Exception:
            logger.warning("workbench result push failed", exc_info=True)

    def _append_role_work_record(self, run: Dict[str, Any]) -> None:
        """Append one compact, role-private record for every finished run."""
        agent_id = str(run.get("agent_id") or "").strip()
        if not agent_id or str(run.get("status") or "") not in {"completed", "failed"}:
            return
        profile = self._get_profile(agent_id)
        if not profile:
            return
        dirs = self._ensure_profile_workspace(profile)
        path_text = str(dirs.get("work_log_path") or profile.get("work_log_path") or "").strip()
        if not path_text:
            return
        path = Path(path_text)
        turn = run.get("turn_summary") if isinstance(run.get("turn_summary"), dict) else {}
        report = run.get("execution_report") if isinstance(run.get("execution_report"), dict) else {}
        result = run.get("result") if isinstance(run.get("result"), dict) else {}
        result_payload = result.get("result") if isinstance(result.get("result"), dict) else {}
        model = str(
            result_payload.get("model")
            or result.get("model")
            or ""
        ).strip()
        task_text = str(run.get("user_message") or run.get("task") or "")
        skills_root_text = str(dirs.get("role_skills_root") or profile.get("role_skills_root") or "").strip()
        try:
            assigned_skills = (
                sorted({path.parent.name for path in Path(skills_root_text).rglob("SKILL.md") if path.is_file()})
                if skills_root_text
                else list(run.get("workspace_skills") or [])
            )
        except OSError:
            assigned_skills = list(run.get("workspace_skills") or [])
        assigned_by_key = {str(item).strip().lower(): str(item).strip() for item in assigned_skills if str(item).strip()}
        used_skills = []
        for item in report.get("used_skills") or []:
            matched = assigned_by_key.get(str(item or "").strip().lower())
            if matched and matched not in used_skills:
                used_skills.append(matched)
        record = {
            "schema_version": 1,
            "run_id": str(run.get("run_id") or ""),
            "conversation_id": str(run.get("conversation_id") or agent_id),
            "status": str(run.get("status") or ""),
            "cli_provider": str(run.get("cli_provider") or ""),
            "model": model,
            "started_at": str(run.get("started_at") or ""),
            "finished_at": str(run.get("finished_at") or run.get("updated_at") or ""),
            "task_kind": classify_task_kind(" ".join([task_text, str(run.get("task_goal_title") or "")])),
            "task": self._truncate_text(task_text, limit=240),
            "summary": self._truncate_text(run.get("final_text") or turn.get("text"), limit=360),
            "skills": used_skills,
            "tools": list(turn.get("tools") or []),
            "validation": list(report.get("validation") or []),
            "lessons": list(report.get("lessons") or []),
            "preference_signal": extract_explicit_preference_signal(task_text),
            "error": self._truncate_text(run.get("error"), limit=240),
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            if not append_work_record(path, record):
                return
        refresh_preferences_from_work_log(
            dirs.get("workspace_root") or "",
            allowed_cli_providers=list(profile.get("allowed_cli_providers") or []),
        )

    def list_role_work_records(self, agent_id: str, *, limit: int = 80) -> List[Dict[str, Any]]:
        profile = self._get_profile(str(agent_id or "").strip())
        if not profile:
            raise ValueError("智能体不存在")
        dirs = self._ensure_profile_workspace(profile)
        path_text = str(dirs.get("work_log_path") or profile.get("work_log_path") or "").strip()
        if not path_text:
            return []
        path = Path(path_text)
        if not path.exists():
            return []
        from server.app.core_tool.agent_workbench._role_context import read_work_records

        with self._lock:
            rows = read_work_records(path, limit=min(max(int(limit or 80), 1), 300))
        rows.sort(key=lambda item: str(item.get("finished_at") or ""), reverse=True)
        return rows[: min(max(int(limit or 80), 1), 300)]

    def role_invocation_statistics(self) -> Dict[str, Any]:
        profiles = {str(item.get("id") or ""): item for item in self.list_profiles()}
        grouped: Dict[str, Dict[str, Any]] = {}
        daily: Dict[str, int] = {}
        for run_file in (self.run_root.glob("*/run.json") if self.run_root.exists() else []):
            run = self._read_json(run_file, default={})
            if not isinstance(run, dict):
                continue
            agent_id = str(run.get("agent_id") or "").strip()
            if not agent_id:
                continue
            item = grouped.setdefault(agent_id, {
                "agent_id": agent_id,
                "agent_name": str((profiles.get(agent_id) or {}).get("name") or run.get("agent_name") or agent_id),
                "total": 0,
                "completed": 0,
                "failed": 0,
                "running": 0,
                "providers": {},
                "last_at": "",
            })
            status = str(run.get("status") or "unknown")
            item["total"] += 1
            if status in {"completed", "failed", "running"}:
                item[status] += 1
            provider = str(run.get("cli_provider") or "unknown").strip() or "unknown"
            item["providers"][provider] = int(item["providers"].get(provider) or 0) + 1
            stamp = str(run.get("finished_at") or run.get("created_at") or "")
            if stamp > item["last_at"]:
                item["last_at"] = stamp
            day = stamp[:10]
            if day:
                daily[day] = int(daily.get(day) or 0) + 1
        roles = sorted(grouped.values(), key=lambda item: (-int(item["total"]), item["agent_name"]))
        return {
            "roles": roles,
            "daily": [{"date": key, "count": daily[key]} for key in sorted(daily)],
            "summary": {
                "total_runs": sum(int(item["total"]) for item in roles),
                "role_count": len(roles),
                "completed": sum(int(item["completed"]) for item in roles),
                "failed": sum(int(item["failed"]) for item in roles),
            },
        }

    def _build_turn_summary(self, run: Dict[str, Any]) -> Dict[str, Any]:
        """Compact process record for next-round scheduling (anti re-do / state)."""
        route = run.get("route_decision") if isinstance(run.get("route_decision"), dict) else {}
        result = run.get("result") if isinstance(run.get("result"), dict) else {}
        tool_names: List[str] = []
        steps = result.get("steps") if isinstance(result.get("steps"), list) else []
        nested = result.get("result") if isinstance(result.get("result"), dict) else {}
        if not steps and isinstance(nested.get("execution_history"), list):
            steps = nested.get("execution_history") or []
        for item in steps[:40]:
            if not isinstance(item, dict):
                continue
            action = str(item.get("action") or item.get("type") or item.get("mode") or "").strip()
            if action in {"tool_call", "tool"} or item.get("tools") or item.get("tool"):
                raw = item.get("tools") or item.get("tool_names") or item.get("tool") or []
                if not isinstance(raw, list):
                    raw = [raw]
                for t in raw:
                    name = str(t or "").strip()
                    if name and name not in tool_names:
                        tool_names.append(name)
            elif str(item.get("tool") or "").strip():
                name = str(item.get("tool") or "").strip()
                if name not in tool_names:
                    tool_names.append(name)
        flow = str(route.get("action") or "coordinate")
        summary_text = (
            f"flow={flow}; status={run.get('status')}; "
            f"tools={','.join(tool_names[:8]) or 'none'}"
        )
        return {
            "flow": flow,
            "action": route.get("action") or "coordinate",
            "status": run.get("status"),
            "tools": tool_names[:12],
            "error": str(run.get("error") or "")[:200],
            "text": summary_text[:500],
        }

    @staticmethod
    def _normalize_run_conversation_id(value: Any, fallback_agent_id: str) -> str:
        text = str(value or "").strip()
        if text:
            return text
        return str(fallback_agent_id or "").strip()

    @classmethod
    def _recent_context_limit(cls) -> int:
        try:
            value = int(os.getenv("CHACO_WORKBENCH_RECENT_CONTEXT_LIMIT", str(cls.DEFAULT_RECENT_CONTEXT_LIMIT)) or cls.DEFAULT_RECENT_CONTEXT_LIMIT)
        except Exception:
            value = cls.DEFAULT_RECENT_CONTEXT_LIMIT
        return min(max(value, 1), 30)

    @staticmethod
    def _trim_for_context(text: str, *, limit: int) -> str:
        preview = " ".join(text.split())
        return preview if len(preview) <= limit else preview[:limit - 1] + "…"

    @classmethod
    def _format_conversation_title(
        cls,
        *,
        agent_id: str,
        conversation_id: str,
        source_context: Dict[str, Any],
    ) -> str:
        conversation = str(conversation_id or "").strip()
        if conversation == str(agent_id or "").strip():
            return "工作台默认"
        source_type = str(source_context.get("source_type") or "").strip()
        platform = str(source_context.get("platform") or "").strip().lower()
        sender_name = str(source_context.get("sender_name") or "").strip()
        sender_id = str(source_context.get("sender_id") or "").strip()
        source_conversation = str(source_context.get("conversation_id") or "").strip()
        platform_label = {
            "qq": "QQ",
            "wechat": "微信",
            "weixin": "微信",
            "feishu": "飞书",
        }.get(platform, platform.upper() if platform else "外部")
        display_id = sender_name or sender_id or source_conversation
        if source_type:
            return f"{source_type}" + (f" · {source_conversation or display_id}" if (source_conversation or display_id) else "")
        if conversation.startswith("manual:"):
            return "工作台会话"
        if conversation.startswith("external:"):
            parts = conversation.split(":")
            if len(parts) >= 5:
                source = parts[1]
                platform_text = parts[2].upper() if parts[2] else "外部"
                return f"{platform_text} {source} · {parts[-1]}"
        return cls._trim_for_context(conversation, limit=64)

    @staticmethod
    def _build_runtime_task(user_message: str, recent_context: str) -> str:
        if not recent_context:
            return "用户最新消息：\n" + user_message
        return recent_context + "\n\n用户最新消息：\n" + user_message

    def _recover_interrupted_runs(self) -> int:
        """Fail queued/running runs left over from a previous server process."""
        if not self.run_root.exists():
            return 0
        recovered = 0
        now = self._now()
        for path in self.run_root.glob("*/run.json"):
            run = self._read_json(path, default={})
            if not isinstance(run, dict):
                continue
            if str(run.get("status") or "") not in {"queued", "running"}:
                continue
            run.update(
                {
                    "status": "failed",
                    "error": "server_restarted",
                    "message": "服务重启，任务已中断",
                    "finished_at": now,
                    "updated_at": now,
                }
            )
            try:
                self._write_run(run)
                recovered += 1
            except Exception:
                logger.warning("failed to recover workbench run %s", path, exc_info=True)
        return recovered

    def _run_file(self, run_id: str) -> Path:
        return self.run_root / str(run_id or "").strip() / "run.json"

    def _write_run(self, run: Dict[str, Any]) -> None:
        run_id = str(run.get("run_id") or "").strip()
        if not run_id:
            raise ValueError("run_id is required")
        path = self._run_file(run_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(run, ensure_ascii=False, indent=2), encoding="utf-8")
