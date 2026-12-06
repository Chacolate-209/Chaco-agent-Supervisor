from __future__ import annotations

from typing import TYPE_CHECKING, Dict, List

from server.app.core_tool.agent_toolkit.common.types import Message

if TYPE_CHECKING:
    from server.app.core_tool.agent_toolkit.agent.llm_agent import LLMAgent


class TaskContextSummaryHelper:
    def __init__(self, agent: "LLMAgent") -> None:
        self.agent = agent

    def refresh_working_summary(self, *, query: str) -> None:
        summary = self.agent._context_layers.setdefault("working_summary", {})
        if not isinstance(summary, dict):
            summary = {}
            self.agent._context_layers["working_summary"] = summary

        expected_outputs = list(
            self.agent._context_layers.get("task_contract", {}).get("expected_output_files") or []
        )
        pending_edit_steps_raw = self.agent._collect_pending_edit_steps(query=query)
        pending_edit_steps = [
            str(item.get("label") or "").strip()
            for item in pending_edit_steps_raw
            if isinstance(item, dict)
        ]
        expected_edit_steps = [
            str(item.get("label") or "").strip()
            for item in self.agent._expected_edit_steps(query=query)
            if isinstance(item, dict)
        ]

        tool_ledger = self.agent._context_layers.get("tool_ledger")
        completed_outputs: List[str] = []
        known_failures: List[str] = []
        avoid_repeating: List[str] = []
        if isinstance(tool_ledger, list):
            seen_output: set[str] = set()
            seen_failure: set[str] = set()
            seen_avoid: set[str] = set()
            for entry in tool_ledger:
                if not isinstance(entry, dict):
                    continue
                if (
                    str(entry.get("tool_name") or "").strip()
                    in {
                        "file_system---write_file",
                        "file_system---append_file",
                        "file_system---replace_text",
                        "file_system---replace_file_lines",
                    }
                    and str(entry.get("result_status") or "").strip() == "success"
                ):
                    write_path = str(entry.get("write_path") or "").strip()
                    if write_path and write_path not in seen_output:
                        seen_output.add(write_path)
                        completed_outputs.append(write_path)

                failure = str(entry.get("failure_summary") or "").strip()
                if failure and failure not in seen_failure:
                    seen_failure.add(failure)
                    known_failures.append(failure)

                avoid = str(entry.get("avoid_repeating") or "").strip()
                if avoid and avoid not in seen_avoid:
                    seen_avoid.add(avoid)
                    avoid_repeating.append(avoid)

        pending_outputs = [item for item in expected_outputs if item not in set(completed_outputs)]
        recent_files = self.agent._context_layers.get("recent_files")
        active_files = [
            str(item.get("path") or "").strip()
            for item in list(recent_files or [])
            if isinstance(item, dict) and str(item.get("path") or "").strip()
        ][:5]
        evidence_cache = self.agent._context_layers.get("evidence_cache")
        verified_facts = [
            self.agent._truncate_text(item.get("summary") or "", limit=180)
            for item in list(evidence_cache or [])
            if isinstance(item, dict) and str(item.get("summary") or "").strip()
        ][:5]
        download_items = self.agent._collect_successful_download_items()
        downloaded_files = [
            str(item.get("path") or "").strip()
            for item in download_items
            if isinstance(item, dict) and str(item.get("path") or "").strip()
        ][:8]
        if download_items:
            preview_paths = ", ".join(downloaded_files[:3]) or f"{len(download_items)} files"
            download_fact = f"{len(download_items)} files already downloaded: {preview_paths}"
            if download_fact not in verified_facts:
                verified_facts = [download_fact] + verified_facts
                verified_facts = verified_facts[:5]

        if pending_outputs and download_items:
            task_phase = "write_output"
        elif pending_outputs or pending_edit_steps:
            task_phase = "edit"
        elif active_files and verified_facts:
            task_phase = "verify"
        elif active_files:
            task_phase = "read"
        else:
            task_phase = "discover"

        open_questions: List[str] = []
        if pending_outputs:
            open_questions.append("which remaining outputs still need to be written")
        if pending_edit_steps:
            open_questions.append("which requested edits are still missing in the target file")
        if not active_files and not download_items:
            open_questions.append("which files should be opened next to finish the task")

        if pending_outputs and download_items:
            next_step = f"use the existing downloaded files and write missing outputs: {', '.join(pending_outputs)}"
            if not any("do not call downloader---download again" in item for item in avoid_repeating):
                avoid_repeating.append(
                    "do not call downloader---download again when the required files are already in downloads/"
                )
        elif pending_outputs:
            next_step = f"continue and write missing outputs: {', '.join(pending_outputs)}"
        elif pending_edit_steps:
            next_step = f"continue and finish pending edits: {', '.join(pending_edit_steps)}"
        elif active_files and verified_facts:
            next_step = "verify the final state and finish the task"
        else:
            next_step = "continue collecting evidence and move the task forward"

        summary["goal"] = str(query or "").strip()
        summary["task_phase"] = task_phase
        summary["active_files"] = active_files
        summary["verified_facts"] = verified_facts
        summary["open_questions"] = open_questions[:5]
        summary["completed_outputs"] = completed_outputs
        summary["pending_outputs"] = pending_outputs
        summary["downloaded_files"] = downloaded_files
        summary["completed_edit_steps"] = [
            item for item in expected_edit_steps if item and item not in set(pending_edit_steps)
        ]
        summary["pending_edit_steps"] = pending_edit_steps
        summary["known_failures"] = known_failures[:8]
        summary["avoid_repeating"] = avoid_repeating[:8]
        summary["next_step"] = next_step

    def build_context_summary_message(self, *, query: str) -> Message:
        self.refresh_working_summary(query=query)
        summary = self.agent._context_layers.get("working_summary")
        if not isinstance(summary, dict):
            summary = {}

        tool_ledger = self.agent._context_layers.get("tool_ledger")
        recent_entries = tool_ledger[-5:] if isinstance(tool_ledger, list) else []
        lines = [
            "[context-summary]",
            f"goal: {self.agent._truncate_text(summary.get('goal') or query, limit=240)}",
            f"task_phase: {str(summary.get('task_phase') or 'discover')}",
            "required_outputs: "
            + (
                ", ".join(self.agent._context_layers.get("task_contract", {}).get("expected_output_files") or [])
                or "none"
            ),
            "completed_outputs: " + (", ".join(summary.get("completed_outputs") or []) or "none"),
            "pending_outputs: " + (", ".join(summary.get("pending_outputs") or []) or "none"),
            "completed_edit_steps: " + (", ".join(summary.get("completed_edit_steps") or []) or "none"),
            "pending_edit_steps: " + (", ".join(summary.get("pending_edit_steps") or []) or "none"),
            "active_files: " + (", ".join(summary.get("active_files") or []) or "none"),
            "downloaded_files: " + (", ".join(summary.get("downloaded_files") or []) or "none"),
        ]

        verified_facts = list(summary.get("verified_facts") or [])
        open_questions = list(summary.get("open_questions") or [])
        known_failures = list(summary.get("known_failures") or [])
        avoid_repeating = list(summary.get("avoid_repeating") or [])
        if verified_facts:
            lines.append("verified_facts:")
            for item in verified_facts[:4]:
                lines.append(f"- {self.agent._truncate_text(item, limit=220)}")
        if open_questions:
            lines.append("open_questions:")
            for item in open_questions[:4]:
                lines.append(f"- {self.agent._truncate_text(item, limit=220)}")
        if known_failures:
            lines.append("known_failures:")
            for item in known_failures[:4]:
                lines.append(f"- {self.agent._truncate_text(item, limit=220)}")
        if avoid_repeating:
            lines.append("avoid_repeating:")
            for item in avoid_repeating[:4]:
                lines.append(f"- {self.agent._truncate_text(item, limit=220)}")
        if recent_entries:
            lines.append("recent_tool_outcomes:")
            for entry in recent_entries:
                if not isinstance(entry, dict):
                    continue
                tool_name = str(entry.get("tool_name") or "").strip() or "unknown_tool"
                result_status = str(entry.get("result_status") or "").strip() or "unknown"
                detail = (
                    str(entry.get("write_path") or "").strip()
                    or str(entry.get("read_path") or "").strip()
                    or str(entry.get("query") or "").strip()
                    or str(entry.get("failure_summary") or "").strip()
                )
                if detail:
                    lines.append(
                        f"- {tool_name}: {result_status} | "
                        f"{self.agent._truncate_text(detail, limit=180)}"
                    )
                else:
                    lines.append(f"- {tool_name}: {result_status}")

        token_budget = self.agent._compaction_state.get("token_budget")
        if isinstance(token_budget, dict) and token_budget:
            lines.append(
                "token_budget: "
                f"estimated={int(token_budget.get('estimated_prompt_tokens', 0) or 0)}"
                f", threshold={int(token_budget.get('auto_compact_threshold', 0) or 0)}"
                f", left={int(token_budget.get('percent_left', 0) or 0)}%"
            )

        lines.append("next_step: " + str(summary.get("next_step") or "continue"))
        return Message(
            role="system",
            content="\n".join(lines).strip(),
            metadata={"synthetic": "context_summary"},
        )
