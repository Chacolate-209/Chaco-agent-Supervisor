from __future__ import annotations

import os
from copy import deepcopy
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from server.app.core_tool.core.policy_manifest import execution_scope_contract, policy_snapshot

if TYPE_CHECKING:
    from server.app.core_tool.agent_toolkit.agent.llm_agent import LLMAgent


RECENT_FILES_MAX_ITEMS = int(
    os.getenv("AGENT_TOOLKIT_CONTEXT_RECENT_FILES_MAX_ITEMS", "12")
)
EVIDENCE_CACHE_MAX_ITEMS = int(
    os.getenv("AGENT_TOOLKIT_CONTEXT_EVIDENCE_CACHE_MAX_ITEMS", "24")
)


class TaskContextStateHelper:
    def __init__(self, agent: "LLMAgent") -> None:
        self.agent = agent

    def default_context_layers(self, *, query: str) -> Dict[str, Any]:
        expected_output_files = self.agent._resolve_expected_output_files(query=query)
        expected_edit_steps = self.agent._extract_expected_edit_steps(query=query)
        return {
            "invariant": {
                "work_dir": str(self.agent.work_dir or ""),
                "allowed_tool_keys": list(self.agent.allowed_tool_keys),
                "file_system_fixed_paths": list(self.agent.file_system_fixed_paths),
                "file_system_read_paths": list(self.agent.file_system_read_paths),
                "file_system_write_paths": list(self.agent.file_system_write_paths),
                "scope_contract": execution_scope_contract(work_dir=str(self.agent.work_dir or "")),
                "policy_manifest": policy_snapshot(applies_to=("execution_run",)),
            },
            "task_contract": {
                "query": str(query or "").strip(),
                "expected_output_files": list(expected_output_files),
                "expected_edit_steps": list(expected_edit_steps),
            },
            "working_summary": {
                "goal": str(query or "").strip(),
                "task_phase": "discover",
                "active_files": [],
                "verified_facts": [],
                "open_questions": [],
                "completed_outputs": [],
                "pending_outputs": list(expected_output_files),
                "completed_edit_steps": [],
                "pending_edit_steps": [str(item.get("label") or "").strip() for item in expected_edit_steps],
                "known_failures": [],
                "avoid_repeating": [],
                "next_step": "",
            },
            "runtime_context": {
                "primary_edit_target": self.agent._primary_edit_target_path(),
                "write_paths": list(self.agent.file_system_write_paths),
            },
            "tool_ledger": [],
            "evidence_cache": [],
            "recent_files": [],
            "artifacts": [],
        }

    @staticmethod
    def default_compaction_state() -> Dict[str, Any]:
        return {
            "version": 2,
            "last_compacted_round": 0,
            "compaction_count": 0,
            "microcompact_count": 0,
            "boundary_count": 0,
            "last_boundary_id": "",
            "last_compaction_reason": "",
            "last_compacted_message_count": 0,
            "last_compacted_token_estimate": 0,
            "last_actual_prompt_tokens": 0,
            "preserved_recent_message_count": 0,
            "token_budget": {},
        }

    def sync_from_state(self, *, state: Dict[str, Any], query: str) -> None:
        loaded_layers = state.get("context_layers")
        if isinstance(loaded_layers, dict):
            self.agent._context_layers = deepcopy(loaded_layers)
        else:
            self.agent._context_layers = self.default_context_layers(query=query)

        default_layers = self.default_context_layers(query=query)
        for key, default_value in default_layers.items():
            if key not in self.agent._context_layers:
                self.agent._context_layers[key] = deepcopy(default_value)

        task_contract = self.agent._context_layers.get("task_contract")
        if not isinstance(task_contract, dict):
            task_contract = {}
            self.agent._context_layers["task_contract"] = task_contract
        task_contract["query"] = str(query or "").strip()
        task_contract["expected_output_files"] = self.agent._expected_output_files(query=query)
        task_contract["expected_edit_steps"] = self.agent._expected_edit_steps(query=query)

        invariant = self.agent._context_layers.get("invariant")
        if not isinstance(invariant, dict):
            invariant = {}
            self.agent._context_layers["invariant"] = invariant
        invariant["work_dir"] = str(self.agent.work_dir or "")
        invariant["allowed_tool_keys"] = list(self.agent.allowed_tool_keys)
        invariant["file_system_fixed_paths"] = list(self.agent.file_system_fixed_paths)
        invariant["file_system_read_paths"] = list(self.agent.file_system_read_paths)
        invariant["file_system_write_paths"] = list(self.agent.file_system_write_paths)
        # These are derived on every resume so a persisted model state cannot
        # widen the execution scope or silently downgrade policy metadata.
        invariant["scope_contract"] = execution_scope_contract(work_dir=str(self.agent.work_dir or ""))
        invariant["policy_manifest"] = policy_snapshot(applies_to=("execution_run",))

        loaded_compaction = state.get("compaction")
        if isinstance(loaded_compaction, dict):
            self.agent._compaction_state = deepcopy(loaded_compaction)
        else:
            self.agent._compaction_state = self.default_compaction_state()

        for key, value in self.default_compaction_state().items():
            self.agent._compaction_state.setdefault(key, deepcopy(value))

        self._ensure_list_layer("tool_ledger")
        self._ensure_list_layer("evidence_cache")
        self._ensure_list_layer("recent_files")
        artifact_items = self._ensure_list_layer("artifacts")
        self.agent._artifact_sequence = len(artifact_items)
        self.refresh_runtime_context()
        self.agent._refresh_working_summary(query=query)

    def sync_to_state(self, state: Dict[str, Any]) -> None:
        state["context_layers"] = deepcopy(self.agent._context_layers)
        state["compaction"] = deepcopy(self.agent._compaction_state)

    def refresh_runtime_context(
        self,
        *,
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        runtime_context = self.agent._context_layers.get("runtime_context")
        if not isinstance(runtime_context, dict):
            runtime_context = {}
            self.agent._context_layers["runtime_context"] = runtime_context

        runtime_context["primary_edit_target"] = self.agent._primary_edit_target_path()
        runtime_context["write_paths"] = list(self.agent.file_system_write_paths)
        confirmed_task_package = self.agent.runtime_context.get("confirmed_task_package")
        if isinstance(confirmed_task_package, dict) and confirmed_task_package:
            runtime_context["confirmed_task_package"] = dict(confirmed_task_package)
        if isinstance(tools, list):
            runtime_context["tool_names"] = [
                str(item.get("tool_name") or "").strip()
                for item in tools
                if isinstance(item, dict) and str(item.get("tool_name") or "").strip()
            ]

    def record_tool_metadata(self, metadata: Dict[str, Any]) -> None:
        recent_files = metadata.get("recent_files")
        if isinstance(recent_files, list):
            for item in recent_files:
                if not isinstance(item, dict):
                    continue
                self._upsert_recent_file(
                    path=item.get("path"),
                    action=item.get("action"),
                    preview=item.get("preview"),
                    artifact_ref=item.get("artifact_ref"),
                    query=item.get("query"),
                    start_line=item.get("start_line"),
                    end_line=item.get("end_line"),
                    line_count=item.get("line_count"),
                    char_count=item.get("char_count"),
                    is_partial_view=item.get("is_partial_view"),
                    next_suggestions=item.get("next"),
                )

        evidence_items = metadata.get("evidence_items")
        if isinstance(evidence_items, list):
            for item in evidence_items:
                if not isinstance(item, dict):
                    continue
                self._append_evidence(
                    kind=item.get("kind"),
                    path=item.get("path"),
                    summary=item.get("summary"),
                    query=item.get("query"),
                    artifact_ref=item.get("artifact_ref"),
                )

        write_path = str(metadata.get("write_path") or "").strip()
        if write_path and not recent_files:
            self._upsert_recent_file(
                path=write_path,
                action="write",
                preview="file updated successfully",
                artifact_ref=metadata.get("artifact_ref"),
                start_line=metadata.get("start_line"),
                end_line=metadata.get("end_line"),
                line_count=metadata.get("line_count"),
                char_count=metadata.get("char_count"),
                is_partial_view=False,
            )

    def _ensure_list_layer(self, key: str) -> List[Any]:
        current = self.agent._context_layers.get(key)
        if isinstance(current, list):
            return current
        current = []
        self.agent._context_layers[key] = current
        return current

    def _upsert_recent_file(
        self,
        *,
        path: Any,
        action: Any,
        preview: Any,
        artifact_ref: Any = None,
        query: Any = None,
        start_line: Any = None,
        end_line: Any = None,
        line_count: Any = None,
        char_count: Any = None,
        is_partial_view: Any = None,
        next_suggestions: Any = None,
    ) -> None:
        normalized_path = str(path or "").strip().replace("\\", "/")
        if not normalized_path:
            return

        recent_files = self._ensure_list_layer("recent_files")
        timestamp_utc = datetime.now(timezone.utc).isoformat()
        entry = {
            "path": normalized_path,
            "action": str(action or "").strip() or "unknown",
            "preview": self.agent._truncate_text(preview or "", limit=520),
            "artifact_ref": str(artifact_ref or "").strip(),
            "query": str(query or "").strip(),
            "timestamp_utc": timestamp_utc,
        }
        for key, raw_value in (
            ("start_line", start_line),
            ("end_line", end_line),
            ("line_count", line_count),
            ("char_count", char_count),
        ):
            if raw_value is None or raw_value == "":
                continue
            try:
                entry[key] = max(0, int(raw_value))
            except Exception:
                continue
        if is_partial_view is not None:
            entry["is_partial_view"] = bool(is_partial_view)
        if isinstance(next_suggestions, list):
            entry["next"] = [
                self.agent._truncate_text(item, limit=220)
                for item in next_suggestions
                if str(item or "").strip()
            ][:4]

        deduped = [item for item in recent_files if not (isinstance(item, dict) and str(item.get("path") or "").strip().lower() == normalized_path.lower())]
        deduped.insert(0, entry)
        del deduped[RECENT_FILES_MAX_ITEMS:]
        self.agent._context_layers["recent_files"] = deduped

    def _append_evidence(
        self,
        *,
        kind: Any,
        path: Any = None,
        summary: Any = None,
        query: Any = None,
        artifact_ref: Any = None,
    ) -> None:
        summary_text = self.agent._truncate_text(summary or "", limit=520)
        path_text = str(path or "").strip().replace("\\", "/")
        if not summary_text and not path_text:
            return

        evidence_cache = self._ensure_list_layer("evidence_cache")
        fingerprint = (
            str(kind or "").strip().lower(),
            path_text.lower(),
            summary_text[:180],
        )
        deduped = [
            item
            for item in evidence_cache
            if not (
                isinstance(item, dict)
                and (
                    str(item.get("kind") or "").strip().lower(),
                    str(item.get("path") or "").strip().replace("\\", "/").lower(),
                    str(item.get("summary") or "").strip()[:180],
                )
                == fingerprint
            )
        ]
        deduped.insert(
            0,
            {
                "kind": str(kind or "").strip() or "evidence",
                "path": path_text,
                "summary": summary_text,
                "query": str(query or "").strip(),
                "artifact_ref": str(artifact_ref or "").strip(),
                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            },
        )
        del deduped[EVIDENCE_CACHE_MAX_ITEMS:]
        self.agent._context_layers["evidence_cache"] = deduped
