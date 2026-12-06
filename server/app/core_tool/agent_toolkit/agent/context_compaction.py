from __future__ import annotations

import os
import uuid
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Sequence, Tuple

from server.app.core_tool.agent_toolkit.common.types import Message

if TYPE_CHECKING:
    from server.app.core_tool.agent_toolkit.agent.llm_agent import LLMAgent


RECENT_KEEP_MIN_TOKENS = int(
    os.getenv("AGENT_TOOLKIT_CONTEXT_RECENT_KEEP_MIN_TOKENS", "8000")
)
RECENT_KEEP_MIN_TEXT_MESSAGES = int(
    os.getenv("AGENT_TOOLKIT_CONTEXT_RECENT_KEEP_MIN_TEXT_MESSAGES", "4")
)
RECENT_KEEP_MAX_TOKENS = int(
    os.getenv("AGENT_TOOLKIT_CONTEXT_RECENT_KEEP_MAX_TOKENS", "32000")
)
RECENT_KEEP_MAX_MESSAGES = int(
    os.getenv("AGENT_TOOLKIT_CONTEXT_RECENT_KEEP_MAX_MESSAGES", "8")
)
REHYDRATE_MAX_RECENT_FILES = int(
    os.getenv("AGENT_TOOLKIT_CONTEXT_REHYDRATE_MAX_RECENT_FILES", "4")
)
REHYDRATE_MAX_EVIDENCE_ITEMS = int(
    os.getenv("AGENT_TOOLKIT_CONTEXT_REHYDRATE_MAX_EVIDENCE_ITEMS", "6")
)
REHYDRATE_ATTACHMENT_MAX_CHARS = int(
    os.getenv("AGENT_TOOLKIT_CONTEXT_REHYDRATE_ATTACHMENT_MAX_CHARS", "2600")
)


class TaskContextCompactionHelper:
    def __init__(self, agent: "LLMAgent") -> None:
        self.agent = agent

    def maybe_compact_messages(
        self,
        *,
        messages: List[Message],
        query: str,
        tools: Optional[List[Dict[str, Any]]] = None,
        force: bool = False,
    ) -> List[Message]:
        if not messages:
            return messages

        self.agent._context_state_helper.refresh_runtime_context(tools=tools)
        budget = self.agent._context_budget_helper.update_state(messages=messages, tools=tools)
        if not force and not (
            budget.get("is_above_auto_compact_threshold")
            or budget.get("is_at_blocking_limit")
        ):
            return messages

        compacted = self._compact_messages(messages=messages, query=query, budget=budget)
        self.agent._context_budget_helper.update_state(messages=compacted, tools=tools)
        return compacted

    def _compact_messages(
        self,
        *,
        messages: List[Message],
        query: str,
        budget: Dict[str, Any],
    ) -> List[Message]:
        raw_messages = [item for item in messages if not self.agent._is_context_synthetic_message(item)]
        if len(raw_messages) < 4:
            return raw_messages

        base_messages, candidate_messages = self._split_transcript(raw_messages)
        if len(candidate_messages) < 2:
            return raw_messages

        keep_start = self._calculate_recent_keep_start(candidate_messages)
        messages_to_keep = list(candidate_messages[keep_start:])
        boundary_id = str(uuid.uuid4())[:12]
        boundary_message = self._build_boundary_message(
            boundary_id=boundary_id,
            budget=budget,
            dropped_count=max(0, len(candidate_messages) - len(messages_to_keep)),
            kept_count=len(messages_to_keep),
        )
        summary_message = self.agent._build_context_summary_message(query=query)
        attachment_messages = self._build_attachment_messages(query=query)

        compacted = [*base_messages, boundary_message, summary_message, *attachment_messages, *messages_to_keep]
        self.agent._compaction_state["last_compacted_round"] = int(self.agent.runtime.round or 0)
        self.agent._compaction_state["compaction_count"] = int(
            self.agent._compaction_state.get("compaction_count", 0) or 0
        ) + 1
        self.agent._compaction_state["boundary_count"] = int(
            self.agent._compaction_state.get("boundary_count", 0) or 0
        ) + 1
        self.agent._compaction_state["last_boundary_id"] = boundary_id
        self.agent._compaction_state["last_compaction_reason"] = "token_budget"
        self.agent._compaction_state["last_compacted_message_count"] = len(compacted)
        self.agent._compaction_state["last_compacted_token_estimate"] = int(
            budget.get("estimated_prompt_tokens", 0) or 0
        )
        self.agent._compaction_state["preserved_recent_message_count"] = len(messages_to_keep)
        return compacted

    def _split_transcript(self, messages: Sequence[Message]) -> Tuple[List[Message], List[Message]]:
        if not messages:
            return [], []

        first_user_index = -1
        for index, item in enumerate(messages):
            if item.role == "user":
                first_user_index = index
                break

        if first_user_index < 0:
            base_end = 1
        else:
            base_end = first_user_index + 1
        base_messages = list(messages[:base_end])
        candidate_messages = list(messages[base_end:])
        return base_messages, candidate_messages

    def _calculate_recent_keep_start(self, messages: Sequence[Message]) -> int:
        if not messages:
            return 0

        total_tokens = 0
        text_message_count = 0
        start_index = len(messages)

        for index in range(len(messages) - 1, -1, -1):
            message = messages[index]
            total_tokens += self.agent._context_budget_helper.estimate_message_tokens(message)
            if self._has_textual_content(message):
                text_message_count += 1
            start_index = index

            if len(messages) - start_index > RECENT_KEEP_MAX_MESSAGES:
                break
            if total_tokens >= RECENT_KEEP_MAX_TOKENS:
                break
            if (
                total_tokens >= RECENT_KEEP_MIN_TOKENS
                and text_message_count >= RECENT_KEEP_MIN_TEXT_MESSAGES
            ):
                break

        start_index = max(0, start_index)
        if len(messages) - start_index > RECENT_KEEP_MAX_MESSAGES:
            start_index = max(start_index, len(messages) - RECENT_KEEP_MAX_MESSAGES)
        return self._adjust_start_index_to_preserve_pairs(messages, start_index)

    def _adjust_start_index_to_preserve_pairs(
        self,
        messages: Sequence[Message],
        start_index: int,
    ) -> int:
        if start_index <= 0 or start_index >= len(messages):
            return max(0, min(start_index, len(messages)))

        adjusted = start_index
        needed_tool_call_ids = {
            str(getattr(item, "tool_call_id", "") or "").strip()
            for item in messages[start_index:]
            if item.role == "tool" and str(getattr(item, "tool_call_id", "") or "").strip()
        }
        if not needed_tool_call_ids:
            return adjusted

        for index in range(start_index - 1, -1, -1):
            message = messages[index]
            if message.role != "assistant":
                continue
            matching_ids = {
                str(call.get("id") or "").strip()
                for call in list(getattr(message, "tool_calls", []) or [])
                if isinstance(call, dict) and str(call.get("id") or "").strip() in needed_tool_call_ids
            }
            if not matching_ids:
                continue
            adjusted = index
            needed_tool_call_ids -= matching_ids
            if not needed_tool_call_ids:
                break

        return adjusted

    def _build_boundary_message(
        self,
        *,
        boundary_id: str,
        budget: Dict[str, Any],
        dropped_count: int,
        kept_count: int,
    ) -> Message:
        lines = [
            "[context-boundary]",
            f"id: {boundary_id}",
            "reason: compacted older transcript into structured summary and attachments",
            f"dropped_message_count: {dropped_count}",
            f"kept_recent_message_count: {kept_count}",
            f"estimated_prompt_tokens_before: {int(budget.get('estimated_prompt_tokens', 0) or 0)}",
            f"effective_context_window: {int(budget.get('effective_context_window', 0) or 0)}",
        ]
        return Message(
            role="system",
            content="\n".join(lines),
            metadata={
                "synthetic": "context_boundary",
                "boundary_id": boundary_id,
            },
        )

    def _build_attachment_messages(self, *, query: str) -> List[Message]:
        attachments: List[Message] = []
        task_contract = self._build_task_contract_attachment(query=query)
        recent_files = self._build_recent_files_attachment()
        evidence = self._build_evidence_attachment(query=query)
        runtime_context = self._build_runtime_context_attachment()
        for item in (task_contract, recent_files, evidence, runtime_context):
            if item is not None:
                attachments.append(item)
        return attachments

    def _build_task_contract_attachment(self, *, query: str) -> Optional[Message]:
        task_contract = self.agent._context_layers.get("task_contract")
        if not isinstance(task_contract, dict):
            task_contract = {}
        runtime_context = self.agent._context_layers.get("runtime_context")
        package = {}
        if isinstance(runtime_context, dict) and isinstance(runtime_context.get("confirmed_task_package"), dict):
            package = dict(runtime_context.get("confirmed_task_package") or {})

        goal = str(
            package.get("user_goal")
            or package.get("goal")
            or task_contract.get("query")
            or query
            or ""
        ).strip()
        expected_outputs = [
            str(item).strip()
            for item in list(task_contract.get("expected_output_files") or [])
            if str(item).strip()
        ]
        expected_edit_steps = []
        for item in list(task_contract.get("expected_edit_steps") or []):
            if isinstance(item, dict):
                label = str(item.get("label") or item.get("path") or "").strip()
            else:
                label = str(item or "").strip()
            if label:
                expected_edit_steps.append(label)

        lines = [
            "[context-attachment]",
            "type: task_contract",
            f"goal: {self.agent._truncate_text(goal, limit=360)}",
        ]
        title = str(package.get("title") or "").strip()
        if title:
            lines.append(f"title: {self.agent._truncate_text(title, limit=180)}")
        for key, label in (
            ("requirements", "requirements"),
            ("deliverables", "deliverables"),
            ("success_criteria", "success_criteria"),
            ("constraints", "constraints"),
            ("open_questions", "open_questions"),
        ):
            values = [
                self.agent._truncate_text(item, limit=220)
                for item in self._task_package_text_list(package.get(key))
            ][:6]
            if values:
                lines.append(f"{label}:")
                for value in values:
                    lines.append(f"- {value}")
        if expected_outputs:
            lines.append("expected_output_files: " + ", ".join(expected_outputs[:8]))
        if expected_edit_steps:
            lines.append("expected_edit_steps: " + ", ".join(expected_edit_steps[:8]))

        if len(lines) <= 3 and not expected_outputs and not expected_edit_steps:
            return None
        return Message(
            role="system",
            content=self.agent._truncate_text("\n".join(lines).strip(), limit=REHYDRATE_ATTACHMENT_MAX_CHARS),
            metadata={"synthetic": "context_attachment", "attachment_type": "task_contract"},
        )

    @staticmethod
    def _task_package_text_list(value: Any) -> List[str]:
        if value is None:
            return []
        if isinstance(value, str):
            text = value.strip()
            return [text] if text else []
        if not isinstance(value, (list, tuple, set)):
            return []
        items: List[str] = []
        for item in value:
            if isinstance(item, dict):
                text = str(
                    item.get("summary")
                    or item.get("text")
                    or item.get("content")
                    or item.get("name")
                    or item.get("path")
                    or ""
                ).strip()
            else:
                text = str(item or "").strip()
            if text and text not in items:
                items.append(text)
        return items

    def _build_recent_files_attachment(self) -> Optional[Message]:
        recent_files_raw = self.agent._context_layers.get("recent_files")
        if not isinstance(recent_files_raw, list) or not recent_files_raw:
            return None

        lines = ["[context-attachment]", "type: recent_files"]
        item_count = 0
        for item in recent_files_raw[:REHYDRATE_MAX_RECENT_FILES]:
            if not isinstance(item, dict):
                continue
            path = str(item.get("path") or "").strip()
            if not path:
                continue
            item_count += 1
            action = str(item.get("action") or "").strip() or "unknown"
            preview = self.agent._truncate_text(item.get("preview") or "", limit=360)
            lines.append(f"path: {path}")
            lines.append(f"action: {action}")
            range_parts: List[str] = []
            for key in ("start_line", "end_line", "line_count", "char_count"):
                value = item.get(key)
                if value is None or value == "":
                    continue
                range_parts.append(f"{key}={value}")
            if range_parts:
                lines.append("metadata: " + ", ".join(range_parts))
            if "is_partial_view" in item:
                lines.append(f"is_partial_view: {bool(item.get('is_partial_view'))}")
            if preview:
                lines.append(f"preview: {preview}")
            next_suggestions = item.get("next")
            if isinstance(next_suggestions, list) and next_suggestions:
                lines.append("next:")
                for suggestion in next_suggestions[:3]:
                    text = self.agent._truncate_text(suggestion or "", limit=180)
                    if text:
                        lines.append(f"- {text}")
            artifact_ref = str(item.get("artifact_ref") or "").strip()
            if artifact_ref:
                lines.append(f"artifact_ref: {artifact_ref}")
            lines.append("---")

        if item_count <= 0:
            return None
        content = "\n".join(lines).strip()
        return Message(
            role="system",
            content=self.agent._truncate_text(content, limit=REHYDRATE_ATTACHMENT_MAX_CHARS),
            metadata={"synthetic": "context_attachment", "attachment_type": "recent_files"},
        )

    def _build_evidence_attachment(self, *, query: str) -> Optional[Message]:
        evidence_raw = self.agent._context_layers.get("evidence_cache")
        if not isinstance(evidence_raw, list) or not evidence_raw:
            return None

        lines = [
            "[context-attachment]",
            "type: evidence_cache",
            f"goal: {self.agent._truncate_text(query, limit=180)}",
        ]
        item_count = 0
        for item in evidence_raw[:REHYDRATE_MAX_EVIDENCE_ITEMS]:
            if not isinstance(item, dict):
                continue
            kind = str(item.get("kind") or "").strip() or "evidence"
            path = str(item.get("path") or "").strip()
            summary = self.agent._truncate_text(item.get("summary") or "", limit=280)
            if path:
                lines.append(f"{kind}: {path}")
            else:
                lines.append(f"{kind}:")
            if summary:
                lines.append(f"summary: {summary}")
            query_text = str(item.get("query") or "").strip()
            if query_text:
                lines.append(f"query: {self.agent._truncate_text(query_text, limit=180)}")
            lines.append("---")
            item_count += 1

        if item_count <= 0:
            return None
        content = "\n".join(lines).strip()
        return Message(
            role="system",
            content=self.agent._truncate_text(content, limit=REHYDRATE_ATTACHMENT_MAX_CHARS),
            metadata={"synthetic": "context_attachment", "attachment_type": "evidence_cache"},
        )

    def _build_runtime_context_attachment(self) -> Optional[Message]:
        runtime_context = self.agent._context_layers.get("runtime_context")
        if not isinstance(runtime_context, dict):
            return None

        primary_edit_target = str(runtime_context.get("primary_edit_target") or "").strip()
        write_paths = [
            str(item).strip()
            for item in list(runtime_context.get("write_paths") or [])
            if str(item).strip()
        ]
        if not (primary_edit_target or write_paths):
            return None

        lines = ["[context-attachment]", "type: runtime_context"]
        if primary_edit_target:
            lines.append(f"primary_edit_target: {primary_edit_target}")
        if write_paths:
            lines.append("write_paths: " + ", ".join(write_paths[:8]))

        return Message(
            role="system",
            content=self.agent._truncate_text("\n".join(lines).strip(), limit=REHYDRATE_ATTACHMENT_MAX_CHARS),
            metadata={"synthetic": "context_attachment", "attachment_type": "runtime_context"},
        )

    def _has_textual_content(self, message: Message) -> bool:
        if message.role == "assistant":
            return bool(self.agent._message_text(message))
        if message.role == "user":
            return bool(self.agent._message_text(message))
        return False
