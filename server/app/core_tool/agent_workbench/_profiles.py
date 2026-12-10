from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from server.app.core_tool.agent_workbench._common import _normalize_bool
from server.app.core_tool.core.task_io import normalize_text_list

logger = logging.getLogger("AgentWorkbenchService")

_RETIRED_PROFILE_KEYS = (
    "knowledgeBases",
    "knowledge_bases",
    "capabilities",
    "selected_skill_ids",
    "skills",
    "skill_text",
    "model_config",
    "can_delegate",
    "private_kb",
    "private_kb_ready",
    "project_status_path",
    "operation_tips_path",
    "guidance_path",
)

class ProfileMixin:
    def list_profiles(self) -> List[Dict[str, Any]]:
        return [self._format_profile(item) for item in self._read_agents()]

    def create_profile(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        name = str(payload.get("name") or "").strip()
        if not name:
            raise ValueError("智能体名称不能为空")
        with self._lock:
            agents = self._read_agents()
            package_id = str(payload.get("role_design_package_id") or "").strip()
            if package_id:
                for item in agents:
                    if isinstance(item, dict) and item.get("role_design_package_id") == package_id:
                        return self._format_profile(item)
            if any(str(item.get("name") or "").strip() == name for item in agents if isinstance(item, dict)):
                raise ValueError("智能体名称已存在")
            profile = self._normalize_profile_payload(
                payload,
                existing={
                    "id": f"agent-{int(time.time() * 1000)}",
                    "role": "role_agent",
                    "is_fixed_agent": True,
                },
                require_name=True,
            )
            written = self._sync_role_documents(profile)
            if written.get("persona_path"):
                profile["role_definition_path"] = written["persona_path"]
            agents.append(profile)
            self._write_agents(agents)
        return self._format_profile(profile)

    def update_profile(self, agent_id: str, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        key = str(agent_id or "").strip()
        if not key:
            raise ValueError("agent_id 不能为空")
        with self._lock:
            agents = self._read_agents()
            index = next(
                (i for i, item in enumerate(agents) if isinstance(item, dict) and str(item.get("id")) == key),
                -1,
            )
            if index < 0:
                return None
            current = dict(agents[index])
            name = payload.get("name")
            if name is not None:
                normalized = str(name or "").strip()
                if not normalized:
                    raise ValueError("智能体名称不能为空")
                if any(
                    isinstance(item, dict)
                    and str(item.get("id")) != key
                    and str(item.get("name") or "").strip() == normalized
                    for item in agents
                ):
                    raise ValueError("智能体名称已存在")
            agents[index] = self._normalize_profile_payload(payload, existing=current, require_name=False)
            if "core_goal" in payload or "task_template" in payload:
                brief_path = self._write_task_brief_file(agents[index])
                agents[index]["task_brief_path"] = brief_path
            if any(
                key in payload
                for key in (
                    "name",
                    "core_goal",
                    "task_template",
                    "persona",
                    "system_prompt",
                    "duties",
                    "rules",
                    "workspace_dir",
                    "cli_provider",
                )
            ):
                written = self._sync_role_documents(agents[index])
                if written.get("persona_path"):
                    agents[index]["role_definition_path"] = written["persona_path"]
            self._write_agents(agents)
        return self._format_profile(agents[index])

    def delete_profile(self, agent_id: str) -> Optional[Dict[str, Any]]:
        """Remove a role record while leaving its workspace recoverable on disk."""
        key = str(agent_id or "").strip()
        if not key:
            raise ValueError("agent_id 不能为空")
        with self._lock:
            agents = self._read_agents()
            index = next(
                (i for i, item in enumerate(agents) if isinstance(item, dict) and str(item.get("id")) == key),
                -1,
            )
            if index < 0:
                return None
            deleted = self._sanitize_profile_for_storage(agents.pop(index))
            self._write_agents(agents)
        return deleted

    def _get_profile(self, agent_id: str) -> Optional[Dict[str, Any]]:
        key = str(agent_id or "").strip()
        for item in self._read_agents():
            if isinstance(item, dict) and str(item.get("id")) == key:
                return self._format_profile(item)
        return None

    def _format_profile(self, raw: Dict[str, Any]) -> Dict[str, Any]:
        item = dict(raw or {})
        for retired_key in _RETIRED_PROFILE_KEYS:
            item.pop(retired_key, None)
        core_goal = str(
            item.get("core_goal") or item.get("task_template") or item.get("duties") or ""
        ).strip()
        item.setdefault("persona", "")
        item.setdefault("system_prompt", "")
        item.setdefault("duties", "")
        item.setdefault("rules", "")
        item["conversation_id"] = str(
            item.get("conversation_id") or f"role-{str(item.get('id') or '').strip()}"
        ).strip()
        item["workspace_dir"] = str(item.get("workspace_dir") or "").strip()
        item["contract_version"] = max(1, int(item.get("contract_version") or 1))
        item["core_goal"] = core_goal
        item["task_template"] = core_goal
        item.setdefault("allowed_tool_keys", [])
        item.setdefault("function_package_id", "")
        item.setdefault("workspace_skills", [])
        from server.app.core_tool.agent_workbench._cli import (
            normalize_allowed_cli_providers,
            normalize_cli_provider,
            normalize_cli_sessions,
        )

        provider = normalize_cli_provider(item.get("cli_provider"))
        legacy_allowed = normalize_allowed_cli_providers(
            item.get("allowed_cli_providers"),
            default_provider=provider,
        )
        if not provider and legacy_allowed:
            provider = legacy_allowed[0]
        item["cli_provider"] = provider
        item["allowed_cli_providers"] = [provider] if provider else []
        item["cli_sessions"] = normalize_cli_sessions(item.get("cli_sessions"), default_provider=item["cli_provider"])
        if not isinstance(item.get("default_task_package"), dict):
            item["default_task_package"] = {}
        item["task_brief_path"] = str(item.get("task_brief_path") or "").strip()
        item.setdefault("tool_bindings", [])
        item.setdefault("task_goals", [])
        item.setdefault("role", "role_agent")
        item.setdefault("is_fixed_agent", True)
        item.setdefault("personality_trait", "moderate")
        item["allowed_tool_keys"] = normalize_text_list(item.get("allowed_tool_keys"))
        item["function_package_id"] = str(item.get("function_package_id") or "").strip()
        item["workspace_skills"] = normalize_text_list(item.get("workspace_skills"))
        item["task_goals"] = self._normalize_task_goals(item.get("task_goals"))
        item["schedule"] = self._normalize_role_schedule(item.get("schedule"), item["task_goals"])
        item["schedule_state"] = self._read_role_schedule_state().get(str(item.get("id") or ""), {})
        item["task_goals"] = self._strip_schedule_trigger_bindings(item["task_goals"])
        item["result_archive_root"] = self._normalize_result_archive_root(item.get("result_archive_root"))
        if item["result_archive_root"] == "weekly_reports":
            # The knowledge weekly-report role is kept for compatibility but is
            # intentionally not scheduled: weekly digests now live in Source Hub.
            schedule = dict(item.get("schedule") or {})
            schedule["enabled"] = False
            item["schedule"] = schedule
        avatar = self._format_avatar(item)
        item["avatar_type"] = avatar["type"]
        item["avatar_value"] = avatar["value"]
        item["avatar_url"] = avatar["url"]
        item["avatar_label"] = avatar["label"]
        item["avatar"] = avatar
        dirs = self._ensure_profile_workspace(item)
        item["workspace_root"] = str(dirs["workspace_root"])
        item["chaco_dir"] = str(dirs.get("chaco_root") or (Path(str(dirs["workspace_root"])) / ".chaco"))
        item["persona_path"] = str(dirs.get("persona_path") or "")
        item["rules_path"] = str(dirs.get("rules_path") or "")
        item["materials_dir"] = str(dirs["materials_dir"])
        item["process_dir"] = str(dirs["work_dir"])
        item["results_dir"] = str(dirs["results_dir"])
        item["work_dir"] = str(dirs["workspace_root"])
        if not item.get("task_brief_path"):
            item["task_brief_path"] = str(Path(str(dirs["workspace_root"])) / "任务说明.md")
        item["preferences_path"] = str(dirs.get("preferences_path") or "")
        item["work_log_path"] = str(
            dirs.get("work_log_path")
            or (Path(str(dirs["workspace_root"])) / "WORK_LOG.jsonl")
        )
        item["role_skills_root"] = str(
            dirs.get("role_skills_root")
            or (Path(str(dirs["workspace_root"])) / "skills")
        )
        role_definition_path = self._write_role_definition_file(item)
        item["role_definition_path"] = str(
            role_definition_path
            or item.get("persona_path")
            or (Path(str(dirs["workspace_root"])) / ".chaco" / "persona.md")
        )
        return item

    def _normalize_profile_payload(
        self,
        payload: Dict[str, Any],
        *,
        existing: Dict[str, Any],
        require_name: bool,
    ) -> Dict[str, Any]:
        current = dict(existing or {})
        previous_contract = int(current.get("contract_version") or 0)
        previous_role_text = {
            field: str(current.get(field) or "").strip()
            for field in ("name", "persona", "system_prompt", "duties", "rules")
        }
        for field in ("name", "persona", "system_prompt", "duties", "rules"):
            if field in payload:
                current[field] = str(payload.get(field) or "").strip()
        contract_changed = any(
            str(current.get(field) or "").strip() != previous_role_text[field]
            for field in previous_role_text
        )
        if contract_changed:
            current["contract_version"] = previous_contract + 1 if previous_contract else 1

        if "workspace_dir" in payload:
            raw_workspace = str(payload.get("workspace_dir") or "").strip()
            if not raw_workspace:
                raise ValueError("请选择角色工作区")
            workspace_path = Path(raw_workspace).expanduser()
            if not workspace_path.is_absolute():
                raise ValueError("工作区必须是绝对路径")
            if not workspace_path.exists() or not workspace_path.is_dir():
                raise ValueError("工作区不存在或不是目录")
            resolved_workspace = str(workspace_path.resolve())
            if resolved_workspace != str(current.get("workspace_dir") or "").strip():
                # A CLI session is bound to a cwd; moving the workspace starts fresh.
                current["cli_sessions"] = []
                if previous_contract:
                    current["contract_version"] = previous_contract + 1
            current["workspace_dir"] = resolved_workspace
        elif require_name and not str(current.get("workspace_dir") or "").strip():
            # No explicit folder: the role keeps the managed workspace under
            # data/chaco/agent/<id>. The UI only offers a picker for overrides.
            current["workspace_dir"] = ""
        if "core_goal" in payload or "task_template" in payload:
            value = payload.get("core_goal") if "core_goal" in payload else payload.get("task_template")
            core_goal = str(value or "").strip()
            current["core_goal"] = core_goal
            current["task_template"] = core_goal
        if require_name and not str(current.get("name") or "").strip():
            raise ValueError("智能体名称不能为空")
        current.setdefault("id", f"agent-{int(time.time() * 1000)}")
        current.setdefault("role", "role_agent")
        current.setdefault("is_fixed_agent", True)
        if self._payload_has_avatar(payload):
            avatar_type = payload.get("avatar_type", payload.get("avatar_kind"))
            avatar_value = payload.get("avatar_value", payload.get("avatar_id", payload.get("avatar_path")))
            avatar_type, avatar_value = self._normalize_avatar_selection(
                avatar_type,
                avatar_value,
                agent_id=str(current.get("id") or ""),
            )
            current["avatar_type"] = avatar_type
            current["avatar_value"] = avatar_value
        elif not str(current.get("avatar_type") or "").strip() and not str(current.get("avatar_value") or "").strip():
            current["avatar_type"] = "builtin"
            current["avatar_value"] = self._default_builtin_avatar_id(str(current.get("id") or current.get("name") or ""))
        if "allowed_tool_keys" in payload:
            current["allowed_tool_keys"] = normalize_text_list(payload.get("allowed_tool_keys"))
        if "function_package_id" in payload:
            current["function_package_id"] = str(payload.get("function_package_id") or "").strip()
        if "workspace_skills" in payload:
            current["workspace_skills"] = normalize_text_list(payload.get("workspace_skills"))
        if "role_spec" in payload and isinstance(payload.get("role_spec"), dict):
            # Keep the structured design source produced by role_builder. The
            # runtime still consumes persona/duties/rules, so manual edits in
            # the config page remain authoritative without a migration step.
            current["role_spec"] = dict(payload.get("role_spec") or {})
        if "role_design_version" in payload:
            try:
                current["role_design_version"] = max(1, int(payload.get("role_design_version") or 1))
            except (TypeError, ValueError):
                current["role_design_version"] = 1
        if require_name and payload.get("role_design_package_id"):
            current["role_design_package_id"] = str(payload["role_design_package_id"])
        if "tool_bindings" in payload:
            current["tool_bindings"] = payload.get("tool_bindings") if isinstance(payload.get("tool_bindings"), list) else []
        if "task_goals" in payload:
            current["task_goals"] = self._normalize_task_goals(payload.get("task_goals"))
        if "schedule" in payload:
            current["schedule"] = self._normalize_role_schedule(payload.get("schedule"), current.get("task_goals"))
        if "result_archive_root" in payload:
            current["result_archive_root"] = self._normalize_result_archive_root(payload.get("result_archive_root"))
        current.setdefault("contract_version", 1)
        current.setdefault("function_package_id", "")
        current.setdefault("workspace_skills", [])
        from server.app.core_tool.agent_workbench._cli import (
            normalize_allowed_cli_providers,
            normalize_cli_provider,
            normalize_cli_sessions,
        )

        previous_cli_provider = normalize_cli_provider(current.get("cli_provider"))
        requested_cli_provider = None
        if "cli_provider" in payload:
            raw_cli_provider = str(payload.get("cli_provider") or "").strip()
            requested_cli_provider = normalize_cli_provider(raw_cli_provider)
            if raw_cli_provider and not requested_cli_provider:
                raise ValueError(f"不支持的 CLI：{raw_cli_provider}")
            current["cli_provider"] = requested_cli_provider
        else:
            current["cli_provider"] = normalize_cli_provider(current.get("cli_provider"))
        # A role binds exactly one CLI.  A legacy list is accepted only as a
        # way to pick the first entry.
        if "allowed_cli_providers" in payload:
            legacy_providers = normalize_allowed_cli_providers(payload.get("allowed_cli_providers"))
            if not requested_cli_provider and legacy_providers:
                current["cli_provider"] = legacy_providers[0]
                requested_cli_provider = legacy_providers[0]
        if require_name and not current.get("cli_provider"):
            raise ValueError("请选择角色使用的 CLI")
        if previous_cli_provider and current["cli_provider"] and previous_cli_provider != current["cli_provider"]:
            # Native sessions belong to a provider; switching starts fresh.
            current["cli_sessions"] = []
            current["contract_version"] = max(previous_contract, 1) + 1
        current["allowed_cli_providers"] = (
            [current["cli_provider"]] if str(current.get("cli_provider") or "").strip() else []
        )
        if "cli_sessions" in payload:
            current["cli_sessions"] = normalize_cli_sessions(payload.get("cli_sessions"), default_provider=previous_cli_provider)
        else:
            current.setdefault("cli_sessions", [])
            current["cli_sessions"] = normalize_cli_sessions(current.get("cli_sessions"), default_provider=previous_cli_provider)
        if "default_task_package" in payload and isinstance(payload.get("default_task_package"), dict):
            current["default_task_package"] = dict(payload.get("default_task_package") or {})
        else:
            current.setdefault("default_task_package", {})
        if "is_fixed_agent" in payload:
            current["is_fixed_agent"] = bool(payload.get("is_fixed_agent"))
        if "personality_trait" in payload:
            trait = str(payload.get("personality_trait", "moderate")).strip()
            if trait not in ("silent", "moderate", "active"):
                trait = "moderate"
            current["personality_trait"] = trait
        current.setdefault("personality_trait", "moderate")
        current["task_goals"] = self._normalize_task_goals(current.get("task_goals"))
        current["schedule"] = self._normalize_role_schedule(current.get("schedule"), current["task_goals"])
        current["task_goals"] = self._strip_schedule_trigger_bindings(current["task_goals"])
        current["result_archive_root"] = self._normalize_result_archive_root(current.get("result_archive_root"))
        for retired_key in _RETIRED_PROFILE_KEYS:
            current.pop(retired_key, None)
        dirs = self._ensure_profile_workspace(current)
        current["workspace_root"] = str(dirs["workspace_root"])
        current["materials_dir"] = str(dirs["materials_dir"])
        current["process_dir"] = str(dirs["work_dir"])
        current["results_dir"] = str(dirs["results_dir"])
        current["work_dir"] = str(dirs["workspace_root"])
        return current

    def _normalize_task_goals(self, value: Any) -> List[Dict[str, Any]]:
        if not isinstance(value, list):
            return []
        out: List[Dict[str, Any]] = []
        seen: set[str] = set()
        for index, raw in enumerate(value):
            if not isinstance(raw, dict):
                continue
            title = str(raw.get("title") or raw.get("name") or "").strip()
            goal = str(raw.get("goal") or raw.get("core_goal") or "").strip()
            guidance = str(raw.get("guidance") or raw.get("prompt") or "").strip()
            if not title and not goal and not guidance:
                continue
            task_id = self._safe_task_goal_id(raw.get("id") or title or f"task-{index + 1}")
            if not task_id:
                task_id = f"task-{index + 1}"
            base_id = task_id
            suffix = 2
            while task_id in seen:
                task_id = f"{base_id}-{suffix}"
                suffix += 1
            seen.add(task_id)
            file_policy = self._normalize_task_file_policy(raw.get("file_policy"))
            trigger_bindings = self._normalize_task_trigger_bindings(raw.get("trigger_bindings") or raw.get("external_triggers"))
            out.append(
                {
                    "id": task_id,
                    "title": title or task_id,
                    "description": str(raw.get("description") or "").strip(),
                    "goal": goal,
                    "guidance": guidance,
                    "trigger_examples": normalize_text_list(raw.get("trigger_examples") or raw.get("triggers")),
                    "allowed_tool_keys": normalize_text_list(raw.get("allowed_tool_keys")),
                    "tags": normalize_text_list(raw.get("tags")),
                    "file_policy": file_policy,
                    "output_policy": str(raw.get("output_policy") or "").strip(),
                    "trigger_bindings": trigger_bindings,
                }
            )
        return out

    @staticmethod
    def _normalize_result_archive_root(value: Any) -> str:
        root = str(value or "").strip().strip("/\\")
        return root if root in {"weekly_reports"} else ""

    @staticmethod
    def _strip_schedule_trigger_bindings(goals: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        cleaned: List[Dict[str, Any]] = []
        for raw in goals or []:
            if not isinstance(raw, dict):
                continue
            goal = dict(raw)
            bindings = goal.get("trigger_bindings") if isinstance(goal.get("trigger_bindings"), list) else []
            goal["trigger_bindings"] = [
                dict(item)
                for item in bindings
                if isinstance(item, dict) and str(item.get("source_type") or item.get("type") or "").strip() != "schedule"
            ]
            cleaned.append(goal)
        return cleaned

    def _normalize_role_schedule(self, value: Any, goals: Any = None) -> Dict[str, Any]:
        """One scheduled message per role; migrate the first legacy task binding."""
        raw = value if isinstance(value, dict) else {}
        if not raw:
            for goal in goals if isinstance(goals, list) else []:
                if not isinstance(goal, dict):
                    continue
                bindings = goal.get("trigger_bindings") if isinstance(goal.get("trigger_bindings"), list) else []
                legacy = next(
                    (
                        item for item in bindings
                        if isinstance(item, dict)
                        and str(item.get("source_type") or item.get("type") or "").strip() == "schedule"
                    ),
                    None,
                )
                if legacy:
                    raw = dict(legacy)
                    break
        rules = raw.get("match_rules") if isinstance(raw.get("match_rules"), dict) else raw
        schedule_type = str(rules.get("schedule_type") or rules.get("type") or "weekly").strip().lower()
        if schedule_type not in {"once", "interval", "daily", "weekly"}:
            schedule_type = "weekly"
        normalized: Dict[str, Any] = {
            "enabled": _normalize_bool(raw.get("enabled"), False),
            "schedule_type": schedule_type,
            "message": str(rules.get("message") or rules.get("text") or "").strip(),
            "warehouse_scope": str(rules.get("warehouse_scope") or "").strip().strip("/\\"),
        }
        if schedule_type == "once":
            normalized["run_at"] = str(rules.get("run_at") or rules.get("at") or "").strip()
        elif schedule_type == "interval":
            normalized["interval_minutes"] = self._safe_positive_int(rules.get("interval_minutes"), 60)
            normalized["start_at"] = str(rules.get("start_at") or "").strip()
        else:
            normalized["time"] = str(rules.get("time") or rules.get("at_time") or "09:00").strip()
            if schedule_type == "weekly":
                try:
                    normalized["weekday"] = max(0, min(int(rules.get("weekday") or 0), 6))
                except (TypeError, ValueError):
                    normalized["weekday"] = 0
        return normalized

    def _normalize_task_trigger_bindings(self, value: Any) -> List[Dict[str, Any]]:
        if not isinstance(value, list):
            return []
        out: List[Dict[str, Any]] = []
        for raw in value:
            if not isinstance(raw, dict):
                continue
            source_type = str(raw.get("source_type") or raw.get("type") or "manual").strip() or "manual"
            match_rules = raw.get("match_rules") if isinstance(raw.get("match_rules"), dict) else raw
            run_policy = raw.get("run_policy") if isinstance(raw.get("run_policy"), dict) else {}
            output_policy = raw.get("output_policy") if isinstance(raw.get("output_policy"), dict) else {}
            binding = {
                "enabled": _normalize_bool(raw.get("enabled"), True),
                "source_type": source_type,
                "platform": str(raw.get("platform") or "").strip().lower(),
                "match_rules": {
                    "bot_ids": normalize_text_list(match_rules.get("bot_ids") or match_rules.get("bot_id")),
                    "conversation_ids": normalize_text_list(
                        match_rules.get("conversation_ids")
                        or match_rules.get("conversation_id")
                        or match_rules.get("chat_ids")
                        or match_rules.get("chat_id")
                    ),
                    "sender_ids": normalize_text_list(match_rules.get("sender_ids") or match_rules.get("sender_id")),
                    "command_prefixes": normalize_text_list(match_rules.get("command_prefixes") or match_rules.get("command_prefix")),
                    "keywords": normalize_text_list(match_rules.get("keywords") or match_rules.get("keyword")),
                    "ignore_sender_ids": normalize_text_list(match_rules.get("ignore_sender_ids") or match_rules.get("ignore_sender_id")),
                    "mention_required": _normalize_bool(match_rules.get("mention_required"), False),
                },
                "run_policy": {
                    "auto_run": _normalize_bool(run_policy.get("auto_run"), True),
                    "manual_confirm": _normalize_bool(run_policy.get("manual_confirm"), False),
                    "dedupe_window_seconds": self._safe_positive_int(run_policy.get("dedupe_window_seconds"), 300),
                    "max_concurrent": self._safe_positive_int(run_policy.get("max_concurrent"), 1),
                },
                "output_policy": {
                    "reply_source": _normalize_bool(output_policy.get("reply_source"), True),
                    "save_results": _normalize_bool(output_policy.get("save_results"), True),
                    "submit_knowledge": _normalize_bool(output_policy.get("submit_knowledge"), False),
                    "require_review": _normalize_bool(output_policy.get("require_review"), True),
                },
            }
            if source_type == "schedule":
                schedule_type = str(match_rules.get("schedule_type") or match_rules.get("type") or "weekly").strip().lower()
                if schedule_type not in {"once", "interval", "daily", "weekly"}:
                    schedule_type = "weekly"
                schedule_rules = {
                    "schedule_type": schedule_type,
                    "message": str(match_rules.get("message") or match_rules.get("text") or "").strip(),
                    "warehouse_scope": str(match_rules.get("warehouse_scope") or "").strip(),
                }
                if schedule_type == "once":
                    schedule_rules["run_at"] = str(match_rules.get("run_at") or match_rules.get("at") or "").strip()
                elif schedule_type == "interval":
                    schedule_rules["interval_minutes"] = self._safe_positive_int(
                        match_rules.get("interval_minutes"), 60
                    )
                    schedule_rules["start_at"] = str(match_rules.get("start_at") or "").strip()
                else:
                    schedule_rules["time"] = str(match_rules.get("time") or match_rules.get("at_time") or "09:00").strip()
                    if schedule_type == "weekly":
                        try:
                            schedule_rules["weekday"] = max(0, min(int(match_rules.get("weekday") or 0), 6))
                        except (TypeError, ValueError):
                            schedule_rules["weekday"] = 0
                binding["match_rules"] = schedule_rules
            # Disabled bindings are configuration, not trash. Keep them so the
            # UI can show and re-enable a schedule later; loaders already skip
            # disabled bindings when deciding what may run.
            if binding["source_type"]:
                out.append(binding)
        return out

    @staticmethod
    def _safe_task_goal_id(value: Any) -> str:
        text = str(value or "").strip().lower()
        if not text:
            return ""
        text = re.sub(r"[^a-z0-9\u4e00-\u9fff_-]+", "-", text)
        text = re.sub(r"-+", "-", text).strip("-_")
        return text[:64]

    def _normalize_task_file_policy(self, value: Any) -> Dict[str, List[str]]:
        if not isinstance(value, dict):
            return {"read": list(self.DEFAULT_FILE_READ_PATHS), "write": list(self.DEFAULT_FILE_WRITE_PATHS)}
        read_raw = value.get("read") or value.get("read_paths")
        write_raw = value.get("write") or value.get("write_paths")
        read = self._normalize_read_policy_paths(read_raw)
        write = self._filter_allowed_policy_paths(write_raw, self.DEFAULT_FILE_WRITE_PATHS)
        return {
            "read": read or list(self.DEFAULT_FILE_READ_PATHS),
            "write": write or list(self.DEFAULT_FILE_WRITE_PATHS),
        }

    def _normalize_read_policy_paths(self, value: Any) -> List[str]:
        items = normalize_text_list(value)
        if not items:
            return list(self.DEFAULT_FILE_READ_PATHS)
        if any(str(item).strip() in {"*", "<host>", "host"} for item in items):
            return ["*"]
        # Explicit relative folders are kept as optional narrowing; otherwise fall back to host-wide.
        out: List[str] = []
        for raw in items:
            path = str(raw or "").strip().replace("\\", "/").strip("/")
            if path and path not in out:
                out.append(path)
        return out or list(self.DEFAULT_FILE_READ_PATHS)

    @staticmethod
    def _filter_allowed_policy_paths(value: Any, allowed: List[str]) -> List[str]:
        allowed_set = {str(item).strip().replace("\\", "/").strip("/") for item in allowed}
        allowed_set |= {"*", "<host>", "host"}
        out: List[str] = []
        for raw in normalize_text_list(value):
            path = str(raw or "").strip().replace("\\", "/").strip("/")
            if path in allowed_set and path not in out:
                out.append(path)
        return out

    @staticmethod
    def _merge_text_lists(*values: Any) -> List[str]:
        out: List[str] = []
        seen: set[str] = set()
        for value in values:
            for item in normalize_text_list(value):
                if item in seen:
                    continue
                seen.add(item)
                out.append(item)
        return out

    @staticmethod
    def _dedupe_text_list(values: Any) -> List[str]:
        out: List[str] = []
        seen: set[str] = set()
        for item in normalize_text_list(values):
            if item in seen:
                continue
            seen.add(item)
            out.append(item)
        return out

    def _read_agents(self) -> List[Dict[str, Any]]:
        data = self._read_json(self.agents_file, default=[])
        return data if isinstance(data, list) else []

    def _sanitize_profile_for_storage(self, raw: Dict[str, Any]) -> Dict[str, Any]:
        """Persist only the current Workbench schema.

        Older builds wrote model, knowledge-base and delegation settings into
        the same role record.  Those settings no longer participate in a role
        run and must not reappear when another code path rewrites agents.json.
        """
        item = dict(raw or {})
        for retired_key in _RETIRED_PROFILE_KEYS:
            item.pop(retired_key, None)

        from server.app.core_tool.agent_workbench._cli import (
            normalize_allowed_cli_providers,
            normalize_cli_provider,
            normalize_cli_sessions,
        )

        default_provider = normalize_cli_provider(item.get("cli_provider"))
        allowed = normalize_allowed_cli_providers(
            item.get("allowed_cli_providers"),
            default_provider=default_provider,
        )
        if not default_provider and allowed:
            default_provider = allowed[0]
        item["cli_provider"] = default_provider
        item["allowed_cli_providers"] = [default_provider] if default_provider else []
        item["cli_sessions"] = normalize_cli_sessions(
            item.get("cli_sessions"),
            default_provider=default_provider,
        )
        task_goals = self._normalize_task_goals(item.get("task_goals"))
        item["schedule"] = self._normalize_role_schedule(item.get("schedule"), task_goals)
        item["task_goals"] = self._strip_schedule_trigger_bindings(task_goals)
        return item

    def _write_agents(self, items: List[Dict[str, Any]]) -> None:
        self.agents_file.parent.mkdir(parents=True, exist_ok=True)
        sanitized = [self._sanitize_profile_for_storage(item) for item in items if isinstance(item, dict)]
        self.agents_file.write_text(json.dumps(sanitized, ensure_ascii=False, indent=2), encoding="utf-8")

    PERSONALITY_RESPONSE_PROBABILITY = {
        "silent": 0.1,
        "moderate": 0.4,
        "active": 0.75,
    }

    # ── group chat ──────────────────────────────────────────────

    @staticmethod
    def _safe_positive_int(value: Any, default: int) -> int:
        try:
            parsed = int(value)
            return parsed if parsed >= 0 else default
        except (TypeError, ValueError):
            return default
