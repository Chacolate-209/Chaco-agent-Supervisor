"""Controlled CLI delegation tool for collaborative toolkit runs only."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List

from server.app.core_tool.agent_toolkit.common.types import Tool
from server.app.core_tool.agent_toolkit.tools.base import ToolBase


class CollaborationTool(ToolBase):
    """Let the local toolkit steward create bounded, non-recursive CLI work.

    This provider is injected only for ``execution_strategy=collaborative``.
    It calls the delegate service boundary rather than launching a provider
    process itself, preserving task packages, native sessions, and auditing.
    """

    SERVER_NAME = "collaboration"
    TOOL_KEY = "collaboration---delegate_cli"

    def __init__(self, config: Any, *, runtime_context: Dict[str, Any] | None = None) -> None:
        super().__init__(config)
        self.runtime_context = dict(runtime_context or {})
        self._runs: Dict[str, Dict[str, Any]] = {}
        self._capability_survey: Dict[str, Any] = {}
        self._experience_run_id = str(
            self.runtime_context.get("collaboration_run_id") or f"collab-{uuid.uuid4().hex[:12]}"
        ).strip()
        try:
            requested_timeout = int(
                self.runtime_context.get("collaboration_tool_timeout_sec") or 420
            )
        except (TypeError, ValueError):
            requested_timeout = 420
        # This must exceed the delegated provider timeout.  Cap it so a bad
        # runtime value cannot leave one toolkit tool call waiting forever.
        self.tool_call_timeout_seconds = max(180, min(requested_timeout, 1800))
        try:
            self.max_subtasks = max(1, min(int(self.runtime_context.get("collaboration_max_subtasks") or 3), 8))
        except Exception:
            self.max_subtasks = 3

    @classmethod
    def tool_key(cls) -> str:
        return cls.TOOL_KEY

    async def connect(self) -> None:
        return None

    async def _get_tools_inner(self) -> Dict[str, Any]:
        return {
            self.SERVER_NAME: [
                Tool(
                    tool_name="survey_capabilities",
                    server_name=self.SERVER_NAME,
                    description=(
                        "Ask Chaco's shared read-only capability consultant which allowed local CLI and Skills "
                        "fit this specific task. Optional: use it when the task is complex, cross-domain, or "
                        "you are genuinely unsure which provider fits."
                    ),
                    parameters={
                        "type": "object",
                        "properties": {
                            "task": {"type": "string", "description": "The complete task or planning question."},
                            "participants": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "Optional candidate providers, already limited by the caller's allow-list.",
                            },
                        },
                        "required": ["task"],
                        "additionalProperties": False,
                    },
                ),
                Tool(
                    tool_name="delegate_cli",
                    server_name=self.SERVER_NAME,
                    description=(
                        "Delegate one bounded stage to an enabled local CLI after comparing task-specific fit. "
                        "Use this for a verified advantage in quality, cost, assigned Skill, or tooling. "
                        "The tool itself launches the selected CLI, so describe the work/result "
                        "directly and never ask the sub-agent to run codex, claude, opencode, agy, or dsh. "
                        "The local toolkit remains responsible for reading the result, "
                        "validating its evidence, and producing the final answer."
                    ),
                    parameters={
                        "type": "object",
                        "properties": {
                            "objective": {"type": "string", "description": "One self-contained CLI sub-task."},
                            "acceptance": {"type": "string", "description": "Concrete evidence required before accepting it."},
                            "delegation_reason": {"type": "string", "description": "Why this provider is the best fit for this bounded stage."},
                            "provider": {
                                "type": "string",
                                "description": "Optional enabled local CLI name. Omit to use the configured local CLI order.",
                            },
                            "package_id": {
                                "type": "string",
                                "description": "Optional prior CLI task package to continue on its already-bound agent instance.",
                            },
                            "expected_read_paths": {"type": "array", "items": {"type": "string"}},
                            "expected_write_paths": {"type": "array", "items": {"type": "string"}},
                        },
                        "required": ["objective", "acceptance", "delegation_reason"],
                        "additionalProperties": False,
                    },
                ),
                Tool(
                    tool_name="get_result",
                    server_name=self.SERVER_NAME,
                    description="Read the stored result and artifact summary of a CLI sub-task created in this run.",
                    parameters={
                        "type": "object",
                        "properties": {"delegation_id": {"type": "string"}},
                        "required": ["delegation_id"],
                        "additionalProperties": False,
                    },
                ),
            ]
        }

    def get_prompt_section(self) -> str:
        preferred_cli = str(self.runtime_context.get("preferred_cli") or "").strip()
        allowed = _text_list(self.runtime_context.get("collaboration_allowed_providers"))
        allowed_clause = f"- Allowed worker providers: {', '.join(allowed)}. Never use a provider outside this list.\n" if allowed else ""
        raw_roles = self.runtime_context.get("collaboration_provider_roles")
        provider_roles = raw_roles if isinstance(raw_roles, dict) else {}
        role_rows = []
        for provider in allowed or list(provider_roles):
            tags = _text_list(provider_roles.get(provider))[:6]
            role_rows.append(f"{provider}=[{', '.join(tags) if tags else 'unlabeled'}]")
        roles_clause = (
            "- User-defined provider positioning (describes the actual configured model, not the CLI brand): "
            + "; ".join(role_rows)
            + ".\n"
            if role_rows
            else ""
        )
        try:
            concurrency_limit = max(
                1,
                int(self.runtime_context.get("collaboration_max_concurrent_per_provider") or 3),
            )
        except (TypeError, ValueError):
            concurrency_limit = 3
        experience = str(self.runtime_context.get("collaboration_experience") or "").strip()
        experience_clause = f"\n{experience}\n" if experience else ""
        preferred_clause = (
            f"- The user explicitly requested `{preferred_cli}`. Delegate the distinct "
            "CLI capability they requested when it is needed, then validate and integrate it yourself.\n"
            if preferred_cli
            else ""
        )
        return (
            "Collaboration policy:\n"
            "- You are Chaco's local file/material operator inside the scheduler. The supervisor has already clarified the task; do not reopen user discussion.\n"
            "- Consultation is optional, not a gate: when the task is complex, cross-domain, or you are genuinely unsure which provider fits, you may call collaboration---survey_capabilities once and reuse its recommendation. Simple or obvious tasks can delegate directly.\n"
            "- Delegate every substantive creation, coding, analysis, presentation, document, spreadsheet, chart, or design stage. A provider may own the complete professional production stage; keep only material preparation and acceptance locally.\n"
            f"- In one supervisor conversation, at most {concurrency_limit} tasks from the same CLI provider may run concurrently. This is a hard limit; use another suitable provider or wait.\n"
            "- For simple, low-risk work, prefer a provider the user tagged for lightweight, fast, or low-cost work. Reserve deep-reasoning/main-force providers for difficult stages. Never infer strength from the CLI brand because it may route to a third-party model.\n"
            "- Any Codex, Claude, OpenCode, Antigravity/agy, or DSH run must go through collaboration---delegate_cli; never launch an agent CLI through shell---execute_single or coding_cli.\n"
            "- The delegation tool launches the chosen CLI. In objective, describe the actual work; never tell that CLI to launch itself or another CLI.\n"
            "- Each delegation must have a verifiable acceptance criterion and minimal file scope.\n"
            "- CLI results are evidence, not the final answer. Read/validate them before reporting completion.\n"
            "- Do not ask a delegated CLI to create further delegations.\n"
            + allowed_clause
            + roles_clause
            + preferred_clause
            + experience_clause
        )

    async def call_tool(self, server_name: str, *, tool_name: str, tool_args: dict) -> str:
        if tool_name == "survey_capabilities":
            return await self._survey_capabilities(tool_args)

        if tool_name == "get_result":
            delegation_id = str(tool_args.get("delegation_id") or "").strip()
            record = self._runs.get(delegation_id)
            if not record:
                return json.dumps({"success": False, "error": "delegation_not_found"}, ensure_ascii=False)
            return json.dumps(record, ensure_ascii=False, indent=2, default=str)

        if tool_name != "delegate_cli":
            return json.dumps({"success": False, "error": f"unknown collaboration tool: {tool_name}"}, ensure_ascii=False)
        if str(self.runtime_context.get("execution_strategy") or "") != "collaborative":
            return json.dumps({"success": False, "error": "collaboration_not_enabled"}, ensure_ascii=False)
        if len(self._runs) >= self.max_subtasks:
            return json.dumps(
                {"success": False, "error": "subtask_limit_reached", "max_subtasks": self.max_subtasks},
                ensure_ascii=False,
            )

        objective = str(tool_args.get("objective") or "").strip()
        acceptance = str(tool_args.get("acceptance") or "").strip()
        delegation_reason = str(tool_args.get("delegation_reason") or "").strip()
        if not objective or not acceptance or not delegation_reason:
            return json.dumps({"success": False, "error": "objective, acceptance and delegation_reason are required"}, ensure_ascii=False)

        # A provider explicitly selected by the user at the supervisor layer is
        # a routing constraint, not a suggestion.  Do not let a later model
        # tool call replace it (or ask one CLI to launch another CLI), because
        # that makes the IntactView thread/terminal ownership incorrect.
        allowed = _text_list(self.runtime_context.get("collaboration_allowed_providers"))
        preferred_cli = str(self.runtime_context.get("preferred_cli") or "").strip().lower()
        provider = preferred_cli or str(tool_args.get("provider") or "auto").strip().lower() or "auto"
        if allowed:
            if provider == "auto" and len(allowed) == 1:
                provider = allowed[0]
            elif provider != "auto" and provider not in allowed:
                return json.dumps(
                    {"success": False, "error": "provider_not_allowed", "provider": provider, "allowed_providers": allowed},
                    ensure_ascii=False,
                )
        read_paths = _text_list(tool_args.get("expected_read_paths"))
        write_paths = _text_list(tool_args.get("expected_write_paths"))
        package_id = str(tool_args.get("package_id") or "").strip()
        delegation_id = f"collab-{len(self._runs) + 1}"
        from server.app.core_tool.delegate_agent.service import delegate_agent_service

        result = await asyncio.to_thread(
            delegate_agent_service.run_cli_subtask_sync,
            objective=objective,
            acceptance=acceptance,
            delegation_reason=delegation_reason,
            provider=provider,
            expected_read_paths=read_paths,
            expected_write_paths=write_paths,
            package_id=package_id,
            parent_context=self.runtime_context,
        )
        record = {
            "delegation_id": delegation_id,
            "objective": objective,
            "acceptance": acceptance,
            "delegation_reason": delegation_reason,
            "provider": provider,
            "expected_read_paths": read_paths,
            "expected_write_paths": write_paths,
            "package_id": package_id,
            "success": bool(result.get("success")),
            "summary": str(result.get("message") or ""),
            "selection_meta": dict(result.get("selection_meta") or {}),
            "result": result,
        }
        self._runs[delegation_id] = record
        self._record_experience(
            {
                "record_id": f"{self._experience_prefix()}-{delegation_id}",
                "record_type": "collaboration_subtask",
                "task": str(self.runtime_context.get("collaboration_task") or objective),
                "objective": objective,
                "provider": str((record.get("selection_meta") or {}).get("selected_target") or provider),
                "status": "completed" if record["success"] else "failed",
                "success": record["success"],
                "validated": False,
                "summary": record["summary"][:500],
                "acceptance": acceptance,
                "delegation_reason": delegation_reason,
                "created_at": _utc_now(),
            }
        )
        return json.dumps(record, ensure_ascii=False, indent=2, default=str)

    def is_read_only(self, tool_name: str) -> bool:
        return tool_name in {"get_result", "survey_capabilities"}

    async def _survey_capabilities(self, tool_args: Dict[str, Any]) -> str:
        if self._capability_survey:
            return json.dumps(self._capability_survey, ensure_ascii=False, indent=2, default=str)
        task = str(tool_args.get("task") or self.runtime_context.get("collaboration_task") or "").strip()
        if not task:
            return json.dumps({"success": False, "error": "task is required"}, ensure_ascii=False)
        allowed = _text_list(self.runtime_context.get("collaboration_allowed_providers"))
        requested = _text_list(tool_args.get("participants"))
        if allowed:
            requested = [item for item in requested if item in allowed] or list(allowed)
        from server.app.core_tool.delegate_agent.config import (
            DelegateAgentConfigStore,
            schedulable_provider_configs,
            schedulable_provider_names,
        )
        from server.app.core_tool.delegate_agent.consultation import run_bidding, run_consultation

        cfg = DelegateAgentConfigStore().load()
        providers = schedulable_provider_configs(cfg)
        scheduler_scope = schedulable_provider_names(cfg)
        if allowed:
            providers = {name: value for name, value in providers.items() if name in allowed}
            scheduler_scope = [name for name in scheduler_scope if name in allowed]
        runner = run_bidding if len(providers) > 1 else run_consultation
        result = await asyncio.to_thread(
            runner,
            task=task,
            request={
                "consult_kind": "capability",
                "after_consult": "prepare_execution",
                "consultation_reason": "orchestrator_preflight",
                "consultant_provider": requested[0] if len(requested) == 1 else "",
            },
            context={
                "conversation_id": str(self.runtime_context.get("conversation_id") or "collaboration"),
                "system_conversation_id": str(self.runtime_context.get("system_conversation_id") or ""),
                "collaboration_workspace": str(
                    self.runtime_context.get("collaboration_workspace")
                    or self.runtime_context.get("work_dir")
                    or ""
                ),
            },
            providers=providers,
            confirmed_task_package=(
                self.runtime_context.get("confirmed_task_package")
                if isinstance(self.runtime_context.get("confirmed_task_package"), dict)
                else {}
            ),
        )
        self._capability_survey = dict(result or {})
        payload = result.get("result") if isinstance(result.get("result"), dict) else {}
        self._record_experience(
            {
                "record_id": f"{self._experience_prefix()}-survey",
                "record_type": "capability_survey",
                "task": task,
                "provider": "global_consultant",
                "status": "completed" if result.get("success") else "failed",
                "success": bool(result.get("success")),
                "capability_summary": str(payload.get("synthesis") or result.get("message") or "")[:1200],
                "participants": list(payload.get("participants") or payload.get("candidates") or scheduler_scope),
                "created_at": _utc_now(),
            }
        )
        return json.dumps(self._capability_survey, ensure_ascii=False, indent=2, default=str)

    def _experience_prefix(self) -> str:
        return self._experience_run_id

    def _record_experience(self, record: Dict[str, Any]) -> None:
        path = str(self.runtime_context.get("collaboration_experience_path") or "").strip()
        if not path:
            return
        try:
            from server.app.core_tool.delegate_agent.collaboration_experience import append_record

            append_record(path, record)
        except Exception:
            return


def _text_list(value: Any) -> List[str]:
    if not isinstance(value, (list, tuple, set)):
        return []
    seen: set[str] = set()
    result: List[str] = []
    for item in value:
        text = str(item or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        result.append(text)
    return result[:50]


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
