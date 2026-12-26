"""执行闸门：只拦不可逆或高代价的动作，不做语义重路由。

这里只保留三条确定性不变量：

1. 日程写入必须有具体时刻，否则改成追问；
2. 在电脑上找文件必须有明确的目录范围，否则改成追问；
3. 同一轮里已经成功执行过的动作不得原地重来（重复执行 = 两路同时改同一份东西）。

每条规则的判据：违规后果不可逆，或用户要等 / 要返工。判断"模型该选哪个工具"
不在此列——那是提示词的职责，代码只做否决与改写。

宿主类必须提供：``think_pool``、``current_user_input``、``_resolve_task_query``，
以及来自 ``route_guardrails`` 的检测器方法（``_looks_like_*`` / ``_external_file_find_*``）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional

_SCHEDULE_TOOLS = {"schedule"}


@dataclass
class RouteGuardrailSignals:
    tool_name: str
    query: str
    operation: str
    recent_tool_name: str
    recent_tool_success: Optional[bool]


class ActionInvariantMixin:
    """The only code allowed to override a supervisor envelope."""

    @staticmethod
    def _build_guardrail_decision(tool: str, note: str) -> Dict[str, str]:
        return {"tool": str(tool or "").strip(), "note": str(note or "").strip()}

    def _get_recent_route_execution_state(self) -> Dict[str, Any]:
        recent_tool_name = ""
        recent_tool_operation = ""
        recent_tool_success = None
        for item in reversed(self.think_pool):
            candidate_tool = str(item.get("tool") or "").strip()
            if not candidate_tool:
                continue
            recent_tool_name = candidate_tool
            recent_tool_operation = str(item.get("operation") or "")
            if "success" in item:
                recent_tool_success = bool(item.get("success"))
            break
        return {
            "recent_tool_name": recent_tool_name,
            "recent_tool_operation": recent_tool_operation,
            "recent_tool_success": recent_tool_success,
        }

    def _has_successful_tool_operation_in_pool(self, tool_name: str, operation: str) -> bool:
        want_tool = str(tool_name or "").strip()
        want_operation = str(operation or "").strip().lower()
        for item in self.think_pool or []:
            if str(item.get("tool") or "").strip() != want_tool:
                continue
            if str(item.get("operation") or "").strip().lower() != want_operation:
                continue
            if item.get("success") is True:
                return True
        return False

    def _collect_route_guardrail_signals(
        self,
        task_plan: Dict[str, Any],
        user_input: str,
    ) -> RouteGuardrailSignals:
        normalized = dict(task_plan or {})
        tool_name = str(normalized.get("tool") or "").strip()
        query = self._resolve_task_query(normalized, user_input)

        recent_state = self._get_recent_route_execution_state()
        return RouteGuardrailSignals(
            tool_name=tool_name,
            query=query,
            operation=str(
                normalized.get("operation")
                or normalized.get("kind")
                or (
                    normalized.get("params", {}).get("operation")
                    if isinstance(normalized.get("params"), dict)
                    else ""
                )
                or ""
            ).strip().lower(),
            recent_tool_name=str(recent_state.get("recent_tool_name") or "").strip(),
            recent_tool_success=recent_state.get("recent_tool_success"),
        )

    def _resolve_schedule_time_guardrail(
        self,
        signals: RouteGuardrailSignals,
        *,
        current_tool: str,
    ) -> Optional[Dict[str, str]]:
        """Do not invoke a calendar write until its trigger time is concrete."""
        if current_tool not in _SCHEDULE_TOOLS:
            return None
        if signals.operation == "read":
            return None
        query = "\n".join(
            part
            for part in (str(getattr(self, "current_user_input", "") or "").strip(), signals.query)
            if part
        )
        # Editing or cancelling an existing entry legitimately has no new
        # trigger time (the S-id is the target).  Only creations must be
        # concrete; the shared classifier keeps this in sync with the tool.
        try:
            from server.app.core_tool.core.schedule_intent import classify_schedule_request

            if classify_schedule_request(query, signals.operation).is_mutation:
                return None
        except Exception:
            pass
        if self._has_actionable_schedule_time(query):
            return None
        return self._build_guardrail_decision(
            "final_answer",
            "Route corrected: schedule write is missing a concrete trigger time; ask the user for the exact time before invoking schedule.",
        )

    def _resolve_completion_collapse_guardrail(
        self,
        signals: RouteGuardrailSignals,
        *,
        current_tool: str,
        task_plan: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, str]]:
        """Do not re-enter a tool that already succeeded this loop."""
        tool_name = signals.tool_name
        if current_tool != tool_name:
            return None

        if (
            tool_name in _SCHEDULE_TOOLS
            and signals.recent_tool_name in _SCHEDULE_TOOLS
            and signals.recent_tool_success is True
            and (signals.operation == "read") == (
                self._get_recent_route_execution_state()["recent_tool_operation"] == "read"
            )
        ):
            return self._build_guardrail_decision(
                "final_answer",
                "Route corrected: schedule action already completed successfully; "
                "confirm the result with final_answer instead of repeating the same reminder or timed task.",
            )

        if (
            tool_name == "delegate_agent"
            and signals.operation != "consult"
            and self._has_successful_tool_operation_in_pool("delegate_agent", "execute")
        ):
            # A new package is a different deliverable (PPT then speech), not a
            # repeated execution.  Only a continuation or a package-less repeat
            # collapses into final_answer.
            plan = task_plan if isinstance(task_plan, dict) else {}
            package = plan.get("package") if isinstance(plan.get("package"), dict) else {}
            distinct_deliverable = bool(
                str(package.get("title") or "").strip()
                or str(package.get("functional_scope") or "").strip()
            )
            if distinct_deliverable:
                return None
            # Continuing the same package with a *new* increment is progress,
            # not a repeat; only an identical continuation collapses.
            plan_query = str(plan.get("query") or "").strip()
            previous_query = ""
            for item in reversed(self.think_pool or []):
                if str(item.get("tool") or "").strip() != "delegate_agent":
                    continue
                if str(item.get("operation") or "").strip().lower() != "execute":
                    continue
                previous_query = str(item.get("query") or "").strip()
                break
            if plan.get("package_id") and plan_query and plan_query != previous_query:
                return None
            return self._build_guardrail_decision(
                "final_answer",
                "Route corrected: delegate_agent already completed successfully; "
                "summarize the external result with final_answer instead of re-delegating.",
            )

        return None

    def _resolve_external_search_root_guardrail(
        self,
        signals: RouteGuardrailSignals,
        *,
        current_tool: str,
        task_plan: Optional[Dict[str, Any]] = None,
        user_input: str = "",
    ) -> Optional[Dict[str, str]]:
        """Block execution/archive lookup when external find has no narrow search_root."""
        tool_name = str(current_tool or signals.tool_name or "").strip()
        if tool_name not in {"delegate_agent", "memory_search", "memory_timeline", "check"}:
            return None
        # Prefer the raw user utterance: model query may already be rewritten to
        # "need to ask for range" and lose host-path markers.
        evidence = "\n".join(
            part
            for part in (
                str(user_input or "").strip(),
                str(getattr(self, "current_user_input", "") or "").strip(),
                str(signals.query or "").strip(),
            )
            if part
        )
        if not self._external_file_find_needs_search_root_clarification(
            query=evidence,
            task_plan=task_plan,
        ):
            return None
        return self._build_guardrail_decision(
            "final_answer",
            "Route corrected: external file find needs a concrete search_root "
            "(not bare home/root); ask the user for a directory range before delegating.",
        )

    def _apply_route_guardrails_v2(self, task_plan: Dict[str, Any], user_input: str) -> Dict[str, Any]:
        """Apply the three invariants; never re-route task semantics."""
        normalized = dict(task_plan or {})
        signals = self._collect_route_guardrail_signals(normalized, user_input)
        original_tool = signals.tool_name
        current_tool = original_tool
        decision: Optional[Dict[str, str]] = None

        for candidate in (
            self._resolve_schedule_time_guardrail(signals, current_tool=current_tool),
            self._resolve_completion_collapse_guardrail(
                signals,
                current_tool=current_tool,
                task_plan=normalized,
            ),
        ):
            if not candidate:
                continue
            decision = candidate
            current_tool = str(candidate.get("tool") or current_tool).strip() or current_tool

        # Final seatbelt: never pack a whole-home / no-range external file hunt.
        search_root_decision = self._resolve_external_search_root_guardrail(
            signals,
            current_tool=current_tool,
            task_plan=normalized,
            user_input=user_input,
        )
        if search_root_decision:
            decision = search_root_decision
            current_tool = str(search_root_decision.get("tool") or current_tool).strip() or current_tool

        target_tool = str((decision or {}).get("tool") or original_tool).strip()
        note = str((decision or {}).get("note") or "").strip()
        if not note:
            return normalized

        normalized["guardrail_note"] = note
        if target_tool == original_tool:
            return normalized

        normalized["tool"] = target_tool
        if target_tool != "final_answer":
            # The supervisor's draft belongs to the tool it chose, not to a
            # different one it was redirected to.
            normalized.pop("content", None)
            return normalized

        if not str(normalized.get("content") or "").strip():
            if "search_root" in note or "directory range" in note:
                normalized["content"] = self._build_search_root_clarification_reply(
                    user_input or signals.query
                )
                normalized.pop("package", None)
                normalized.pop("confirmed_task_package", None)
            elif "concrete trigger time" in note:
                normalized["content"] = (
                    "这个日程还缺少具体时刻。请告诉我几点触发，例如“明天 14:30”"
                    "或“每天早上 9 点”。"
                )

        requested_state = str(normalized.get("response_state") or "").strip().lower()
        needs_user_input = (
            requested_state == "needs_user_input"
            or "search_root" in note
            or "directory range" in note
            or "concrete trigger time" in note
            or self._external_file_find_needs_search_root_clarification(
                query=f"{user_input}\n{signals.query}",
                task_plan=normalized,
            )
        )
        if needs_user_input:
            normalized["response_state"] = "needs_user_input"
        elif requested_state == "failed":
            normalized["response_state"] = "failed"
        else:
            normalized["response_state"] = "completed"
        return normalized
