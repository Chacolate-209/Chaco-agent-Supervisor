import json
import logging
import os
import re
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, Any, List, Optional

logger = logging.getLogger(__name__)

_RECOVERABLE_INFORMATION_TOOLS = frozenset(
    {"memory_search", "memory_timeline", "session_memory", "check"}
)

#: How many independent new packages one response may dispatch at once.
MAX_PARALLEL_PACKAGES = 3

# One declaration controls how each supervisor module may receive data blocks.
# ``material`` is reserved for execution: blocks are persisted into the stable
# task package so toolkit and external CLI workers use the same source files.
_MODULE_BLOCK_CONSUMPTION = {
    "memory_search": "none",
    "memory_timeline": "none",
    "delegate_agent": "material",
    "check": "full",
    "final_answer": "full",
    "schedule": "none",
    "role_builder": "none",
}

from server.app.data_context import DataManager
from server.app.core_tool.core.chat_llm import Chat_llm, Chat_llm_json, Chat_llm_raw
from server.app.prompt.task_prompts import (
    current_prompt_template,
    render_task_processing_prompt,
)
# The supervisor model may emit only the documented contract for the selected
# tool.  The whitelist is derived from the same TOOL_CONTRACTS that renders the
# prompt, so prompt text and validation can no longer drift apart.
from server.app.prompt.supervisor_prompt_v2 import (
    MODEL_TOOL_FIELDS as _MODEL_TOOL_FIELDS,
    build_protocol_repair_prompt,
    render_executed_steps,
    render_loop_hint,
)
from server.app.prompt.final_answer_prompt import (
    build_final_answer_input,
    build_final_answer_prompt,
    split_style_directives,
)
from server.app.core_tool.core.message_cache import message_cache_manager
from server.app.core_tool.core.recent_work_context import conversation_block_state_store
from server.app.core_tool.agent_toolkit.agent.context_budget import TaskContextBudgetHelper
from server.app.core_tool.core.context_scout import (
    build_context_scout,
    render_context_scout,
    render_task_context_scout,
)
from server.app.core_tool.core.main_manager.memory_identity import (
    get_client_type_from_push_key,
    get_memory_owner_session_id,
    normalize_conversation_id,
)
from server.app.core_tool.core.task_io import (
    BlockArtifact,
    TaskArtifacts,
    TaskLineage,
    TaskOut,
    build_task_in,
    extract_task_out,
    merge_confirmed_task_package,
    normalize_confirmed_task_package,
    normalize_text_list,
    record_task_out,
    task_out_to_response,
)
from server.app.core_tool.core.source_eval import (
    SituationSnapshot,
    SourceEvalCache,
    build_source_eval_payload,
    render_source_eval_context,
)
from server.app.core_tool.core.route_guardrails import (
    RouteGuardrailMixin,
)

_KNOWLEDGE_ANCHOR_REFERENTIAL_MARKERS = (
    "\u8fd9\u4e2a",
    "\u90a3\u4e2a",
    "\u8fd9\u4ef6",
    "\u90a3\u4ef6",
    "\u8fd9\u4efd",
    "\u90a3\u4efd",
    "\u8fd9\u7bc7",
    "\u90a3\u7bc7",
    "\u8fd9\u6bb5",
    "\u90a3\u6bb5",
    "\u8fd9\u90e8\u5206",
    "\u90a3\u90e8\u5206",
    "\u4e0a\u9762",
    "\u4e0b\u9762",
    "\u8fd9\u91cc",
)
_KNOWLEDGE_ANCHOR_TOPIC_STOPWORDS = {
    "\u8fd9\u4e2a",
    "\u90a3\u4e2a",
    "\u8fd9\u4e9b",
    "\u90a3\u4e9b",
    "\u8fd9\u4efd",
    "\u90a3\u4efd",
    "\u4e0a\u9762",
    "\u4e0b\u9762",
    "\u524d\u9762",
    "\u540e\u9762",
    "\u8fd9\u91cc",
    "\u90a3\u91cc",
    "\u5185\u5bb9",
    "\u8d44\u6599",
    "\u6587\u4ef6",
    "\u4e1c\u897f",
    "\u90e8\u5206",
}
_KNOWLEDGE_ANCHOR_TOPIC_LEADING_FILLERS = (
    "\u8bf7\u5e2e\u6211",
    "\u9ebb\u70e6\u5e2e\u6211",
    "\u5e2e\u6211\u628a",
    "\u5e2e\u6211",
    "\u5e2e\u5fd9",
    "\u9ebb\u70e6",
    "\u8bf7",
    "\u7ed9\u6211",
    "\u770b\u4e00\u4e0b",
    "\u770b\u4e00\u770b",
    "\u770b\u770b",
    "\u770b\u4e0b",
    "\u77c5\u4e00\u4e0b",
    "\u77c5\u77c5",
    "\u77c5\u4e0b",
    "\u5206\u6790\u4e00\u4e0b",
    "\u5206\u6790\u4e0b",
    "\u5206\u6790",
    "\u6574\u7406\u4e00\u4e0b",
    "\u6574\u7406\u4e0b",
    "\u6574\u7406",
    "\u603b\u7ed3\u4e00\u4e0b",
    "\u603b\u7ed3\u4e0b",
    "\u603b\u7ed3",
    "\u8bf4\u660e\u4e00\u4e0b",
    "\u8bf4\u660e\u4e0b",
    "\u8bf4\u660e",
    "\u786e\u8ba4\u4e00\u4e0b",
    "\u786e\u8ba4\u4e0b",
    "\u786e\u8ba4",
    "\u5904\u7406\u4e00\u4e0b",
    "\u5904\u7406\u4e0b",
    "\u5904\u7406",
    "\u8bb2\u8bb2",
    "\u8bf4\u8bf4",
    "\u628a",
    "\u5c06",
    "\u5148",
    "\u518d",
)
_KNOWLEDGE_ANCHOR_TOPIC_TRAILING_FILLERS = (
    "\u770b\u4e00\u4e0b",
    "\u770b\u4e00\u770b",
    "\u770b\u770b",
    "\u770b\u4e0b",
    "\u77c5\u4e00\u4e0b",
    "\u77c5\u77c5",
    "\u77c5\u4e0b",
    "\u5206\u6790\u4e00\u4e0b",
    "\u5206\u6790\u4e0b",
    "\u6574\u7406\u4e00\u4e0b",
    "\u6574\u7406\u4e0b",
    "\u603b\u7ed3\u4e00\u4e0b",
    "\u603b\u7ed3\u4e0b",
    "\u8bf4\u660e\u4e00\u4e0b",
    "\u8bf4\u660e\u4e0b",
    "\u786e\u8ba4\u4e00\u4e0b",
    "\u786e\u8ba4\u4e0b",
    "\u5904\u7406\u4e00\u4e0b",
    "\u5904\u7406\u4e0b",
    "\u5427",
    "\u5440",
    "\u4e00\u4e0b",
)
_KNOWLEDGE_ANCHOR_IDENTIFIER_STOPWORDS = {
    "__init__",
    "__init__.py",
}
_KNOWLEDGE_ANCHOR_ENGLISH_STOPWORDS = {
    "a",
    "an",
    "and",
    "for",
    "from",
    "in",
    "into",
    "of",
    "on",
    "or",
    "the",
    "this",
    "that",
    "these",
    "those",
    "to",
    "with",
    "focus",
}
class TaskProcessor(RouteGuardrailMixin):
    """Supervisor-side task processor for routing and result handling."""
    def __init__(self):
        self.available_tools = {
            'memory_search': self._memory_search,
            'memory_timeline': self._memory_timeline,
            'session_memory': self._session_memory,
            'schedule': self._schedule,
            'role_builder': self._role_builder,
            'final_answer': self._final_answer,
            'check': self._check_data,
            # Unified scheduler is the only execution entry.
            'delegate_agent': self._delegate_agent,
        }
        self.think_pool = []
        # Per-package next action pinned by a guard, e.g. {"pkg-x": {"action":
        # "audit", "reason": "..."}}.  Scoped to that package only: other
        # packages keep their normal options.
        self.package_next_actions: Dict[str, Dict[str, Any]] = {}
        self._context_file_names: List[str] = []
        # Normal turns finish in two to five routing steps. Keep a small
        # recovery margin without permitting silent retry loops.
        self.max_iterations = 8
        self._context_block_ids: List[int] = []
        # ``check`` is an explicit, bounded promotion from summaries to source
        # text. Keep it separate from selected block ids so ordinary routing
        # prompts stay compact until the supervisor actually requests details.
        self._checked_context_block_ids: List[int] = []
        self._turn_pinned_block_ids: set[int] = set()
        self._context_turn_seq = 0
        # (workspace, package_id) notices rendered into this turn's prompt; they
        # are cleared once the turn ends so the user is told exactly once.
        self._pending_queue_notices: List[tuple[str, str]] = []
        self.current_user_input = ""
        self.current_session_id = ""
        self.current_conversation_id = ""
        self.current_client_type = ""
        # Read-only context source for background runs (execution still happens
        # in ``current_conversation_id``).
        self._context_conversation_id = ""
        self._history_conversation_id = ""
        self._persist_blocks_allowed = True
        self._memory_refs_by_block_id: Dict[int, List[Dict[str, Any]]] = {}
        self._current_turn_memory_refs: List[Dict[str, Any]] = []
        self._implicit_memory_refs: List[Dict[str, Any]] = []
        self._context_scout: Dict[str, Any] = {}
        self._source_eval_cache = SourceEvalCache()
        self.data_manager = DataManager(llm=Chat_llm)

    def _set_context_block_ids(self, block_ids: List[int], *, append: bool = False) -> None:
        valid_ids: List[int] = []
        for block_id in block_ids:
            try:
                value = int(block_id)
            except Exception:
                continue
            if self.data_manager.get_block(value):
                valid_ids.append(value)

        if append:
            promoted: List[int] = []
            for block_id in valid_ids:
                if block_id not in promoted:
                    promoted.append(block_id)
            merged = promoted + [
                block_id for block_id in self._context_block_ids if block_id not in promoted
            ]
            self._context_block_ids = merged[:96]
        else:
            deduped: List[int] = []
            for block_id in valid_ids:
                if block_id in deduped:
                    continue
                deduped.append(block_id)
            self._context_block_ids = deduped[:96]

    def _get_context_block_ids(self) -> List[int]:
        return list(self._context_block_ids)

    def _pin_role_design_skill(self) -> int:
        from server.app.core_tool.core.role_builder_tool import ROLE_DESIGN_SKILL_PATH, ROLE_DESIGN_SOURCE

        block_id = next(
            (
                block.id for block in self.data_manager.get_all_blocks()
                if block.source == ROLE_DESIGN_SOURCE and block.parent_id is None
            ),
            0,
        )
        if not block_id:
            block_id = self.data_manager.add_data(
                ROLE_DESIGN_SKILL_PATH.read_text(encoding="utf-8"),
                data_type="skill",
                source=ROLE_DESIGN_SOURCE,
                metadata={"skip_llm_summary": True, "summary_override": "Workbench 角色设计 Skill"},
            )
        self._set_context_block_ids([block_id], append=True)
        checked = getattr(self, "_checked_context_block_ids", [])
        self._checked_context_block_ids = [block_id, *(bid for bid in checked if bid != block_id)]
        self._touch_context_blocks([block_id], pin=True)
        return block_id

    def _role_design_key(self) -> str:
        return str(self.current_conversation_id or self.current_session_id or "default")

    def _unpin_role_design_skill(self) -> None:
        from server.app.core_tool.core.role_builder_tool import ROLE_DESIGN_SOURCE

        skill_ids = {block.id for block in self.data_manager.get_all_blocks() if block.source == ROLE_DESIGN_SOURCE}
        self._set_context_block_ids([bid for bid in self._get_context_block_ids() if bid not in skill_ids])
        self._checked_context_block_ids = [bid for bid in self._checked_context_block_ids if bid not in skill_ids]
        self._turn_pinned_block_ids.difference_update(skill_ids)

    def _restore_conversation_blocks(self) -> int:
        # Background runs may read a source conversation's block snapshot
        # while executing in their own hidden conversation; the read side is
        # independent of the write side on purpose.
        state = conversation_block_state_store.load(
            conversation_id=getattr(self, "_context_conversation_id", "") or self.current_conversation_id,
            session_id=self.current_session_id,
        )
        if state is None:
            self.data_manager.clear()
            self._context_block_ids = []
            self._context_file_names = []
            self._context_turn_seq = 0
            return 0
        restored = self.data_manager.restore_state(state.data_state)
        selected = [
            block_id
            for block_id in state.selected_block_ids
            if self.data_manager.get_block(block_id) is not None
        ]
        if not selected:
            selected = self.data_manager.get_selectable_ids()[:10]
        self._set_context_block_ids(selected)
        self._set_context_file_names(state.file_names)
        self._context_turn_seq = max(0, int(getattr(state, "turn_seq", 0) or 0))
        return len(restored)

    def _bounded_context_snapshot(self) -> Dict[str, Any]:
        """Persist only the active Block chain and its chunk children."""
        snapshot = self.data_manager.snapshot_state()
        raw_blocks = [item for item in snapshot.get("blocks") or [] if isinstance(item, dict)]
        by_id = {int(item.get("id") or 0): item for item in raw_blocks}
        keep_ids: set[int] = set()
        kept_top_level: List[int] = []
        used_bytes = 0
        max_bytes = max(256_000, int(os.getenv("CHACO_BLOCK_STATE_MAX_BYTES") or 2_000_000))
        for block_id in self._get_context_block_ids()[:96]:
            parent = by_id.get(int(block_id))
            if not parent:
                continue
            group_ids = [int(block_id)] + [
                int(item) for item in parent.get("chunk_ids") or [] if int(item) in by_id
            ]
            group = [by_id[item] for item in group_ids if item in by_id]
            group_bytes = len(json.dumps(group, ensure_ascii=False, default=str).encode("utf-8"))
            if kept_top_level and used_bytes + group_bytes > max_bytes:
                continue
            kept_top_level.append(int(block_id))
            keep_ids.update(group_ids)
            used_bytes += group_bytes
        self._context_block_ids = kept_top_level
        return {
            "id_counter": int(snapshot.get("id_counter") or 0),
            "blocks": [item for item in raw_blocks if int(item.get("id") or 0) in keep_ids],
        }

    def _persist_conversation_blocks(self) -> None:
        if not getattr(self, "_persist_blocks_allowed", True):
            # A planned wake must never rewrite the user's conversation state.
            return
        conversation_block_state_store.save(
            conversation_id=self.current_conversation_id,
            session_id=self.current_session_id,
            data_state=self._bounded_context_snapshot(),
            selected_block_ids=self._get_context_block_ids(),
            file_names=self._get_context_file_names(),
            turn_seq=max(0, int(getattr(self, "_context_turn_seq", 0) or 0)),
        )

    def _render_checked_context_data(self, *, max_chars: int = 6000) -> str:
        checked_ids = self._normalize_block_ids(
            getattr(self, "_checked_context_block_ids", [])
        )
        if not checked_ids:
            return "None"
        return (
            self.data_manager.render_blocks(
                checked_ids,
                include_data=True,
                max_chars=max_chars,
            )
            or "None"
        )

    def _expand_check_block_ids(
        self,
        block_ids: List[int],
        query_text: str,
        *,
        limit: int = 4,
    ) -> List[int]:
        """Resolve chunked parents to the child chunks most relevant to check."""
        expanded: List[int] = []
        for block_id in self._normalize_block_ids(block_ids):
            block = self.data_manager.get_block(block_id)
            if block is None:
                continue
            child_ids = self._normalize_block_ids(
                list(block.chunk_ids or []) if block.is_chunked else []
            )
            if child_ids:
                ranked = self._rank_block_ids_by_query(query_text, child_ids)
                candidates = ranked or child_ids[:2]
            else:
                candidates = [block_id]
            for candidate in candidates:
                if candidate not in expanded:
                    expanded.append(candidate)
                if len(expanded) >= max(1, int(limit)):
                    return expanded
        return expanded

    def _set_context_file_names(self, file_names: List[Any], *, append: bool = False) -> None:
        normalized = normalize_text_list(file_names)[:20]
        if append:
            merged = list(self._context_file_names)
            for file_name in normalized:
                if file_name in merged:
                    merged.remove(file_name)
                merged.insert(0, file_name)
            self._context_file_names = merged[:20]
            return
        self._context_file_names = normalized

    def _get_context_file_names(self) -> List[str]:
        return list(self._context_file_names)

    @staticmethod
    def _normalize_block_ids(block_ids: Any) -> List[int]:
        if block_ids is None:
            return []
        if not isinstance(block_ids, (list, tuple, set)):
            block_ids = [block_ids]
        normalized: List[int] = []
        for item in block_ids:
            try:
                value = int(item)
            except Exception:
                continue
            normalized.append(value)
        return normalized

    @staticmethod
    def _detect_time_scope_hint(text: str) -> str:
        content = str(text or "").strip().lower()
        if not content:
            return ""
        mapping = (
            ("today", ("\u4eca\u5929", "\u4eca\u65e5", "today")),
            ("yesterday", ("\u6628\u5929", "\u6628\u65e5", "yesterday")),
            ("last_week", ("\u4e0a\u5468", "\u6700\u8fd1\u4e00\u5468", "last week")),
            ("last_month", ("\u4e0a\u4e2a\u6708", "\u6700\u8fd1\u4e00\u4e2a\u6708", "last month")),
        )
        for label, keywords in mapping:
            if any(keyword in content for keyword in keywords):
                return label
        return ""
    @staticmethod
    def _dedupe_anchor_terms(values: List[str], *, limit: int) -> List[str]:
        normalized: List[str] = []
        seen: set[str] = set()
        for value in values:
            text = str(value or "").strip()
            if not text:
                continue
            key = "".join(text.lower().split())
            if not key or key in seen:
                continue
            seen.add(key)
            normalized.append(text)
            if len(normalized) >= limit:
                break
        return normalized

    @staticmethod
    def _extract_identifier_terms(
        text: str,
        *,
        limit: int = 8,
        structured_only: bool = False,
    ) -> List[str]:
        matches = re.findall(r"[A-Za-z_][A-Za-z0-9_./-]{1,63}", str(text or ""))
        candidates: List[str] = []
        for item in matches:
            cleaned = item.strip("`'\"()[]{}<>:;,.!?")
            if not cleaned:
                continue
            lowered = cleaned.lower()
            if lowered in _KNOWLEDGE_ANCHOR_IDENTIFIER_STOPWORDS:
                continue
            if lowered in _KNOWLEDGE_ANCHOR_ENGLISH_STOPWORDS:
                continue
            if structured_only and not any(token in cleaned for token in ("_", ".", "/", "-")):
                continue
            candidates.append(cleaned)
        return TaskProcessor._dedupe_anchor_terms(candidates, limit=limit)

    @staticmethod
    def _extract_topic_terms(text: str, *, limit: int = 4) -> List[str]:
        segments = re.split(
            r"[\s,.;:!?\uFF0C\u3002\uFF01\uFF1F\uFF1B\uFF1A\u3001\uFF08\uFF09()\[\]{}<>\u300A\u300B\u201C\u201D\"'`]+",
            str(text or ""),
        )
        candidates: List[str] = []
        for item in segments:
            term = TaskProcessor._normalize_topic_candidate(item)
            if not term:
                continue
            if not re.search(r"[\u4e00-\u9fff]", term):
                continue
            if len(term) < 2 or len(term) > 16:
                continue
            if term in _KNOWLEDGE_ANCHOR_TOPIC_STOPWORDS:
                continue
            if any(marker == term for marker in _KNOWLEDGE_ANCHOR_REFERENTIAL_MARKERS):
                continue
            candidates.append(term)
        return TaskProcessor._dedupe_anchor_terms(candidates, limit=limit)

    @staticmethod
    def _trim_topic_fillers(value: str, *, from_start: bool, fillers: tuple[str, ...]) -> str:
        text = str(value or "").strip()
        if not text:
            return ""
        changed = True
        while changed and text:
            changed = False
            for filler in fillers:
                token = str(filler or "").strip()
                if not token:
                    continue
                if from_start and text.startswith(token):
                    text = text[len(token):].strip()
                    changed = True
                    break
                if not from_start and text.endswith(token):
                    text = text[:-len(token)].strip()
                    changed = True
                    break
        return text

    @staticmethod
    def _normalize_topic_candidate(text: str) -> str:
        candidate = str(text or "").strip()
        if not candidate:
            return ""
        for marker in _KNOWLEDGE_ANCHOR_REFERENTIAL_MARKERS:
            candidate = candidate.replace(marker, " ")
        candidate = TaskProcessor._trim_topic_fillers(
            candidate,
            from_start=True,
            fillers=_KNOWLEDGE_ANCHOR_TOPIC_LEADING_FILLERS,
        )
        candidate = TaskProcessor._trim_topic_fillers(
            candidate,
            from_start=False,
            fillers=_KNOWLEDGE_ANCHOR_TOPIC_TRAILING_FILLERS,
        )
        candidate = re.sub(r"\s+", "", candidate)
        return candidate.strip("\uFF0C\u3002\uFF01\uFF1F\uFF1B\uFF1A\u3001,.;:!?()[]{}<>\"'`")

    @staticmethod
    def _extract_file_anchor_terms(file_names: List[str], *, limit: int = 6) -> List[str]:
        candidates: List[str] = []
        for file_name in normalize_text_list(file_names):
            normalized_path = file_name.replace("\\", "/")
            base_name = os.path.basename(normalized_path)
            stem, _ = os.path.splitext(base_name)
            parent_name = os.path.basename(os.path.dirname(normalized_path))
            for item in (base_name, stem, parent_name):
                text = str(item or "").strip()
                if text and text not in {".", ".."} and text.lower() not in _KNOWLEDGE_ANCHOR_IDENTIFIER_STOPWORDS:
                    candidates.append(text)
        return TaskProcessor._dedupe_anchor_terms(candidates, limit=limit)

    def _should_build_knowledge_anchors(
        self,
        query_text: str,
        context_block_ids: List[int],
        file_names: List[str],
    ) -> bool:
        query = str(query_text or "").strip()
        if not query:
            return False
        if not context_block_ids and not file_names:
            return False
        if any(marker in query for marker in _KNOWLEDGE_ANCHOR_REFERENTIAL_MARKERS):
            return True
        return len(query) <= 18

    def _build_knowledge_anchors(
        self,
        query_text: str,
        context_block_ids: List[int],
        file_names: List[str],
    ) -> Dict[str, Any]:
        normalized_files = normalize_text_list(file_names)[:5]
        if not self._should_build_knowledge_anchors(query_text, context_block_ids, normalized_files):
            return {}

        summaries = self.data_manager.get_multiple_summaries(context_block_ids) if context_block_ids else ""
        entities = self._dedupe_anchor_terms(
            self._extract_file_anchor_terms(normalized_files, limit=6)
            + self._extract_identifier_terms(query_text, limit=6, structured_only=True)
            + self._extract_identifier_terms(summaries, limit=6, structured_only=True),
            limit=4,
        )
        topics = self._extract_topic_terms(query_text, limit=3)
        must_terms = self._dedupe_anchor_terms(
            self._extract_identifier_terms(query_text, limit=4)
            + topics,
            limit=4,
        )
        time_scope = self._detect_time_scope_hint(query_text)

        anchors: Dict[str, Any] = {}
        if entities:
            anchors["entities"] = entities
        if topics:
            anchors["topics"] = topics
        if must_terms:
            anchors["must_terms"] = must_terms
        if time_scope:
            anchors["time_scope"] = time_scope
        if context_block_ids:
            anchors["ref_scope"] = "selected_blocks"
            anchors["block_ids"] = list(context_block_ids[:10])
        elif normalized_files:
            anchors["ref_scope"] = "current_files"
        else:
            anchors["ref_scope"] = "conversation"
        if normalized_files:
            anchors["file_names"] = normalized_files

        if not any(anchors.get(key) for key in ("entities", "topics", "must_terms", "time_scope")):
            return {}
        return anchors

    @staticmethod
    def _coalesce_text(*values: Any) -> str:
        for value in values:
            text = str(value or "").strip()
            if text:
                return text
        return ""

    @staticmethod
    def _merge_block_ids(
        primary: List[int],
        secondary: List[int],
        *,
        limit: int = 10,
    ) -> List[int]:
        merged: List[int] = []
        seen: set[int] = set()
        for item in list(primary or []) + list(secondary or []):
            try:
                block_id = int(item)
            except Exception:
                continue
            if block_id in seen:
                continue
            seen.add(block_id)
            merged.append(block_id)
            if len(merged) >= limit:
                break
        return merged

    def _rank_block_ids_by_query(
        self, query_text: str, candidate_ids: List[int], *, include_context_files: bool = True,
    ) -> List[int]:
        query = str(query_text or "").strip()
        if not candidate_ids:
            return []
        if not query:
            return list(candidate_ids)

        identifier_terms = self._dedupe_anchor_terms(
            self._extract_identifier_terms(query, limit=8)
            + (self._extract_file_anchor_terms(self._get_context_file_names(), limit=4) if include_context_files else []),
            limit=8,
        )
        topic_terms = self._extract_topic_terms(query, limit=6)
        referential = any(marker in query for marker in _KNOWLEDGE_ANCHOR_REFERENTIAL_MARKERS)
        query_lower = query.lower()
        # Chinese requests often wrap the useful noun in a verb phrase
        # ("使用学院模板", "参考之前方案"). Exact segment matching misses
        # those phrases, so add a conservative 3-character overlap signal.
        # Three characters avoids the noisy two-character matches common in
        # long conversational text.
        compact_han_query = "".join(re.findall(r"[\u4e00-\u9fff]", query))[:160]
        query_han_trigrams = {
            compact_han_query[index:index + 3]
            for index in range(max(0, len(compact_han_query) - 2))
        }
        scored = []

        for recency_rank, block_id in enumerate(candidate_ids):
            block = self.data_manager.get_block(block_id)
            if block is None:
                continue

            source = str(block.source or "")
            summary = str(block.summary or "")
            body_preview = self.data_manager.get_block_text(block_id, max_chars=1200)
            try:
                metadata_text = json.dumps(block.metadata or {}, ensure_ascii=False, default=str)
            except Exception:
                metadata_text = str(block.metadata or "")
            searchable_text = "\n".join(
                part
                for part in (source, str(block.type or ""), summary, metadata_text, body_preview)
                if part
            )
            lower_text = searchable_text.lower()
            source_lower = source.lower()
            summary_lower = summary.lower()
            lexical_score = 0

            for term in identifier_terms:
                lower_term = term.lower()
                if lower_term in source_lower:
                    lexical_score += 14
                elif lower_term in summary_lower:
                    lexical_score += 10
                elif lower_term in lower_text:
                    lexical_score += 6

            for term in topic_terms:
                if term in source:
                    lexical_score += 12
                elif term in summary:
                    lexical_score += 8
                elif term in searchable_text:
                    lexical_score += 5

            if query_lower and query_lower in lower_text:
                lexical_score += 10
            if query_han_trigrams:
                matched_trigrams = sum(1 for item in query_han_trigrams if item in searchable_text)
                if matched_trigrams:
                    lexical_score += min(12, 4 + matched_trigrams * 2)

            score = lexical_score
            if referential and lexical_score > 0:
                score += max(0, 4 - recency_rank)
            if score > 0:
                score += max(0, 3 - recency_rank)
                scored.append((score, recency_rank, block_id))

        if not scored:
            if referential:
                return list(candidate_ids[:2])
            return []

        scored.sort(key=lambda item: (-item[0], item[1], -item[2]))
        return [block_id for _, _, block_id in scored]

    def _select_relevant_block_ids(
        self,
        query_text: str,
        *,
        exclude_ids: Optional[List[int]] = None,
        limit: int = 4,
    ) -> List[int]:
        excluded = set(self._normalize_block_ids(exclude_ids or []))
        candidate_ids = [
            block_id
            for block_id in self.data_manager.get_selectable_ids()
            if block_id not in excluded
        ]
        ranked_ids = self._rank_block_ids_by_query(query_text, candidate_ids)
        return ranked_ids[: max(0, int(limit))]

    def _resolve_module_block_ids(self, tool_name: str, query_text: str) -> List[int]:
        if _MODULE_BLOCK_CONSUMPTION.get(tool_name, "none") == "none":
            return []
        current_ids = self._get_context_block_ids()
        if tool_name == "final_answer":
            turn = getattr(self, "_context_turn_seq", 0)
            current_results = []
            for block_id in current_ids:
                block = self.data_manager.get_block(block_id)
                metadata = block.metadata if block and isinstance(block.metadata, dict) else {}
                if (
                    turn
                    and int(metadata.get("created_turn_seq") or 0) == turn
                    and bool(metadata.get("result_block"))
                ):
                    current_results.append(block_id)

            # ``check`` may open a child chunk rather than its top-level block.
            # Keep that exact opened chunk, unless its parent is already present
            # as a current-turn result and would duplicate the same body.
            result_top_ids = {
                int((self.data_manager.get_block(bid).parent_id or bid))
                for bid in current_results
                if self.data_manager.get_block(bid)
            }
            opened = []
            for block_id in self._checked_context_block_ids:
                block = self.data_manager.get_block(block_id)
                if block is None or int(block.parent_id or block.id) in result_top_ids:
                    continue
                if block_id not in opened:
                    opened.append(block_id)

            fixed_ids = self._merge_block_ids(current_results, opened, limit=16)
            fixed_top_ids = {
                int((self.data_manager.get_block(bid).parent_id or bid))
                for bid in fixed_ids
                if self.data_manager.get_block(bid)
            }
            matched = self._select_relevant_block_ids(
                query_text,
                exclude_ids=list(fixed_top_ids),
                limit=min(5, max(0, 16 - len(fixed_ids))),
            )
            return self._merge_block_ids(fixed_ids, matched, limit=16)
        if tool_name in {
            "memory_search",
            "memory_timeline",
            "check",
        }:
            return current_ids
        if tool_name == "delegate_agent":
            from server.app.core_tool.core.role_builder_tool import ROLE_DESIGN_SOURCE

            supplement_limit = 4 if not current_ids else 2
            supplemental_ids = self._select_relevant_block_ids(
                query_text,
                exclude_ids=current_ids,
                limit=supplement_limit,
            )
            return [
                bid for bid in self._merge_block_ids(current_ids, supplemental_ids, limit=10)
                if self.data_manager.get_block(bid).source not in {ROLE_DESIGN_SOURCE, "session_memory", "chat_history"}
            ]
        return current_ids

    @staticmethod
    def _resolve_task_query(task_plan: Dict[str, Any], user_input: str) -> str:
        return TaskProcessor._coalesce_text(
            task_plan.get("query"),
            user_input,
        )

    @staticmethod
    def _normalize_visible_task_package(value: Any, *, fallback_query: str = "", goal: str = "") -> Dict[str, Any]:
        return normalize_confirmed_task_package(
            value,
            fallback_query=fallback_query,
            goal=goal,
        )

    @staticmethod
    def _infer_topic_news_date(query_text: str) -> str:
        text = str(query_text or "").strip().lower()
        if not text:
            return ""
        today = datetime.now().date()
        if any(marker in text for marker in ("\u4eca\u5929", "\u4eca\u65e5", "today")):
            return today.isoformat()
        if any(marker in text for marker in ("\u6628\u5929", "\u6628\u65e5", "yesterday")):
            return (today - timedelta(days=1)).isoformat()
        match = re.search(r"(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})", text)
        if not match:
            return ""
        try:
            return datetime(
                int(match.group(1)),
                int(match.group(2)),
                int(match.group(3)),
            ).date().isoformat()
        except Exception:
            return ""

    @staticmethod
    def _profile_name_stems(name: str) -> List[str]:
        text = str(name or "").strip()
        if not text:
            return []
        stems = [text]
        stripped = text
        for suffix in ("日报", "专题", "关注组", "关注目标组", "资料", " Daily", " daily", "Daily", "Report", "report"):
            if stripped.lower().endswith(suffix.lower()):
                stripped = stripped[: -len(suffix)].strip(" -_/")
        if stripped and stripped not in stems:
            stems.append(stripped)
        compact = "".join(stripped.split())
        if compact and compact not in stems:
            stems.append(compact)
        return stems

    @staticmethod
    def _infer_topic_news_filters(query_text: str) -> Dict[str, str]:
        filters = {"profile_id": "", "entity": ""}
        text = str(query_text or "").strip()
        if not text:
            return filters
        lowered = text.lower()
        compact_query = "".join(lowered.split())
        try:
            from server.app.extend_util.source_hub.plugins.topic_news import topic_profile_store

            topic_profile_store.ensure_defaults()
            best_score = 0
            best_profile_id = ""
            for profile in topic_profile_store.list_profiles():
                profile_id = str(profile.profile_id or "").strip()
                profile_name = str(profile.name or "").strip()
                score = 0
                if profile_id and profile_id.lower() in lowered:
                    score += 20
                if profile_name and profile_name.lower() in lowered:
                    score += 20
                for stem in TaskProcessor._profile_name_stems(profile_name):
                    stem_text = str(stem or "").strip()
                    if len(stem_text) < 2:
                        continue
                    if stem_text.lower() in lowered or "".join(stem_text.lower().split()) in compact_query:
                        score += 16
                        break
                # Directions may now own the visible topic terms.  Keep the
                # profile ID as the material/KB boundary, but match all of
                # those terms so existing topic materials are still found.
                for term in profile.monitoring_terms():
                    term_text = str(term or "").strip()
                    term_lower = term_text.lower()
                    term_compact = "".join(term_lower.split())
                    if term_text and (
                        term_lower in lowered
                        or (term_compact and term_compact in compact_query)
                    ):
                        # A single meaningful profile phrase (for example
                        # "AI 行业") is enough to select its collection
                        # boundary; short generic tokens still need a second hit.
                        score += 8 if len(term_compact) >= 4 else 4
                for raw_entity in profile.entities or []:
                    names: List[str] = []
                    if isinstance(raw_entity, dict):
                        canonical = str(raw_entity.get("name") or raw_entity.get("canonical_name") or "").strip()
                        if canonical:
                            names.append(canonical)
                        names.extend([str(alias or "").strip() for alias in raw_entity.get("aliases") or []])
                    else:
                        names.append(str(raw_entity or "").strip())
                    for name in names:
                        if name and name.lower() in lowered:
                            score += 8
                            if not filters["entity"]:
                                filters["entity"] = name
                if score > best_score:
                    best_score = score
                    best_profile_id = profile_id
            if best_score >= 8:
                filters["profile_id"] = best_profile_id
        except Exception:
            return filters
        return filters

    def _build_internal_params(self, task_plan: Dict[str, Any], user_input: str) -> Dict[str, Any]:
        tool_name = str(task_plan.get("tool") or "").strip()
        query = self._resolve_task_query(task_plan, user_input)

        if tool_name == "check":
            requested_ids = self._normalize_block_ids(
                task_plan.get("block_ids") or []
            )
            return {
                "query": query,
                "block_ids": requested_ids,
                "max_chars": 6000,
            }
        if tool_name == "memory_search":
            return {"query": query}
        if tool_name == "memory_timeline":
            return {
                "query": query,
                "range": str(task_plan.get("range") or "").strip(),
            }
        if tool_name == "session_memory":
            return {
                "operation": str(task_plan.get("operation") or "read").strip().lower(),
                "file_ref": str(task_plan.get("file_ref") or "").strip(),
                "text": str(task_plan.get("text") or ""),
            }
        if tool_name == "schedule":
            from server.app.core_tool.core.schedule_tool import infer_kind

            explicit_kind = str(task_plan.get("kind") or "").strip()
            params = {"query": query, "kind": infer_kind(explicit_kind, query)}
            if task_plan.get("operation") == "read":
                params["operation"] = "read"
            return params
        if tool_name == "role_builder":
            role_spec = task_plan.get("role_spec")
            if not isinstance(role_spec, dict):
                role_spec = {}
            operation = str(
                task_plan.get("operation")
                or "begin"
            ).strip().lower()
            return {
                "operation": operation,
                "role_spec": role_spec,
            }
        if tool_name == "delegate_agent":
            operation = str(
                task_plan.get("operation")
                or "execute"
            ).strip().lower()
            package_id = str(task_plan.get("package_id") or "").strip()
            # Both envelope keys are accepted: the model writes ``package``; older
            # call sites and task_input meta still use ``confirmed_task_package``.
            raw_package = task_plan.get("package") or task_plan.get("confirmed_task_package")
            context_files = normalize_text_list(self._get_context_file_names())
            confirmed_package = (
                {}
                if package_id and operation == "execute"
                else merge_confirmed_task_package(
                    raw_package,
                    fallback_query=query,
                    goal="",
                    extra_file_names=context_files,
                )
            )
            if operation == "audit":
                audit_params = {"query": query, "operation": "audit"}
                if package_id:
                    audit_params["package_id"] = package_id
                return audit_params
            if operation == "consult":
                consult_context = task_plan.get("consult_context")
                normalized_consult_context = (
                    normalize_confirmed_task_package(
                        consult_context,
                        fallback_query=query,
                    )
                    if isinstance(consult_context, dict) and consult_context
                    else {}
                )
                consult_params = {
                    "query": query,
                    "operation": "consult",
                    "consult_context": normalized_consult_context,
                }
                consult_kind = str(task_plan.get("consult_kind") or "plan").strip().lower()
                if consult_kind not in {"plan", "capability"}:
                    consult_kind = "plan"
                consult_params["consult_kind"] = consult_kind
                agent = str(task_plan.get("agent") or "").strip()
                if agent:
                    consult_params["agent"] = agent
                else:
                    # No named agent: the scheduler fans the brief out to the
                    # schedulable CLIs (bidding) instead of picking one silently.
                    consult_params["bid"] = True
                return consult_params
            params = {"query": query, "operation": "execute"}
            agent = str(task_plan.get("agent") or "").strip()
            if agent:
                # The supervisor names an agent, never a session.
                params["agent"] = agent
            # A bare toolkit call is a direct file operation, not a task
            # package.  Preserve that fact through the scheduler boundary;
            # otherwise merge_confirmed_task_package would synthesize generic
            # requirements and turn it back into a package.
            if agent == "toolkit" and not package_id and not raw_package:
                params["toolkit_direct"] = True
            if package_id:
                # A continuation sends only package_id; a package body would be
                # ignored by the store, so drop it instead of carrying dead weight.
                params["package_id"] = package_id
            else:
                params["package"] = confirmed_package
            return params
        return {}

    @staticmethod
    def _looks_like_external_research_request(text: Any) -> bool:
        """Detect a request that must be executed, not answered from memory.

        The supervisor has no search tool by design.  Small models still try to
        answer paper/news requests from parametric memory; this catches that
        specific collapse before it reaches final_answer.
        """
        value = str(text or "").strip().lower()
        if not value:
            return False
        if any(token in value for token in (
            "不用联网", "不要联网", "不用检索", "不要检索", "别查", "不用找",
        )):
            return False
        research_terms = (
            "论文", "文献", "arxiv", "doi", "paper", "literature",
            "survey", "综述", "组会",
        )
        search_terms = (
            "找", "查", "搜", "检索", "收集", "列出", "给我", "推荐",
            "整理", "调研", "find", "search", "look up", "collect",
        )
        return (
            any(token in value for token in research_terms)
            and any(token in value for token in search_terms)
        )

    def _force_research_delegation(
        self,
        task_plan: Dict[str, Any],
        user_input: str,
    ) -> Dict[str, Any]:
        """Force external research into a real CLI execution package.

        This is intentionally a code-level guard, not only a prompt rule: small
        router models otherwise answer paper requests from parametric memory or
        send them to the one-shot toolkit file searcher.
        """
        plan = dict(task_plan or {})
        if not self._looks_like_external_research_request(user_input):
            return plan
        tool = str(plan.get("tool") or "").strip()
        if tool not in {"final_answer", "delegate_agent"}:
            return plan
        if tool == "final_answer":
            if self._normalize_response_state(plan.get("response_state")) == "needs_user_input":
                return plan
            if any(
                str(item.get("tool") or "") == "delegate_agent"
                and bool(item.get("success"))
                for item in self.think_pool
            ):
                return plan
        plan_params = plan.get("params") if isinstance(plan.get("params"), dict) else {}
        operation = str(plan.get("operation") or plan_params.get("operation") or "execute").strip().lower()
        if tool == "delegate_agent" and operation != "execute":
            return plan

        query = str(user_input or "").strip() or str(plan.get("query") or "").strip()
        package = plan.get("package") if isinstance(plan.get("package"), dict) else {}
        package = dict(package)
        package.setdefault("title", "外部资料检索")
        package.setdefault("functional_scope", "外部论文/资料检索与核验")
        package.setdefault("user_goal", query)
        if not package.get("requirements"):
            package["requirements"] = [query]
        if not package.get("deliverables"):
            package["deliverables"] = ["可核对的资料清单（标题、作者、年份、链接/DOI）"]
        if not package.get("success_criteria"):
            package["success_criteria"] = ["每条资料有真实可打开的链接或 DOI", "查不到的条目标注找不到"]
        package.setdefault("constraints", ["不要编造论文、作者、DOI 或链接"])
        package.setdefault("materials", [])
        package["open_questions"] = []

        forced = {
            "tool": "delegate_agent",
            "operation": "execute",
            "query": query,
            "package": package,
            "think": "外部资料检索必须交给 CLI 执行；主管不凭记忆列论文。",
        }
        if str(plan.get("agent") or "").strip().lower() == "toolkit":
            forced.pop("agent", None)
        elif plan.get("agent"):
            forced["agent"] = plan.get("agent")
        return forced

    def _prepare_task_plan_for_execution(
        self,
        task_plan: Dict[str, Any],
        user_input: str,
        *,
        apply_guardrails: bool = True,
    ) -> Dict[str, Any]:
        raw = dict(task_plan or {})
        raw = self._force_research_delegation(raw, user_input)
        # Deterministic seatbelt on the raw envelope, before the field whitelist:
        # it may only correct unsafe preconditions, never re-route semantics.
        guardrail_note = ""
        if apply_guardrails:
            raw = self._apply_route_guardrails_v2(raw, user_input)
            guardrail_note = str(raw.get("guardrail_note") or "").strip()
        tool_name = str(raw.get("tool") or "").strip()
        allowed_fields = _MODEL_TOOL_FIELDS.get(tool_name, frozenset({"tool"}))
        prepared = {key: raw.get(key) for key in allowed_fields if key in raw}
        prepared["tool"] = tool_name
        if guardrail_note:
            # Observability only: not a model-writable field.
            prepared["guardrail_note"] = guardrail_note
        if tool_name == "final_answer":
            prepared["response_state"] = self._normalize_response_state(
                prepared.get("response_state")
            )
        else:
            prepared.pop("response_state", None)
        params = self._build_internal_params(prepared, user_input)
        prepared["params"] = params

        # Architectural preflight: unresolved questions must never be handed to
        # an executor. Turn them into one consolidated supervisor question before
        # any partial work can start.
        if tool_name == "delegate_agent":
            package = params.get("package")
            package = package if isinstance(package, dict) else {}
            open_questions = normalize_text_list(package.get("open_questions"))
            if open_questions:
                question_text = "\n".join(
                    f"{index}. {question}"
                    for index, question in enumerate(open_questions, 1)
                )
                return {
                    "tool": "final_answer",
                    "content": f"开始执行前还需要你确认以下信息：\n{question_text}",
                    "response_state": "needs_user_input",
                    "params": {},
                }

        # Root projections are display/observability only; ``params`` stays the
        # single source of truth for handlers. The field whitelist already makes
        # any legacy key (mode/target/reason/...) impossible to reach this point.
        if tool_name in {"role_builder", "delegate_agent"}:
            prepared["operation"] = str(params.get("operation") or "").strip()
        if tool_name == "schedule":
            prepared["kind"] = str(params.get("kind") or "").strip()
            if params.get("operation") == "read":
                prepared["operation"] = "read"

        return prepared

    @staticmethod
    def _fallback_direct_reply_plan(response: str) -> Dict[str, Any]:
        return {
            "tool": "",
            "params": {},
            "direct_reply": str(response or "").strip(),
        }

    @staticmethod
    def _build_agent_response(
        *,
        success: bool,
        message: str,
        steps: Optional[List[Dict[str, Any]]] = None,
        source: str = "",
        result: Any = None,
        response_state: str = "",
    ) -> Dict[str, Any]:
        result_payload = result or {}
        normalized_state = TaskProcessor._normalize_response_state(
            response_state,
            default="",
        )
        if normalized_state and isinstance(result_payload, dict):
            result_payload = dict(result_payload)
            result_payload.setdefault("response_state", normalized_state)
        payload: Dict[str, Any] = {
            "success": bool(success),
            "message": message or "",
            "steps": steps or [],
            "source": source or "",
            "result": result_payload,
        }
        if normalized_state:
            payload["response_state"] = normalized_state
        return payload

    @staticmethod
    def _truncate_text(value: Any, limit: int = 300) -> str:
        if value is None:
            return ""
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
        if len(text) <= limit:
            return text
        return text[:limit] + "..."

    @staticmethod
    def _coerce_int(value: Any, *, default: int, minimum: int, maximum: int) -> int:
        try:
            number = int(value)
        except Exception:
            number = default
        return max(minimum, min(maximum, number))

    @staticmethod
    def _coerce_bool(value: Any, *, default: bool) -> bool:
        if isinstance(value, bool):
            return value
        if value is None or value == "":
            return default
        text = str(value).strip().lower()
        if text in {"1", "true", "yes", "on", "\u662f", "\u5f00"}:
            return True
        if text in {"0", "false", "no", "off", "\u5426", "\u5173"}:
            return False
        return default

    @staticmethod
    def _normalize_response_state(value: Any, *, default: str = "completed") -> str:
        normalized = str(value or "").strip().lower()
        if normalized in {"completed", "needs_user_input", "failed"}:
            return normalized
        return default

    @staticmethod
    def _collapse_whitespace(value: Any) -> str:
        return re.sub(r"\s+", " ", str(value or "")).strip()

    @classmethod
    def _summarize_progress_text(cls, value: Any, *, limit: int = 120) -> str:
        text = cls._collapse_whitespace(value)
        if not text:
            return ""
        return cls._truncate_text(text, limit=limit)

    @classmethod
    def _build_think_progress_content(cls, step: int, tool_label: str, think_content: str) -> str:
        prefix = f"\u6b65\u9aa4 {step}"
        if tool_label:
            prefix += f" · {tool_label}"
        snippet = cls._summarize_progress_text(think_content, limit=120)
        return f"{prefix}\uff1a{snippet}" if snippet else prefix
    @staticmethod
    def _is_generic_final_text(text: str) -> bool:
        normalized = (text or "").strip().lower()
        if not normalized:
            return True
        generic_texts = {
            "final_answer",
            "task completed",
            "task complete",
            "completed",
            "finish",
            "done",
        }
        return normalized in generic_texts

    def _normalize_tool_history_entries(
        self,
        tool_name: str,
        history: List[Any],
        *,
        limit: int = 8,
    ) -> List[Dict[str, Any]]:
        entries: List[Dict[str, Any]] = []
        for idx, item in enumerate(history[:limit], start=1):
            if isinstance(item, dict):
                title_parts: List[str] = []
                for key in ("action", "operation", "script", "language", "stage"):
                    value = item.get(key)
                    if value:
                        title_parts.append(str(value))
                title = " ".join(title_parts).strip() or "step"

                detail_parts: List[str] = []
                for key in (
                    "query",
                    "source",
                    "results_count",
                    "pages_count",
                    "sources_count",
                    "data_block_ids",
                    "think",
                    "output",
                    "params",
                    "result",
                    "error",
                    "message",
                ):
                    if key in item and item.get(key) not in (None, ""):
                        detail_parts.append(f"{key}: {self._truncate_text(item.get(key))}")
                detail = " | ".join(detail_parts).strip()
                entries.append({
                    "index": idx,
                    "title": f"{idx}. {title}",
                    "detail": detail,
                })
            else:
                entries.append({
                    "index": idx,
                    "title": f"{idx}. step",
                    "detail": self._truncate_text(item),
                })
        return entries

    def _extract_tool_history(self, tool_name: str, result: Dict[str, Any]) -> List[Dict[str, Any]]:
        if not isinstance(result, dict):
            return []

        raw = result.get("result") if isinstance(result.get("result"), dict) else result
        history = None
        if isinstance(raw, dict):
            history = raw.get("execution_history") or raw.get("steps")
        if not history and isinstance(result, dict):
            history = result.get("execution_history") or result.get("steps")
        if not isinstance(history, list) or not history:
            return []
        return self._normalize_tool_history_entries(tool_name, history)

    def _append_result_blocks_to_context(self, result: Dict[str, Any]) -> None:
        if not isinstance(result, dict):
            return
        task_out = extract_task_out(result)
        if task_out is not None:
            if task_out.next_context.append_block_ids:
                self._set_context_block_ids(task_out.next_context.append_block_ids, append=True)
                self._touch_context_blocks(task_out.next_context.append_block_ids)
                if task_out.source == "knowledge_agent":
                    self._open_result_blocks(task_out.next_context.append_block_ids)
            if task_out.next_context.append_file_names:
                self._set_context_file_names(task_out.next_context.append_file_names, append=True)
            return

        payload = result.get("result") if isinstance(result.get("result"), dict) else {}
        block_ids = payload.get("data_block_ids")
        file_names = payload.get("file_names") or []
        ids: List[int] = []
        if block_ids:
            ids.extend(self._normalize_block_ids(block_ids))
        operation = str(payload.get("operation") or "").strip().lower()
        result_package_id = str(
            result.get("package_id") or payload.get("package_id") or ""
        ).strip()
        result_ids = []
        for block_id in ids:
            block = self.data_manager.get_block(block_id)
            metadata = block.metadata if block is not None and isinstance(block.metadata, dict) else {}
            legacy_consult = (
                operation == "consult"
                and block is not None
                and str(getattr(block, "type", "") or "").strip() == "consultation"
            )
            if metadata.get("result_block") or legacy_consult:
                result_ids.append(block_id)
        if result_ids:
            # Module results share one recency chain. New results are visible in
            # full immediately; only a consultation is pinned for this turn.
            supporting_ids = [block_id for block_id in ids if block_id not in result_ids]
            if supporting_ids:
                self._set_context_block_ids(supporting_ids, append=True)
                self._touch_context_blocks(supporting_ids)
            self._set_context_block_ids(result_ids, append=True)
            checked = [
                bid
                for bid in (getattr(self, "_checked_context_block_ids", []) or [])
                if bid not in result_ids
            ]
            self._checked_context_block_ids = result_ids + checked
            self._touch_context_blocks(
                result_ids,
                module="delegate_agent",
                operation=operation,
                result_block=True,
                pin=operation == "consult",
                package_id=result_package_id,
            )
            if file_names:
                self._set_context_file_names(file_names, append=True)
            return
        if ids:
            self._set_context_block_ids(ids, append=True)
            self._touch_context_blocks(ids)
            if result.get("source") in {"memory_search", "memory_timeline", "session_memory"}:
                self._open_result_blocks(ids)
        if file_names:
            self._set_context_file_names(file_names, append=True)

    def _open_result_blocks(self, ids: List[int]) -> None:
        checked = getattr(self, "_checked_context_block_ids", []) or []
        self._checked_context_block_ids = self._merge_block_ids(ids, checked, limit=32)

    @staticmethod
    def _normalize_memory_reference_items(items: object) -> List[Dict[str, Any]]:
        refs: List[Dict[str, Any]] = []
        seen = set()
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict) or str(item.get("source_layer") or "") != "semantic":
                continue
            structured = item.get("structured_data") if isinstance(item.get("structured_data"), dict) else {}
            try:
                doc_id = int(structured.get("id") or item.get("id"))
            except (TypeError, ValueError):
                continue
            memory_id = str(structured.get("memory_id") or "").strip()
            key = memory_id or str(doc_id)
            if key in seen:
                continue
            seen.add(key)
            try:
                score = float(item.get("score") or structured.get("score") or 0.0)
            except (TypeError, ValueError):
                score = 0.0
            refs.append(
                {
                    "id": doc_id,
                    "memory_id": memory_id,
                    "text": str(item.get("text") or structured.get("text") or "").strip()[:500],
                    "subject": str(structured.get("subject") or "").strip()[:160],
                    "predicate": str(structured.get("predicate") or "").strip()[:160],
                    "value": str(structured.get("value") or "").strip()[:500],
                    "fact_type": str(structured.get("fact_type") or item.get("item_type") or "fact").strip().lower()[:40],
                    "status": str(structured.get("status") or structured.get("state") or "proposed").strip().lower()[:40],
                    "memory_role": str(structured.get("memory_role") or "").strip().lower()[:80],
                    "memory_domain": str(structured.get("memory_domain") or "").strip().lower()[:40],
                    "revision": int(structured.get("revision") or 1),
                    "score": score,
                }
            )
        return refs

    @staticmethod
    def _merge_memory_refs(*groups: object) -> List[Dict[str, Any]]:
        merged: List[Dict[str, Any]] = []
        seen = set()
        for group in groups:
            for ref in group if isinstance(group, list) else []:
                if not isinstance(ref, dict):
                    continue
                key = str(ref.get("memory_id") or ref.get("id") or "").strip()
                if not key or key in seen:
                    continue
                seen.add(key)
                merged.append(dict(ref))
        return merged

    def _capture_memory_refs_from_result(self, tool_name: str, result: Dict[str, Any]) -> None:
        if tool_name not in {"memory_search", "memory_timeline"} or not isinstance(result, dict):
            return
        payload = result.get("result") if isinstance(result.get("result"), dict) else result
        refs = self._normalize_memory_reference_items(payload.get("retrieved_items"))
        if not refs:
            return
        source_block_ids = (
            payload.get("source_block_ids")
            if isinstance(payload.get("source_block_ids"), dict)
            else {}
        )
        block_ids = self._normalize_block_ids(
            list(source_block_ids.get("memory") or payload.get("data_block_ids") or [])
        )
        task_out = extract_task_out(result)
        if task_out is not None:
            block_ids = self._normalize_block_ids(
                block_ids
                + list(task_out.next_context.append_block_ids)
                + list(task_out.lineage.produced_block_ids)
            )
        for block_id in block_ids:
            self._memory_refs_by_block_id[block_id] = [dict(item) for item in refs]

    @staticmethod
    def _memory_snapshots_from_block(block: object) -> List[Dict[str, Any]]:
        metadata = getattr(block, "metadata", {})
        if isinstance(metadata, dict):
            snapshots = metadata.get("_memory_fact_snapshots")
            if isinstance(snapshots, list) and snapshots:
                return [dict(item) for item in snapshots if isinstance(item, dict)]
        data = getattr(block, "data", None)
        if not isinstance(data, dict):
            return []
        snapshots = data.get("retrieved_memory_snapshots")
        if isinstance(snapshots, list) and snapshots:
            return [dict(item) for item in snapshots if isinstance(item, dict)]
        fallback: List[Dict[str, Any]] = []
        for item in data.get("retrieved_items") or []:
            if not isinstance(item, dict) or str(item.get("source_layer") or "") != "semantic":
                continue
            row = item.get("structured_data")
            if not isinstance(row, dict):
                continue
            try:
                fact_id = int(row.get("id"))
            except (TypeError, ValueError):
                continue
            fallback.append({
                "fact_id": fact_id,
                "memory_id": str(row.get("memory_id") or ""),
                "revision": int(row.get("revision") or 1),
                "text": str(row.get("text") or "").strip(),
                "status": str(row.get("status") or row.get("state") or "").strip().lower(),
            })
        return fallback

    def _refresh_memory_block_corrections(self) -> int:
        """Reconcile restored memory blocks against the current fact truth."""
        try:
            from server.app.core_tool.core.tinydb_util import db_manager
        except Exception:
            return 0
        changed_blocks = 0
        inactive_states = {"ignored", "expired", "resolved"}
        for block in self.data_manager.get_all_blocks():
            snapshots = self._memory_snapshots_from_block(block)
            if not snapshots:
                continue
            corrections: List[Dict[str, Any]] = []
            for snapshot in snapshots:
                try:
                    fact_id = int(snapshot.get("fact_id") or snapshot.get("id"))
                except (TypeError, ValueError):
                    continue
                stored = db_manager.memory_facts.get(doc_id=fact_id)
                if not stored:
                    corrections.append({
                        "fact_id": fact_id,
                        "previous_revision": snapshot.get("revision") or 1,
                        "current_revision": None,
                        "previous_text": snapshot.get("text") or "",
                        "current_text": "",
                        "state": "removed",
                    })
                    continue
                current = db_manager._project_semantic_fact_row(stored, doc_id=fact_id)
                previous_text = str(snapshot.get("text") or "").strip()
                current_text = str(current.get("text") or "").strip()
                previous_status = str(snapshot.get("status") or "").strip().lower()
                current_status = str(current.get("status") or current.get("state") or "").strip().lower()
                if previous_text == current_text and (
                    previous_status == current_status or current_status not in inactive_states
                ):
                    continue
                corrections.append({
                    "fact_id": fact_id,
                    "previous_revision": snapshot.get("revision") or 1,
                    "current_revision": current.get("revision") or 1,
                    "previous_text": previous_text,
                    "current_text": current_text,
                    "state": current_status if current_status in inactive_states else "updated",
                })
            before = bool((getattr(block, "metadata", {}) or {}).get("_memory_corrections"))
            self.data_manager.set_memory_corrections(block.id, corrections)
            if corrections or before:
                changed_blocks += 1
        return changed_blocks

    def _memory_refs_for_final_result(self, result: Dict[str, Any]) -> List[Dict[str, Any]]:
        if not isinstance(result, dict):
            return self._merge_memory_refs(getattr(self, "_implicit_memory_refs", []))
        payload = result.get("result") if isinstance(result.get("result"), dict) else result
        block_ids = self._normalize_block_ids(payload.get("data_block_ids") or [])
        refs: List[Dict[str, Any]] = []
        seen = set()
        for block_id in block_ids:
            for ref in self._memory_refs_by_block_id.get(block_id, []):
                key = str(ref.get("memory_id") or ref.get("id") or "").strip()
                if not key or key in seen:
                    continue
                seen.add(key)
                refs.append(dict(ref))
        return self._merge_memory_refs(getattr(self, "_implicit_memory_refs", []), refs)

    def _reinforce_used_memory_refs(self) -> None:
        """Strengthen facts exposed through blocks selected for the final answer."""
        if getattr(self, "_memory_refs_reinforced", False):
            return
        self._memory_refs_reinforced = True
        refs = [
            ref
            for ref in (getattr(self, "_current_turn_memory_refs", []) or [])
            if isinstance(ref, dict)
        ]
        if not refs:
            return
        try:
            from server.app.core_tool.core.tinydb_util import db_manager

            db_manager.reinforce_memory_facts(refs)
        except Exception:
            logging.debug("memory ref reinforcement failed", exc_info=True)

    def _build_task_input(
        self,
        *,
        route: str,
        query: str,
        goal: str = "",
        source_block_ids: Optional[List[int]] = None,
        extra_file_names: Optional[List[str]] = None,
        module_args: Optional[Dict[str, Any]] = None,
        capability: Optional[Dict[str, Any]] = None,
        constraints: Optional[Dict[str, Any]] = None,
        runtime_context: Optional[Dict[str, Any]] = None,
        include_context_files: bool = True,
        block_consumption: str = "",
        include_recent_history: bool = False,
        confirmed_task_package: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        self._refresh_memory_block_corrections()
        consumption_mode = str(
            block_consumption or _MODULE_BLOCK_CONSUMPTION.get(route, "none")
        ).strip().lower()
        block_ids = (
            []
            if consumption_mode == "none"
            else self._normalize_block_ids(source_block_ids or [])
        )
        file_names: List[str] = []
        if include_context_files:
            file_names.extend(self._get_context_file_names())
        if extra_file_names:
            file_names.extend(normalize_text_list(extra_file_names))
        meta: Dict[str, Any] = {"route": route}
        normalized_package: Dict[str, Any] = {}
        if isinstance(confirmed_task_package, dict) and confirmed_task_package:
            normalized_package = self._normalize_visible_task_package(
                confirmed_task_package,
                fallback_query=query,
                goal=goal,
            )
            meta["confirmed_task_package"] = normalized_package

        task_input = build_task_in(
            route=route,
            query=query,
            goal=goal,
            data_manager=self.data_manager,
            source_block_ids=block_ids,
            file_names=file_names,
            module_args=module_args,
            capability=capability,
            constraints=constraints,
            runtime_context=runtime_context,
            meta=meta,
            max_item_chars=12000 if consumption_mode == "material" else 1600,
            block_consumption=consumption_mode,
        )
        task_input_dict = task_input.to_dict()
        if route not in {"memory_search", "memory_timeline"}:
            scout_text = render_task_context_scout(getattr(self, "_context_scout", {}))
            if scout_text:
                context_payload = task_input_dict.setdefault("context", {})
                items_payload = context_payload.get("items")
                if not isinstance(items_payload, list):
                    items_payload = []
                    context_payload["items"] = items_payload
                items_payload.insert(0, {
                    "id": "context_scout:constraints",
                    "kind": "scoped_context_guardrails",
                    "title": "全局工作约束与当前项目护栏",
                    "summary": "任务包约束和本轮用户要求优先；历史任务经验只作为参考。",
                    "content": scout_text,
                    "source": "context_scout",
                    "delivery": "full",
                    "priority": 998,
                    "meta": {"bounded": True, "memory_refs_used": False},
                })
        if normalized_package:
            context_payload = task_input_dict.setdefault("context", {})
            items_payload = context_payload.get("items")
            if not isinstance(items_payload, list):
                items_payload = []
                context_payload["items"] = items_payload
            items_payload.insert(0, {
                "id": "confirmed_task_package",
                "kind": "confirmed_task_package",
                "title": "已确认任务包",
                "summary": str(normalized_package.get("user_goal") or query or "").strip(),
                "content": json.dumps(normalized_package, ensure_ascii=False, indent=2),
                "source": "task_processor",
                "delivery": "full",
                "priority": 1000,
                "meta": {"confirmed": True},
            })
        if include_recent_history:
            history_item = self._build_recent_history_context_item()
            if history_item:
                context_payload = task_input_dict.setdefault("context", {})
                items_payload = context_payload.get("items")
                if not isinstance(items_payload, list):
                    items_payload = []
                    context_payload["items"] = items_payload
                items_payload.append(history_item)
        return task_input_dict

    def _build_recent_history_context_item(
        self,
        *,
        max_turns: int = 4,
        max_chars: int = 2000,
    ) -> Optional[Dict[str, Any]]:
        history_text = self._get_history_manager_text(
            max_turns=max_turns,
            max_chars=max_chars,
            session_id=self.current_session_id or None,
            conversation_id=self.current_conversation_id or None,
        )
        if not history_text:
            return None
        return {
            "id": "conversation_history:recent",
            "kind": "conversation_history",
            "title": "Recent conversation history",
            "summary": "Recent user requests and assistant final answers for reference resolution.",
            "content": history_text,
            "source": "history_manager",
            "delivery": "full",
            "priority": 999,
            "meta": {
                "max_turns": max_turns,
                "max_chars": max_chars,
            },
        }

    def _render_available_agents(self, *, limit: int = 8, task_text: str = "") -> str:
        """Model-visible agent roster; ``delegate_agent.agent`` must come from it."""
        try:
            from server.app.core_tool.capability_registry import capability_registry_service
            from server.app.core_tool.delegate_agent.config import (
                DelegateAgentConfigStore,
                schedulable_provider_configs,
            )
            from server.app.core_tool.delegate_agent.external import enabled_provider_names
            from server.app.core_tool.delegate_agent.cli_install import apply_configured_binaries, detect_cli_installs
            from server.app.core_tool.delegate_agent.agent_threads import (
                MAX_CONCURRENT_CLI_PER_PROVIDER,
                conversation_agent_store,
            )

            providers = schedulable_provider_configs(DelegateAgentConfigStore().load() or {})
            enabled = {str(name).strip().lower() for name in enabled_provider_names(providers)}
            installs = apply_configured_binaries(detect_cli_installs(), providers)
            brief = capability_registry_service.selection_brief(
                kinds=["cli_agent", "toolkit_runtime"],
                include_draft=False,
                max_items=limit * 2,
            )
            items = brief.get("items") if isinstance(brief, dict) else None
            conversation_id = str(self.current_conversation_id or "").strip()
            threads = (
                conversation_agent_store.list_scheduled_agents(
                    conversation_id,
                    include_internal=True,
                )
                if conversation_id
                else []
            )
        except Exception:
            return ""
        occupancy: Dict[str, Dict[str, int]] = {}
        for thread in threads if isinstance(threads, list) else []:
            if not isinstance(thread, dict):
                continue
            provider = str(thread.get("provider_name") or "").strip().lower()
            if not provider:
                continue
            stats = occupancy.setdefault(provider, {"running": 0})
            if str(thread.get("status") or "").strip().lower() in {"running", "starting"}:
                stats["running"] += 1
        lines: List[str] = []
        try:
            from server.app.core_tool.delegate_agent.special_ability_cache import render_ranked

            recent_abilities = render_ranked
        except Exception:
            recent_abilities = None

        brief_by_target: Dict[str, Dict[str, Any]] = {}
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict):
                continue
            ref = item.get("ref") if isinstance(item.get("ref"), dict) else {}
            name = str(ref.get("target") or "").strip().lower()
            if name and name not in brief_by_target:
                brief_by_target[name] = item

        ordered_names: List[str] = []
        for name in brief_by_target:
            if name == "toolkit" or name in enabled:
                ordered_names.append(name)
        for raw_name in providers:
            name = str(raw_name or "").strip().lower()
            if name in enabled and name not in ordered_names:
                ordered_names.append(name)

        for name in ordered_names:
            item = brief_by_target.get(name, {})
            stats = occupancy.get(name, {"running": 0})
            provider_cfg = providers.get(name) if isinstance(providers, dict) else {}
            role_tags = [
                str(tag).strip()
                for tag in ((provider_cfg or {}).get("roleTags") or [])
                if str(tag).strip()
            ][:3]
            tags = "、".join(role_tags) or "、".join(
                str(tag).strip() for tag in (item.get("tags") or [])[:3] if str(tag).strip()
            )
            if name == "toolkit":
                lines.append("- toolkit · 主管 materials 资料整理")
                continue
            availability = "可接单"
            if (installs.get(name) or {}).get("callable") is False:
                availability = "不可调用"
            elif stats["running"] >= MAX_CONCURRENT_CLI_PER_PROVIDER:
                availability = "已满"
            line = f"- {name} · {availability}"
            if tags:
                line += f" · {tags}"
            suitable = str(item.get("suitable_for") or "").strip()[:180]
            if suitable:
                line += f" · 擅长：{suitable}"
            recent = recent_abilities(name, task_text, limit=1) if recent_abilities else ""
            capabilities = item.get("capabilities") or []
            if not recent and capabilities:
                from server.app.core_tool.delegate_agent.package_matcher import text_similarity

                descriptions = [
                    f"{cap['name']}：{cap['description']}" if cap.get("name") else cap["description"]
                    for cap in capabilities if cap.get("description")
                ]
                recent = max(descriptions, key=lambda description: text_similarity(task_text, description), default="")
            if recent:
                line += f" · 能力：{recent[:200]}"
            lines.append(line)
            if len(lines) >= limit:
                break
        if not lines:
            return ""
        rendered = (
            "可用智能体（delegate_agent.agent 只能填这里的名字，不填由调度自动选择）：\n"
            + "\n".join(lines)
        )
        return rendered[:8000]

    @staticmethod
    def _format_material_size(size: int) -> str:
        value = float(max(0, int(size)))
        if value < 1024:
            return f"{int(value)} B"
        for unit in ("KB", "MB", "GB"):
            value /= 1024.0
            if value < 1024 or unit == "GB":
                return f"{value:.1f} {unit}"
        return f"{value:.1f} GB"

    @staticmethod
    def _render_supervisor_materials_inventory(*, limit: int = 80) -> str:
        """Bounded index of the fixed material area only (two levels, no caches)."""
        try:
            from server.app.core_tool.core.workspace_layout import ensure_supervisor_materials_dir

            root = ensure_supervisor_materials_dir()
            skip_dirs = {"__pycache__", "node_modules", "logs", "cache", ".git"}
            rows: List[tuple[int, str, str, str]] = []

            def _add(path: Path, kind: str) -> None:
                try:
                    if path.is_symlink():
                        return
                    stat = path.stat()
                except OSError:
                    return
                rel = path.relative_to(root).as_posix()
                size = "" if kind == "目录" else TaskProcessor._format_material_size(stat.st_size)
                rows.append((int(stat.st_mtime_ns), rel, kind, size))

            for path in root.iterdir():
                if path.name.startswith(".") or path.name in skip_dirs:
                    continue
                if path.is_dir():
                    _add(path, "目录")
                    # Show the uploaded files directly inside a top-level folder
                    # (for example materials/inbox), but never walk deeper.
                    try:
                        children = list(path.iterdir())
                    except OSError:
                        continue
                    for child in children:
                        if child.name.startswith(".") or child.is_dir():
                            continue
                        _add(child, "文件")
                elif path.is_file():
                    _add(path, "文件")
        except Exception:
            return ""
        rows.sort(key=lambda row: row[0], reverse=True)
        shown = rows[: max(1, int(limit or 80))]
        if not shown:
            return (
                "主管资料区 materials（固定资料区：只放用户提供的参考资料，不是任务工作区，"
                "任务产物不在这里）：暂无文件"
            )
        lines = [
            "主管资料区 materials（固定资料区：只放用户提供的参考资料，不是任务工作区，"
            "任务产物和调度结果都不在这里）：",
            "- 这只是资料索引。文件出现在这里，不代表用户要求处理它；不要因为看到文件就主动建任务、"
            "派智能体或展开全文。",
            "- 要读取或定位这里的资料时，使用 delegate_agent(agent=toolkit)。",
        ]
        for _, rel, kind, size in shown:
            suffix = f" · {size}" if size else ""
            lines.append(f"- materials/{rel} · {kind}{suffix}")
        if len(rows) > len(shown):
            lines.append(f"- 另有 {len(rows) - len(shown)} 项未列出。")
        rendered = "\n".join(lines)
        if len(rendered) > 12000:
            return rendered[:11970] + "\n- （资料索引已截断。）"
        return rendered

    def _package_turn_usage(self, package_id: str) -> Dict[str, int]:
        """How much of this turn's package budget is already spent."""
        pid = str(package_id or "").strip()
        executes = 0
        audits = 0
        for item in self.think_pool:
            if not isinstance(item, dict):
                continue
            if str(item.get("tool") or "") != "delegate_agent":
                continue
            if str(item.get("package_id") or "") != pid:
                continue
            if item.get("success") is not True:
                continue
            operation = str(item.get("operation") or "").strip().lower()
            if operation == "execute":
                executes += 1
            elif operation == "audit":
                audits += 1
        return {"execute": executes, "audit": audits}

    def _render_package_roster(self, *, limit: int = 12, task_text: str = "") -> str:
        """Prefer packages from recent messages and the current request."""
        conversation_id = str(self.current_conversation_id or "").strip()
        if not conversation_id:
            return ""
        try:
            from server.app.core_tool.core.main_manager.history_manager import history_manager
            from server.app.core_tool.delegate_agent import package_matcher
            from server.app.core_tool.delegate_agent.agent_threads import conversation_agent_store
            from server.app.core_tool.delegate_agent.task_packages import stable_task_package_store
            workspace_text = conversation_agent_store.get_conversation_workspace(conversation_id)
            if not workspace_text:
                return ""
            workspace = Path(workspace_text).expanduser().resolve()
            rows = conversation_agent_store.list_task_packages(conversation_id, limit=30)
        except Exception:
            return ""
        lines: List[str] = []
        packages = []
        seen: set[str] = set()
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, dict):
                continue
            package_id = str(row.get("package_id") or "").strip()
            if not package_id or package_id in seen:
                continue
            seen.add(package_id)
            disk = stable_task_package_store.load_package(workspace, package_id)
            if not isinstance(disk, dict) or not disk:
                continue
            packages.append((package_id, disk))
        recent_ids = {package_id for package_id, _ in packages[:2]}
        try:
            history = history_manager.get_recent_records(conversation_id=conversation_id, limit=3)
        except Exception:
            history = []
        if len(history) == 3:
            try:
                cutoff = datetime.fromisoformat(history[0]["timestamp"]).astimezone()
            except (KeyError, TypeError, ValueError):
                cutoff = None
            if cutoff:
                recent_ids.clear()
                for package_id, disk in packages:
                    for turn in disk.get("turns") or []:
                        try:
                            started_at = datetime.fromisoformat(str(turn.get("created_at") or "").replace("Z", "+00:00"))
                        except (AttributeError, ValueError):
                            continue
                        if started_at.astimezone() >= cutoff:
                            recent_ids.add(package_id)
                            break
                # A historical package can lack per-turn timestamps.
                if not recent_ids:
                    recent_ids.update(package_id for package_id, _ in packages[:2])
        current_ids = {
            str(step.get("package_id") or "") for step in (getattr(self, "think_pool", None) or [])
        }
        query = str(task_text or "").strip()
        packages.sort(key=lambda row: row[0] not in current_ids)
        for package_id, disk in packages:
            notice = disk.get("queue_notice") if isinstance(disk.get("queue_notice"), dict) else {}
            notice_text = ""
            if notice:
                notice_text = (
                    f"｜后台完成（待转达）：{str(notice.get('status') or '').strip()}"
                    f" · {str(notice.get('summary') or '').strip()[:120]}"
                )
            pending_question = {}
            try:
                pending_question = stable_task_package_store.read_package_question(
                    workspace, package_id
                )
            except Exception:
                pending_question = {}
            related = query and (
                package_id in query
                or (disk.get("title") and str(disk["title"]) in query)
                or package_matcher.text_similarity(
                    query, package_matcher.package_identity_text(disk)
                ) >= package_matcher.SAME_TASK_THRESHOLD
            )
            if not (package_id in recent_ids or package_id in current_ids or related or notice or pending_question):
                continue
            pending_notices = getattr(self, "_pending_queue_notices", None)
            if notice and isinstance(pending_notices, list):
                pending_notices.append((str(workspace), package_id))
            question_text = ""
            if pending_question:
                options_text = " / ".join(pending_question.get("options") or [])
                question_text = (
                    f"｜待决策：{str(pending_question.get('question') or '')[:100]}"
                    + (f"（可选：{options_text}；默认：{pending_question.get('default') or '无'}）" if options_text else "")
                )
            usage = self._package_turn_usage(package_id)
            usage_text = f"｜执行 {usage['execute']}/2｜审计 {usage['audit']}/2"
            last = disk.get("last_turn_result") if isinstance(disk.get("last_turn_result"), dict) else {}
            last_status = str(last.get("status") or "").strip().lower()
            last_summary = str(last.get("summary") or "").strip()[:120]
            package_state = disk.get("package_state") or {}
            audit = package_state.get("audit") or {}
            audit_text = ""
            if audit:
                audit_label = "待复核" if audit.get("stale") else str(audit.get("status") or "")
                audit_text = f"｜审计：{audit_label}"
                if audit.get("issues"):
                    audit_text += f"（{len(audit['issues'])} 项待修）"
            if last_status == "failed":
                last_summary = f"失败：{last_summary}" if last_summary else "失败"
            elif last_status == "interrupted":
                last_summary = f"中断：{last_summary}" if last_summary else "中断"
            elif not last_summary:
                last_summary = "无"
            runtime = str(disk.get("runtime_status") or disk.get("status") or "idle").strip().lower()
            runtime_text = ""
            if runtime in {"running", "starting"}:
                runtime_text = "｜运行中"
            elif runtime == "queued":
                runtime_text = "｜排队"
            lines.append(
                f"- {package_id}｜{str(disk.get('title') or '未命名任务').strip()[:48]}"
                f"｜上次：{last_summary}"
                f"{runtime_text}"
                f"{usage_text}"
                + audit_text
                + notice_text
                + question_text
            )
            if len(lines) >= limit:
                break
        return "\n".join(lines)

    def _flush_queue_notices(self) -> None:
        """Clear background-completion notices that this turn already rendered."""
        notices = getattr(self, "_pending_queue_notices", None) or []
        if not notices:
            return
        try:
            from server.app.core_tool.delegate_agent.task_packages import (
                stable_task_package_store,
            )
        except Exception:
            return
        seen: set[tuple[str, str]] = set()
        for workspace, package_id in notices:
            key = (str(workspace or ""), str(package_id or ""))
            if key in seen:
                continue
            seen.add(key)
            try:
                stable_task_package_store.clear_queue_notice(
                    workspace_dir=workspace,
                    package_id=package_id,
                )
            except Exception:
                continue
        self._pending_queue_notices = []

    def _build_situation_snapshot(self, query_text: str) -> SituationSnapshot:
        """Build a lightweight situation snapshot for Source Eval only.

        Separate from route guardrails: detectors may be shared as inputs, but
        Source Eval never sets tool routes and guardrails never read route_hints.
        """
        from server.app.core_tool.core.source_eval import looks_like_personalized_decision

        query = str(query_text or "").strip()
        memory_trigger = self._detect_memory_trigger_v2(query)
        memory_mode = str(memory_trigger.get("mode") or "").strip()
        schedule_kind = self._infer_schedule_kind("", query)
        personalized_decision = looks_like_personalized_decision(query)
        external_freshness = (
            self._looks_like_web_query_v2(query) or self._has_fresh_or_followup_web_intent_v2(query)
        ) and not personalized_decision
        entities = self._dedupe_anchor_terms(
            self._extract_identifier_terms(query, limit=6)
            + self._extract_topic_terms(query, limit=5),
            limit=6,
        )
        artifact_hints = self._dedupe_anchor_terms(
            re.findall(
                r"[\w./\\-]+\.(?:pdf|docx?|xlsx?|pptx?|md|txt|csv|json|py|js|ts|vue|java|kt)",
                query,
                flags=re.I,
            )
            + self._get_context_file_names(),
            limit=6,
        )
        needs_action = bool(
            schedule_kind
            or self._looks_like_workspace_execution_query_v2(query)
            or self._looks_like_code_task_v2(query)
            or self._detect_delegate_request_v2(query).get("requested")
        )
        uncertainty = [
            item
            for item, flag in (
                (
                    "资料来源不明确",
                    not any(
                        (
                            memory_mode,
                            personalized_decision,
                            self._looks_like_web_query_v2(query),
                            self._looks_like_archive_lookup_query_v2(query),
                        )
                    ),
                ),
                (
                    "可能只是直接回答/讨论",
                    self._looks_like_discussion_or_unconfirmed_request(query),
                ),
            )
            if flag
        ][:3]

        def _yn(value: bool, *, fallback: str = "unclear") -> str:
            return "yes" if value else fallback

        return SituationSnapshot(
            user_goal=query[:180],
            needs_external_freshness=_yn(external_freshness),
            needs_personal_history=_yn(
                memory_mode in {"hard_route", "carry_followup", "soft_prefetch"}
                or personalized_decision
            ),
            needs_file_or_original_material=_yn(
                self._looks_like_archive_lookup_query_v2(query)
                or self._looks_like_archive_dependency_query_v2(query)
            ),
            needs_action_execution=_yn(needs_action, fallback="no"),
            time_scope=self._detect_time_scope_hint(query) or self._infer_topic_news_date(query),
            entities=entities,
            artifact_hints=artifact_hints,
            uncertainty=uncertainty,
        )

    def _build_source_eval_context_uncached(self, query_text: str) -> str:
        """Run Source Eval: expansion -> multi-source light probe -> soft route_hints."""
        query = str(query_text or "").strip()
        if not query:
            return ""
        snapshot = self._build_situation_snapshot(query)
        payload = build_source_eval_payload(
            query,
            snapshot,
            llm_call=Chat_llm,
            extract_json=self._extract_json_balanced,
            remove_json_comments=self._remove_json_comments,
            infer_topic_filters=self._infer_topic_news_filters,
            infer_topic_date=self._infer_topic_news_date,
            # Personal/project memory is owned by Context Scout.  Source Eval
            # remains the lightweight file/materials capability probe.
            include_memory=False,
        )
        if "web_capability" not in self.available_tools:
            payload["recommended"] = [
                item for item in (payload.get("recommended") or [])
                if item.get("module") != "web_capability"
            ]
            route_hints = payload.get("route_hints") or {}
            route_hints["recommended"] = [
                item for item in (route_hints.get("recommended") or [])
                if item.get("module") != "web_capability"
            ]
        return render_source_eval_context(payload)

    def _get_source_eval_context(self, user_input: str) -> str:
        """Cached Source Eval context injected into the supervisor prompt."""
        query = str(user_input or "").strip()
        rendered = self._source_eval_cache.get_or_build(
            session_id=str(getattr(self, "current_session_id", "") or ""),
            conversation_id=str(getattr(self, "current_conversation_id", "") or ""),
            query=query,
            builder=lambda: self._build_source_eval_context_uncached(query),
        )
        if "web_capability" not in self.available_tools and rendered:
            try:
                compact = json.loads(rendered)
                compact["recommended"] = [
                    item for item in (compact.get("recommended") or [])
                    if item.get("module") != "web_capability"
                ]
                rendered = json.dumps(compact, ensure_ascii=False, separators=(",", ":"))
            except Exception:
                pass
        return rendered

    @staticmethod
    def _get_tool_display_name(tool_name: str) -> str:
        name_map = {
            "memory_search": "记忆检索",
            "memory_timeline": "时间记忆",
            "session_memory": "共享文件区",
            "delegate_agent": "执行调度",
            "role_builder": "角色生成",
            "schedule": "日程",
            "check": "读取已选资料全文",
            "final_answer": "最终回答",
        }
        return name_map.get(tool_name, tool_name or "tool")

    @staticmethod
    def _get_operation_display_name(operation_name: str) -> str:
        name_map = {
            "reminder": "日程",
            "task": "计划唤醒",
            "agent": "计划唤醒",
            "schedule": "日程",
            "wake": "计划唤醒",
            "refine": "补全设定",
            "begin": "加载角色设计 Skill",
            "author": "撰写角色档案",
            "create": "创建角色",
            "cancel": "取消创建",
            "restart": "新建角色草稿",
            "list": "查看",
            "dispatch": "派发任务",
            "status": "查看任务",
            "execute": "执行任务",
            "consult": "调度咨询",
            "remember": "记录",
            "revise": "修改",
            "forget": "移除",
        }
        operation = str(operation_name or "").strip()
        return name_map.get(operation, operation)

    @staticmethod
    def _get_history_manager_text(
        *,
        max_turns: int = 5,
        max_chars: int = 2000,
        session_id: Optional[str] = None,
        conversation_id: Optional[str] = None,
    ) -> str:
        """
        History context for the supervisor routing/final chat response.

        Source of truth: HistoryManager (persists only user + _final_answer final answers).
        """
        try:
            from server.app.core_tool.core.main_manager.history_manager import history_manager

            dialogues = history_manager.get_recent_dialogues(
                limit=max_turns,
                session_id=session_id,
                conversation_id=conversation_id,
            ) or []
        except Exception:
            dialogues = []

        text = "\n".join([str(x) for x in dialogues if str(x).strip()]).strip()
        if not text:
            return ""
        if len(text) > max_chars:
            text = text[-max_chars:]
        return text

    def _supervisor_context_limit_chars(self) -> int:
        """Legacy hard character ceiling retained for explicit deployments."""
        raw = str(os.getenv("CHACO_SUPERVISOR_CONTEXT_CHARS") or "").strip()
        if raw:
            try:
                return max(20000, int(float(raw)))
            except ValueError:
                pass
        tokens = str(os.getenv("CHACO_SUPERVISOR_CONTEXT_TOKENS") or "128000").strip()
        try:
            # Rendering needs a generous character ceiling; A/B compaction is
            # token-based and remains the authoritative context guard.
            return max(20000, int(float(tokens)) * 4)
        except ValueError:
            return 512000

    def _supervisor_context_window_tokens(self) -> int:
        raw = str(os.getenv("CHACO_SUPERVISOR_CONTEXT_TOKENS") or "128000").strip()
        try:
            return max(32000, int(float(raw)))
        except ValueError:
            return 128000

    def _block_context_thresholds(self) -> tuple[int, int]:
        """Return hysteresis A/B for expanded Block bodies, in tokens."""
        window = self._supervisor_context_window_tokens()
        if window >= 200000:
            default_a, default_b = 64000, 96000
        elif window >= 128000:
            default_a, default_b = 40000, 64000
        else:
            default_a, default_b = 20000, min(32000, max(8000, window // 2))
        try:
            a_value = int(os.getenv("CHACO_BLOCK_CONTEXT_A_TOKENS") or default_a)
            b_value = int(os.getenv("CHACO_BLOCK_CONTEXT_B_TOKENS") or default_b)
        except ValueError:
            a_value, b_value = default_a, default_b
        b_value = max(4000, min(b_value, max(4000, window - 16000)))
        a_value = max(2000, min(a_value, b_value - 1000))
        return a_value, b_value

    def _explicit_block_ids(self, query: str) -> List[int]:
        ids = re.findall(r"(?:资料块\s*#?\s*|(?<!\w)#)(\d+)\b", query or "")
        return [bid for bid in self._normalize_block_ids(ids) if self.data_manager.get_block(bid)]

    def _touch_context_blocks(
        self,
        block_ids: List[int],
        *,
        module: str = "",
        operation: str = "",
        result_block: bool = False,
        pin: bool = False,
        package_id: str = "",
    ) -> None:
        turn_seq = max(0, int(getattr(self, "_context_turn_seq", 0) or 0))
        if not hasattr(self, "_turn_pinned_block_ids"):
            self._turn_pinned_block_ids = set()
        for block_id in self._normalize_block_ids(block_ids):
            block = self.data_manager.get_block(block_id)
            if block is None:
                continue
            metadata = block.metadata if isinstance(block.metadata, dict) else {}
            metadata["last_touched_turn_seq"] = turn_seq
            metadata.setdefault("created_turn_seq", turn_seq)
            if module:
                metadata["module"] = module
            if operation:
                metadata["operation"] = operation
            if package_id:
                metadata["package_id"] = package_id
            if result_block:
                metadata["result_block"] = True
            block.metadata = metadata
            if pin:
                self._turn_pinned_block_ids.add(block_id)

    def _render_context_block_summaries(self, block_ids: List[int], *, max_chars: int = 14000) -> str:
        lines: List[str] = []
        used = 0
        current_turn = max(0, int(getattr(self, "_context_turn_seq", 0) or 0))
        opened_top_level: set[int] = set()
        for checked_id in getattr(self, "_checked_context_block_ids", []) or []:
            checked_block = self.data_manager.get_block(checked_id)
            if checked_block is not None:
                opened_top_level.add(int(checked_block.parent_id or checked_block.id))
        for block_id in block_ids:
            block = self.data_manager.get_block(block_id)
            if block is None:
                continue
            metadata = block.metadata if isinstance(block.metadata, dict) else {}
            created_turn = int(metadata.get("created_turn_seq") or 0)
            touched_turn = int(metadata.get("last_touched_turn_seq") or created_turn or 0)
            is_result = bool(metadata.get("result_block"))
            if created_turn == current_turn:
                age = "本轮结果" if is_result else "本轮资料"
            elif created_turn == max(0, current_turn - 1):
                age = "上轮结果" if is_result else "上轮资料"
            else:
                age = "较早结果" if is_result else "较早资料"
            module = str(metadata.get("module") or block.source or block.type).strip()
            operation = str(metadata.get("operation") or "").strip()
            origin = f"{module}.{operation}" if operation else module
            package_id = str(metadata.get("package_id") or "").strip()
            if package_id:
                # Keep the package pointer after folding: the body is gone, the
                # way back to the artifacts is not.
                origin = f"{origin} {package_id}"
            opened = "已展开" if block_id in opened_top_level else "已折叠"
            summary = str(block.summary or "").replace("\n", " ").strip()[:140]
            line = f"[{block.id}] [{age}] [{origin}] [{opened}] {summary}"
            if touched_turn > created_turn:
                line += "（最近重新读取）"
            remaining = max_chars - used
            if remaining <= 0:
                break
            if len(line) > remaining:
                lines.append(line[:remaining])
                break
            lines.append(line)
            used += len(line) + 1
        return "\n".join(lines).strip()

    def _build_budgeted_history(self, *, max_chars: int, max_turns: int = 5) -> str:
        """Recent dialogue under a hard budget: users intact, AI truncated."""
        if max_chars <= 0:
            return ""
        try:
            from server.app.core_tool.core.main_manager.history_manager import history_manager

            records = history_manager.get_recent_records(
                limit=max_turns,
                session_id=self.current_session_id or None,
                conversation_id=getattr(self, "_history_conversation_id", "") or self.current_conversation_id or None,
            ) or []
        except Exception:
            records = []
        rows = []
        for record in records:
            user = str(record.get("user_input") or "").strip()
            assistant = str(record.get("assistant_response") or "").strip()
            if user or assistant:
                rows.append({"user": user, "ai": assistant})
        if not rows:
            return ""
        selected = []
        reserved = 0
        for row in reversed(rows):
            prefix = f"用户：{row['user']}\n助手："
            cost = len(prefix) + 1 + min(48, len(row["ai"]))
            if reserved + cost > max_chars:
                if not selected:
                    excerpt = prefix + row["ai"]
                    if len(excerpt) <= max_chars:
                        return excerpt
                    return excerpt[:max_chars - 1] + "…"
                break
            selected.append((prefix, row["ai"]))
            reserved += cost
        left = max_chars - sum(len(prefix) + 1 for prefix, _ in selected)
        lines = []
        for index, (prefix, reply) in enumerate(reversed(selected)):
            size = min(len(reply), left // (len(selected) - index))
            shown = reply[:size]
            if 0 < size < len(reply):
                shown = shown[:-1] + "…"
            lines.append(prefix + shown)
            left -= len(shown)
        return "\n".join(lines)

    def _fit_context_blocks_to_budget(
        self,
        budget: int,
        *,
        a_tokens: int | None = None,
        b_tokens: int | None = None,
        query: str = "",
    ) -> tuple[str, str]:
        """Apply A/B hysteresis and fold least-recently-touched Blocks first."""
        from server.app.core_tool.core.role_builder_tool import ROLE_DESIGN_SOURCE

        ids = self._get_context_block_ids()
        current_turn = getattr(self, "_context_turn_seq", 0)
        current_ids = [
            bid for bid in ids
            if current_turn and self.data_manager.get_block(bid).metadata.get("created_turn_seq") == current_turn
        ]
        current_set = set(current_ids)
        older = [bid for bid in ids if bid not in current_set]
        relevant_old_ids = self._rank_block_ids_by_query(query, older, include_context_files=False)[:5] if query else []
        position = {block_id: index for index, block_id in enumerate(ids)}
        checked = []
        for checked_id in getattr(self, "_checked_context_block_ids", []) or []:
            block = self.data_manager.get_block(checked_id)
            if block is None:
                continue
            top_level_id = int(block.parent_id or block.id)
            if top_level_id in position and checked_id not in checked:
                checked.append(checked_id)
        checked.sort(
            key=lambda block_id: position.get(
                int((self.data_manager.get_block(block_id).parent_id or block_id)),
                len(position),
            )
        )
        configured_a, configured_b = self._block_context_thresholds()
        a_tokens = max(1000, int(a_tokens or configured_a))
        b_tokens = max(a_tokens + 1000, int(b_tokens or configured_b))

        def _build():
            self._checked_context_block_ids = list(checked)
            skill_ids = [
                bid for bid in checked
                if bid in self._turn_pinned_block_ids and self.data_manager.get_block(bid).source == ROLE_DESIGN_SOURCE
            ]
            skill = self.data_manager.render_blocks(skill_ids, max_chars=max(0, budget - 128))
            summary_budget = min(3600, max(0, (budget - len(skill)) // 3))
            active_ids = self._merge_block_ids(
                [int(self.data_manager.get_block(bid).parent_id or bid) for bid in checked],
                current_ids, limit=32,
            )
            summary = self._render_context_block_summaries(active_ids, max_chars=summary_budget)
            old_summary = self._render_context_block_summaries(
                [bid for bid in relevant_old_ids if bid not in active_ids],
                max_chars=min(1000, max(0, summary_budget - len(summary) - 1)),
            )
            summary = "\n".join(part for part in (summary, old_summary) if part) or "（无）"
            other_ids = [bid for bid in checked if bid not in skill_ids]
            full_budget = max(0, budget - len(skill) - len(summary) - 2)
            full = (
                self.data_manager.render_blocks(other_ids, max_chars=full_budget)
                if other_ids and full_budget else ""
            )
            return summary, "\n\n".join(part for part in (skill, full) if part) or "None"

        summary, full = _build()
        estimated_tokens = TaskContextBudgetHelper.estimate_text_tokens(summary + "\n" + full)
        over_limit = estimated_tokens > b_tokens or len(summary) + len(full) > budget
        while checked and over_limit:
            folded = False
            for index in range(len(checked) - 1, -1, -1):
                if checked[index] in self._turn_pinned_block_ids:
                    continue
                checked.pop(index)
                folded = True
                break
            if not folded:
                break
            summary, full = _build()
            estimated_tokens = TaskContextBudgetHelper.estimate_text_tokens(summary + "\n" + full)
            over_limit = estimated_tokens > a_tokens or len(summary) + len(full) > budget
        if len(summary) + len(full) > budget:
            full = full[: max(0, budget - len(summary))]
        self._checked_context_block_ids = checked
        return summary, full

    def _build_current_prompt(self, user_input: str, prompt: str) -> str:
        """Build the supervisor prompt for the current step.

        Prompt policy lives in ``server.app.prompt.supervisor_prompt_v2``: this
        method only renders state (what happened, what is in the pool).  Decision
        rules are stated once in the static prompt instead of being re-issued as
        per-step English patches.
        """
        from server.app.core_tool.core.role_builder_tool import role_draft_store

        if (
            getattr(self, "_persist_blocks_allowed", True)
            and role_draft_store.get_record(self._role_design_key())
        ):
            self._pin_role_design_skill()
        self._refresh_memory_block_corrections()
        think_history = render_executed_steps(self.think_pool)
        loop_hint = render_loop_hint(self.think_pool)
        if loop_hint:
            think_history = f"{think_history}\n下一步提示：{loop_hint}"

        selectable_ids = self.data_manager.get_selectable_ids()
        package_actions = self._render_package_actions()
        data_pool_status = f"资料池：已收集 {len(selectable_ids)} 个资料块"
        if not selectable_ids:
            data_pool_status += "（还没有已选资料块，不要用 check 展开）"
        conversation_workspace = ""
        try:
            from server.app.core_tool.delegate_agent.agent_threads import conversation_agent_store

            conversation_workspace = conversation_agent_store.get_conversation_workspace(
                str(self.current_conversation_id or "")
            )
            data_pool_status += "\n会话工作区（CLI 的工作目录）：" + (
                conversation_workspace or "尚未分配（首次派单时会自动创建）"
            )
        except Exception:
            pass
        materials_inventory = self._render_supervisor_materials_inventory()
        if materials_inventory:
            data_pool_status += "\n" + materials_inventory
        from server.app.core_tool.core.supervisor_library import (
            ensure_conversation_note,
            render_conversation_note_context,
            render_library_inventory,
        )

        note_ref = ensure_conversation_note(self.current_conversation_id)
        data_pool_status += "\n" + render_library_inventory(conversation_workspace)
        data_pool_status += f"\n当前会话默认笔记文件：{note_ref}（内容每轮自动带入；可用 session_memory 读写）。"
        note_context = render_conversation_note_context(self.current_conversation_id)
        if note_context:
            data_pool_status += "\n" + note_context
        try:
            from server.app.core_tool.core.main_manager.context_compression import (
                context_compression_store,
            )

            compressed_context = context_compression_store.render_context(
                self.current_conversation_id
            )
        except Exception:
            compressed_context = ""
        if compressed_context:
            data_pool_status += "\n" + compressed_context
        try:
            from server.app.core_tool.core.main_manager.wake_push_log import (
                wake_push_log,
            )

            push_context = wake_push_log.render_context(self.current_conversation_id)
        except Exception:
            push_context = ""
        if push_context:
            data_pool_status += "\n" + push_context
        source_eval_context = self._get_source_eval_context(user_input)
        if source_eval_context:
            data_pool_status += "\n资料源评估：\n"
            data_pool_status += source_eval_context
        scout_text = render_context_scout(getattr(self, "_context_scout", {}))
        if scout_text:
            data_pool_status += "\n" + scout_text
        if package_actions:
            data_pool_status = package_actions + "\n\n" + data_pool_status
        context_file_names = self._get_context_file_names()
        if context_file_names:
            shown_files = context_file_names[:10]
            data_pool_status += "\n可用文件：\n"
            data_pool_status += "\n".join([f"- {name}" for name in shown_files])
            if len(context_file_names) > len(shown_files):
                data_pool_status += f"\n（另有 {len(context_file_names) - len(shown_files)} 个文件未列出）"
        package_roster = self._render_package_roster(task_text=user_input)
        if package_roster:
            data_pool_status += (
                "\n最近任务包（续包就直接回 package_id，不要重写 package）：\n" + package_roster
            )
        agent_roster = self._render_available_agents(task_text=user_input)
        if agent_roster:
            data_pool_status += "\n" + agent_roster
        try:
            from server.app.core_tool.core.role_builder_tool import render_draft_context

            role_draft_context = render_draft_context(
                self._role_design_key()
            )
        except Exception:
            role_draft_context = ""
        if role_draft_context:
            data_pool_status += "\n角色创建进度：\n" + role_draft_context[:6000]
        # Reserve room for dialogue, then give its unused space back to blocks.
        skeleton = current_prompt_template.format(
            data_pool_status=data_pool_status,
            context_block_data="（无）",
            checked_context_data="None",
            conversation_history="（无）",
            prompt=prompt,
            think_history=think_history,
        )
        available = max(0, self._supervisor_context_limit_chars() - len(skeleton))
        from server.app.core_tool.core.main_manager.context_compression import (
            RECENT_HISTORY_TURNS,
        )

        history_turns = RECENT_HISTORY_TURNS
        history_budget = min(
            max(400, int(os.getenv("CHACO_HISTORY_BUDGET_CHARS", "12000"))),
            int(available * 0.5),
        )
        history = self._build_budgeted_history(max_chars=history_budget, max_turns=history_turns)
        block_budget = max(0, available - len(history))
        a_tokens, b_tokens = self._block_context_thresholds()
        context_block_data, checked_context_data = self._fit_context_blocks_to_budget(
            block_budget,
            a_tokens=a_tokens,
            b_tokens=b_tokens,
            query=user_input,
        )
        conversation_history = history or "（无）"
        full_prompt = current_prompt_template.format(
            data_pool_status=data_pool_status,
            context_block_data=context_block_data,
            checked_context_data=checked_context_data,
            conversation_history=conversation_history,
            prompt=prompt,
            think_history=think_history,
        )
        return full_prompt

    @staticmethod
    def _remove_json_comments(json_str: str) -> str:
        """Remove JSON comments (// or /* */) and trailing commas."""
        without_comments: list[str] = []
        index = 0
        quoted = False
        escaped = False
        while index < len(json_str):
            char = json_str[index]
            next_char = json_str[index + 1] if index + 1 < len(json_str) else ""
            if quoted:
                without_comments.append(char)
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == '"':
                    quoted = False
                index += 1
                continue
            if char == '"':
                quoted = True
                without_comments.append(char)
                index += 1
                continue
            if char == "/" and next_char == "/":
                index += 2
                while index < len(json_str) and json_str[index] not in "\r\n":
                    index += 1
                continue
            if char == "/" and next_char == "*":
                index += 2
                while index + 1 < len(json_str) and json_str[index : index + 2] != "*/":
                    index += 1
                index = min(index + 2, len(json_str))
                continue
            without_comments.append(char)
            index += 1

        cleaned = "".join(without_comments)
        without_trailing_commas: list[str] = []
        quoted = False
        escaped = False
        for index, char in enumerate(cleaned):
            if quoted:
                without_trailing_commas.append(char)
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == '"':
                    quoted = False
                continue
            if char == '"':
                quoted = True
                without_trailing_commas.append(char)
                continue
            if char == ",":
                next_index = index + 1
                while next_index < len(cleaned) and cleaned[next_index].isspace():
                    next_index += 1
                if next_index < len(cleaned) and cleaned[next_index] in "}]":
                    continue
            without_trailing_commas.append(char)
        return "".join(without_trailing_commas)

    @staticmethod
    def _extract_json_balanced(text: str) -> str:
        """Extract a balanced JSON object from text, including nested braces."""
        start = text.find("{")
        if start == -1:
            return ""

        depth = 0
        in_string = False
        escape = False

        for i in range(start, len(text)):
            char = text[i]

            if in_string:
                if escape:
                    escape = False
                    continue
                if char == "\\":
                    escape = True
                    continue
                if char == '"':
                    in_string = False
                continue

            if char == '"':
                in_string = True
                continue
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    return text[start:i+1]

        return ""

    @staticmethod
    def _extract_json_payload(text: str) -> str:
        """Return the first balanced JSON value (object *or* array).

        A batch dispatch is a top-level array, so the object-only extractor
        would silently keep just the first envelope.
        """
        raw = str(text or "")
        first_object = raw.find("{")
        first_array = raw.find("[")
        if first_array == -1 or (first_object != -1 and first_object < first_array):
            return TaskProcessor._extract_json_balanced(raw)
        start = first_array
        depth = 0
        in_string = False
        escape = False
        for index in range(start, len(raw)):
            char = raw[index]
            if in_string:
                if escape:
                    escape = False
                    continue
                if char == "\\":
                    escape = True
                    continue
                if char == '"':
                    in_string = False
                continue
            if char == '"':
                in_string = True
                continue
            if char == "[":
                depth += 1
            elif char == "]":
                depth -= 1
                if depth == 0:
                    return raw[start:index + 1]
        return ""

    # Canonical parser for the current supervisor routing flow.
    def _parse_llm_response(self, response: str, userinput: str) -> Dict[str, Any]:
        """Parse the LLM response and normalize it into an internal task plan."""
        try:
            json_str = self._extract_json_payload(response)
            if not json_str:
                return self._fallback_direct_reply_plan(response)

            json_str = self._remove_json_comments(json_str)
            try:
                task_plan = json.loads(json_str)
            except json.JSONDecodeError as exc:
                # Some providers occasionally emit a literal newline or tab
                # inside a JSON string. Python's tolerant mode safely accepts
                # those control characters without weakening structural JSON
                # validation for unrelated syntax errors.
                if "Invalid control character" not in str(exc):
                    raise
                task_plan = json.loads(json_str, strict=False)
            # A named ``batch`` field is easier for the model than a top-level
            # array, which conflicts with its "one JSON object" prior.
            if isinstance(task_plan, dict) and isinstance(task_plan.get("batch"), list):
                batch_items = []
                for element in task_plan.get("batch") or []:
                    if len(batch_items) >= MAX_PARALLEL_PACKAGES:
                        break
                    if not isinstance(element, dict):
                        continue
                    wrapped = {
                        "tool": "delegate_agent",
                        "operation": str(element.get("operation") or "execute"),
                        **{key: value for key, value in element.items() if key != "operation"},
                    }
                    prepared_item = self._prepare_task_plan_for_execution(wrapped, userinput)
                    if str(prepared_item.get("tool") or "") != "delegate_agent":
                        continue
                    prepared_params = prepared_item.get("params") if isinstance(prepared_item.get("params"), dict) else {}
                    if str(prepared_params.get("operation") or "execute").strip().lower() != "execute":
                        continue
                    if str(prepared_params.get("package_id") or "").strip():
                        continue
                    if not isinstance(prepared_params.get("package"), dict) or not prepared_params.get("package"):
                        continue
                    batch_items.append(prepared_item)
                if batch_items:
                    return {
                        "tool": "delegate_agent",
                        "operation": "execute",
                        "parallel": batch_items,
                        "think": f"并行派发 {len(batch_items)} 个任务包",
                    }

            if isinstance(task_plan, list):
                # A batch is a list of delegate_agent.execute envelopes: only
                # new, independent packages may run together.
                items = []
                for raw_item in task_plan:
                    if len(items) >= MAX_PARALLEL_PACKAGES:
                        break
                    if not isinstance(raw_item, dict):
                        continue
                    if str(raw_item.get("tool") or "").strip() != "delegate_agent":
                        continue
                    prepared_item = self._prepare_task_plan_for_execution(raw_item, userinput)
                    if str(prepared_item.get("tool") or "") != "delegate_agent":
                        continue
                    prepared_params = prepared_item.get("params") if isinstance(prepared_item.get("params"), dict) else {}
                    if str(prepared_params.get("operation") or "execute").strip().lower() != "execute":
                        continue
                    if str(prepared_params.get("package_id") or "").strip():
                        continue
                    if not isinstance(prepared_params.get("package"), dict) or not prepared_params.get("package"):
                        continue
                    items.append(prepared_item)
                if items:
                    return {
                        "tool": "delegate_agent",
                        "operation": "execute",
                        "parallel": items,
                        "think": f"并行派发 {len(items)} 个任务包",
                    }
                return self._fallback_direct_reply_plan(response)
            if not isinstance(task_plan, dict):
                return self._fallback_direct_reply_plan(response)

            if "tool" not in task_plan:
                content = str(task_plan.get("content") or "").strip()
                if content:
                    return self._fallback_direct_reply_plan(content)
                return self._fallback_direct_reply_plan(response)

            return self._prepare_task_plan_for_execution(task_plan, userinput)
        except Exception as e:
            print(f"Parse LLM response failed: {e}")
            return self._fallback_direct_reply_plan(response)

    @staticmethod
    def _build_supervisor_protocol_repair_prompt(current_prompt: str, invalid_response: str) -> str:
        """Repair one non-JSON envelope; text lives in the prompt module."""
        return build_protocol_repair_prompt(current_prompt, invalid_response)

    def _execute_task_plan(self, task_plan: Dict[str, Any], user_input: str) -> Dict[str, Any]:
        """Execute a normalized task plan."""
        tool_name = task_plan.get('tool', '')
        if tool_name in self.available_tools:
            return self.available_tools[tool_name](task_plan, user_input)
        else:
                    return self._build_agent_response(
                success=False,
                message=f"Unknown tool selected: {tool_name}",
                steps=[],
                source="task_processor",
                result={"tool": tool_name},
            )

    def _check_data(self, task_plan: Dict[str, Any], user_input: str) -> Dict[str, Any]:
        """Inject the full content of selected data blocks into context.

        Simplified: if no selected blocks exist, fail fast with a redirect hint
        instead of pretending materials were collected.
        """
        self._refresh_memory_block_corrections()
        try:
            params = task_plan.get("params", {}) or {}
            max_chars = params.get("max_chars", 6000)

            query_text = str(params.get("query") or user_input).strip()
            requested_ids = [
                block_id
                for block_id in self._normalize_block_ids(params.get("block_ids") or [])
                if self.data_manager.get_block(block_id) is not None
            ]
            current_ids = self._resolve_module_block_ids("check", query_text)
            if requested_ids:
                ids = requested_ids
            elif params.get("block_ids"):
                ids = []
            else:
                ranked_ids = self._rank_block_ids_by_query(query_text, current_ids)
                ids = ranked_ids[:4]

            if not ids:
                selectable_ids = self.data_manager.get_selectable_ids()
                summaries = (
                    self.data_manager.get_multiple_summaries(selectable_ids)
                    if selectable_ids
                    else "No relevant materials have been collected yet."
                )
                # Prefer a concrete next tool over a dead-end check.
                redirect = "memory_search"
                lowered = str(user_input or "").strip().lower()
                if any(
                    marker in lowered or marker in str(user_input or "")
                    for marker in (
                        "本机",
                        "/home/",
                        "临时区",
                        "temp/",
                        "拷到",
                        "放到临时",
                    )
                ):
                    redirect = "delegate_agent"
                return self._build_agent_response(
                    success=False,
                    message=(
                        f"未找到对应资料块。可改用明确的块号或关键词，或用 {redirect} 查找新资料。"
                    ),
                    steps=[],
                    source="check",
                    result={
                        "required_state": "selected_context_blocks",
                        "available_blocks": summaries,
                        "suggested_next_tool": redirect,
                        "check_disabled_without_blocks": True,
                    },
                )

            selected_top_level_ids = list(ids)
            self._set_context_block_ids(selected_top_level_ids, append=True)
            ids = self._expand_check_block_ids(selected_top_level_ids, query_text, limit=4)
            checked = [
                block_id
                for block_id in (getattr(self, "_checked_context_block_ids", []) or [])
                if block_id not in ids
            ]
            self._checked_context_block_ids = (ids + checked)[:32]
            self._touch_context_blocks(selected_top_level_ids)
            self._turn_pinned_block_ids.update(ids)
            data_content = self.data_manager.render_blocks(
                ids,
                include_data=True,
                max_chars=max_chars,
            )

            return self._build_agent_response(
                success=True,
                message=f"Injected context blocks: {ids}",
                steps=[],
                source="check",
                result={
                    "selected_block_ids": ids,
                    "data_block_ids": ids,
                    "max_chars": max_chars,
                    "context_preview": data_content,
                },
            )

        except Exception as e:
            error_msg = f"Inject context failed: {e}"
            return self._build_agent_response(
                success=False,
                message=error_msg,
                steps=[],
                source="check",
                result={
                    "error": str(e),
                },
            )
    def _final_answer(self, task_plan: Dict[str, Any], user_input: str) -> Dict[str, Any]:
        """Generate the final answer and end the task."""
        # The fact panel may be edited while the supervisor call is in flight.
        # Reconcile immediately before materializing evidence for the final
        # model call so that an already-selected block carries its correction.
        self._refresh_memory_block_corrections()
        candidate_message = str(task_plan.get("content") or "").strip()
        response_state = self._normalize_response_state(task_plan.get("response_state"))

        selected_ids = self._resolve_module_block_ids("final_answer", user_input)
        data_sources: List[str] = []
        mood_name = ""
        mood_prompt = ""
        mood_examples: List[str] = []

        from server.app.prompt.chat_expression_config import is_expression_mood_enabled

        if is_expression_mood_enabled():
            try:
                from server.app.core_tool.core.main_manager.MoodSystem import mood_system

                mood_state = mood_system.get_current_state() or {}
                mood_info = mood_state.get("mood_state") if isinstance(mood_state.get("mood_state"), dict) else {}
                mood_name = str(mood_info.get("name") or "平静").strip() or "平静"
                mood_prompt = str(mood_info.get("prompt") or "").strip()
                mood_examples = [
                    str(item or "").strip()
                    for item in (mood_info.get("examples") or [])
                    if str(item or "").strip()
                ][:2]
            except Exception:
                pass

        try:
            from server.app.prompt.main_prompt import get_main_prompt_text

            history_text = self._get_history_manager_text(max_turns=6, max_chars=2400)
            context_text = ""
            if selected_ids:
                context_text = self.data_manager.render_blocks(
                    selected_ids,
                    include_data=True,
                    max_chars=9000,
                )
                for block_id in selected_ids:
                    block = self.data_manager.get_block(block_id)
                    if block and block.source:
                        data_sources.append(block.source)

            execution_lines: List[str] = []
            for item in self.think_pool:
                if not isinstance(item, dict):
                    continue
                tool_name = str(item.get("tool") or "").strip()
                if not tool_name or tool_name == "final_answer":
                    continue
                success = item.get("success")
                status = "成功" if success is True else ("失败" if success is False else "已执行")
                outcome = str(item.get("outcome") or "").strip()
                if len(outcome) > 1200:
                    outcome = outcome[:1200] + "…"
                line = f"- {self._get_tool_display_name(tool_name)}：{status}"
                if outcome:
                    line += f"；{outcome}"
                execution_lines.append(line)
            execution_context = "\n".join(execution_lines)
            if len(execution_context) > 6000:
                execution_context = execution_context[-6000:]

            # Style requirements are instructions, not conversation content:
            # they go into the system prompt so the model applies them
            # silently instead of reporting "语气按你说的放轻松了".
            content_request, style_directive = split_style_directives(user_input)
            prompt = build_final_answer_prompt(
                response_state=response_state,
                user_input=content_request,
                draft_text=candidate_message,
                execution_text=execution_context,
                evidence_text=context_text,
                mood_name=mood_name,
                mood_prompt=mood_prompt,
                mood_examples=mood_examples,
                role_prompt=get_main_prompt_text(),
                style_directive=style_directive,
            )
            # The draft and evidence go in the user message, not the system
            # prompt: otherwise the model treats the draft as reference
            # material and answers the request again in its default voice.
            user_prompt = build_final_answer_input(
                user_input=content_request,
                draft_text=candidate_message,
                execution_text=execution_context,
                evidence_text=context_text,
                history_text=history_text,
                task_state_text=self._render_package_roster(limit=3),
            )
            content = Chat_llm_raw(
                message=user_prompt,
                prompt=prompt,
                history="",
                flag=1,
                temperature=0.4,
            )
            content = str(content or "").strip() or candidate_message or "任务已完成。"

            result_payload = {
                "content": content,
                "data_block_ids": selected_ids,
                "data_sources": data_sources,
            }
            return self._build_agent_response(
                success=True,
                message=content,
                steps=[],
                source="final_answer",
                result=result_payload,
                response_state=response_state,
            )
        except Exception as e:
            fallback_text = candidate_message or "I could not finish that step cleanly. Please repeat the request."
            result_payload = {
                "error": str(e),
                "content": fallback_text,
                "data_block_ids": selected_ids,
            }
            return self._build_agent_response(
                success=False,
                message=fallback_text,
                steps=[],
                source="final_answer",
                result=result_payload,
                response_state=response_state,
            )
    @staticmethod
    def _retrieval_result_refs(result: Dict[str, Any]) -> tuple[List[int], List[str]]:
        payload = result.get("result") if isinstance(result.get("result"), dict) else {}
        block_ids: List[int] = []
        file_names: List[str] = []
        task_out = extract_task_out(result)
        if task_out is not None:
            block_ids.extend(task_out.next_context.append_block_ids)
            block_ids.extend(task_out.lineage.produced_block_ids)
            file_names.extend(task_out.next_context.append_file_names)
            file_names.extend(task_out.artifacts.file_names)
        block_ids.extend(TaskProcessor._normalize_block_ids(payload.get("data_block_ids") or []))
        file_names.extend(normalize_text_list(payload.get("file_names") or []))
        return TaskProcessor._normalize_block_ids(block_ids), normalize_text_list(file_names)

    def _session_memory(self, task_plan: Dict[str, Any], user_input: str) -> Dict[str, Any]:
        del user_input
        params = task_plan.get("params") if isinstance(task_plan.get("params"), dict) else {}
        action = str(params.get("operation") or "read").strip().lower()
        requested_ref = str(params.get("file_ref") or "").strip()
        reference = requested_ref
        is_default_note = not reference
        try:
            if reference == "meeting" and action in {"read", "save"}:
                from server.app.core_tool.delegate_agent.meeting import supervisor_channel

                text = str(params.get("text") or "").strip() if action == "save" else ""
                if action == "save" and not text:
                    raise ValueError("请输入要发送的频道消息")
                content = supervisor_channel(self.current_conversation_id, text)
                return self._build_agent_response(
                    success=True, message=content, source="session_memory",
                    result={"file_ref": reference},
                )
            from server.app.core_tool.core.supervisor_library import (
                conversation_note_ref,
                ensure_conversation_note,
                read_conversation_note,
                read_library_file,
                save_library_file,
            )

            if is_default_note:
                reference = conversation_note_ref(self.current_conversation_id)
                ensure_conversation_note(self.current_conversation_id)
            if action == "save":
                save_library_file(reference, str(params.get("text") or ""))
                return self._build_agent_response(
                    success=True, message=f"已保存 {reference}", source="session_memory",
                    result={"file_ref": reference},
                )
            if action == "read":
                if is_default_note:
                    content = read_conversation_note(self.current_conversation_id, max_chars=12000)
                    title = "当前会话默认笔记"
                else:
                    content = read_library_file(reference)
                    title = reference
                if not content.strip():
                    return self._build_agent_response(
                        success=True,
                        message=f"{title}为空。",
                        source="session_memory",
                        result={"file_ref": reference, "data_block_ids": []},
                    )
                block_id = self.data_manager.add_data(
                    content, data_type="document", source="session_memory",
                    metadata={
                        "skip_llm_summary": True,
                        "summary_override": f"{title}（读取快照） · {content[:120]}",
                    },
                )
                return self._build_agent_response(
                    success=True, message=f"已读取 {title}，正文在资料块 #{block_id}。",
                    source="session_memory", result={"data_block_ids": [block_id]},
                )
            raise ValueError("operation 只支持 read 或 save")
        except Exception as exc:
            return self._build_agent_response(
                success=False,
                message=str(exc),
                source="session_memory",
            )

    def _memory_search(self, task_plan: Dict[str, Any], user_input: str) -> Dict[str, Any]:
        """Search long-term facts only; conversation/time data is a separate tool."""
        from server.app.core_tool.knowledge_agent.service import knowledge_agent_service

        params = task_plan.get("params", {}) or {}
        query_text = str(params.get("query") or user_input or "").strip()
        context_block_ids = self._resolve_module_block_ids("memory_search", query_text)
        knowledge_anchors = self._build_knowledge_anchors(
            query_text,
            context_block_ids,
            self._get_context_file_names(),
        )
        task_input = self._build_task_input(
            route="memory_search",
            query=query_text,
            goal="",
            source_block_ids=context_block_ids,
            module_args={
                "intent_hint": "",
                "anchors": knowledge_anchors,
                "query_profile": dict(
                    (getattr(self, "_context_scout", {}) or {}).get("query_profile") or {}
                ),
            },
        )
        try:
            result = knowledge_agent_service.run_sync(
                query_text,
                task_input=task_input,
                data_manager=self.data_manager,
                session_id=self.current_session_id or None,
                conversation_id=self.current_conversation_id or None,
                intent_hint=None,
            )
        except Exception as e:
            logger.exception("memory search failed for query=%s", query_text[:200])
            return self._build_agent_response(
                success=False,
                message=f"Memory search failed: {str(e)}",
                steps=[],
                source="memory_search",
                result={"error": str(e)},
            )

        # Past engineering/task experience is not a fact row.  Attach reviewed
        # project experience cards to the same memory_search result so the
        # supervisor has one place to look for preferences, facts and prior work.
        try:
            from server.app.core_tool.project_memory import project_memory_service

            cards = project_memory_service.retrieve_related_task_experience(
                query_text,
                project_id=self.current_conversation_id or "",
                project_profile={"functional_scope": query_text, "user_goal": query_text},
                limit=4,
                sync_index=False,
            )
        except Exception:
            logger.debug("project experience recall failed", exc_info=True)
            cards = []
        if cards:
            compact_cards = []
            for card in cards:
                if not isinstance(card, dict):
                    continue
                experience = card.get("experience_card") if isinstance(card.get("experience_card"), dict) else {}
                compact_cards.append({
                    "title": str(experience.get("title") or card.get("task_title") or "历史经验"),
                    "domain": str(experience.get("domain_label") or ""),
                    "applicable_when": str(experience.get("applicable_when") or ""),
                    "recommended_practice": str(experience.get("recommended_practice") or card.get("content") or ""),
                    "risk_boundary": str(experience.get("risk_boundary") or ""),
                    "project": str(card.get("project_title") or ""),
                    "task": str(card.get("task_title") or ""),
                    "scope": str(card.get("source_label") or ""),
                    "score": card.get("score"),
                })
            result_payload = result.get("result") if isinstance(result, dict) else {}
            if not isinstance(result_payload, dict):
                result_payload = {}
                if isinstance(result, dict):
                    result["result"] = result_payload
            block_ids = self._normalize_block_ids(result_payload.get("data_block_ids") or [])
            if self.data_manager is not None:
                summary_override = f"历史工程/任务经验：命中 {len(compact_cards)} 条；来自本项目或相似项目。"
                block_ids.append(
                    self.data_manager.add_data(
                        compact_cards,
                        data_type="experience_cards",
                        source="memory_search.experience",
                        metadata={"skip_llm_summary": True, "summary_override": summary_override},
                    )
                )
            result_payload["data_block_ids"] = block_ids
            result_payload["experience_cards"] = compact_cards
            if isinstance(result, dict):
                result["success"] = True
                extra = f"另命中 {len(compact_cards)} 条历史工程/任务经验。"
                base_message = str(result.get("message") or "").strip()
                if base_message.lower() in {"", "none", "no relevant memory found.", "未检索到可用资料。"}:
                    result["message"] = extra
                else:
                    result["message"] = f"{base_message} {extra}"
        return result

    def _memory_timeline(self, task_plan: Dict[str, Any], user_input: str) -> Dict[str, Any]:
        """Plan a bounded time query, then read only the relevant records.

        The supervisor supplies only the question and an optional broad range.
        Time specificity, cross-conversation scope, keywords, clock, and record
        kinds are all derived here.
        """
        from server.app.core_tool.knowledge_agent.query_planner import plan_timeline_query
        from server.app.core_tool.knowledge_agent.time_data import KIND_LABELS, TIMELINE_KINDS, search_time_data

        params = task_plan.get("params", {}) or {}
        query_text = str(params.get("query") or user_input or "").strip()
        range_text = str(params.get("range") or "").strip()
        try:
            plan = plan_timeline_query(query_text, range_text=range_text)
        except Exception:
            logger.exception("timeline query planning failed")
            return self._build_agent_response(
                success=False,
                message="时间查询规划失败，请补充更明确的时间范围和关注点。",
                steps=[],
                source="memory_timeline",
                result={"error": "timeline_planning_failed"},
            )

        scope = plan.scope if plan.scope in {"current", "all"} else "current"
        conversation_id = None if scope == "all" else (
            getattr(self, "_history_conversation_id", "") or self.current_conversation_id or None
        )
        records: List[Dict[str, Any]] = []
        warnings: List[str] = []
        subquery_payloads: List[Dict[str, Any]] = []
        seen_records: set[tuple[str, str, str]] = set()
        seen_warnings: set[str] = set()

        def remember_warnings(items: List[str]) -> None:
            for item in items:
                text = str(item or "").strip()
                if text and text not in seen_warnings:
                    seen_warnings.add(text)
                    warnings.append(text)

        for subquery in plan.subqueries:
            if subquery.keywords and subquery.kinds:
                attempts = [
                    ("primary", subquery.kinds, subquery.keywords),
                    ("drop_keywords", subquery.kinds, []),
                    ("drop_kinds", [], subquery.keywords),
                ]
            elif subquery.keywords:
                attempts = [("primary", subquery.kinds, subquery.keywords)]
            else:
                attempts = [("primary", subquery.kinds, [])]

            chosen_records: List[Dict[str, Any]] = []
            chosen_attempt = "primary"
            for attempt_name, attempt_kinds, attempt_keywords in attempts:
                try:
                    payload = search_time_data(
                        start_date=plan.start_date.isoformat(),
                        end_date=plan.end_date.isoformat(),
                        kinds=attempt_kinds,
                        keywords=attempt_keywords,
                        clock=subquery.clock,
                        conversation_id=conversation_id,
                    )
                except Exception as exc:
                    remember_warnings([f"timeline subquery failed: {exc}"])
                    continue
                remember_warnings(list(payload.get("warnings") or []))
                if payload.get("records"):
                    chosen_records = list(payload.get("records") or [])
                    chosen_attempt = attempt_name
                    break

            subquery_payloads.append({
                "keywords": list(subquery.keywords),
                "kinds": list(subquery.kinds),
                "clock": subquery.clock,
                "count": len(chosen_records),
                "attempt": chosen_attempt,
            })
            if chosen_records and chosen_attempt != "primary":
                remember_warnings([
                    "子查询「{label}」未直接命中，已放宽条件。".format(
                        label=" ".join(subquery.keywords) or "、".join(subquery.kinds) or "时间范围"
                    )
                ])
            for record in chosen_records:
                if not isinstance(record, dict):
                    continue
                key = (
                    str(record.get("kind") or record.get("source") or ""),
                    str(record.get("time") or ""),
                    str(record.get("record_id") or record.get("text") or ""),
                )
                if key in seen_records:
                    continue
                seen_records.add(key)
                records.append(record)

        records.sort(key=lambda item: (str(item.get("time") or ""), str(item.get("kind") or "")))
        total_records = len(records)
        if total_records > 80:
            records = records[-80:]
            remember_warnings([f"命中 {total_records} 条时间记录，已保留最近的 80 条。"])

        kind_counts: Dict[str, int] = {}
        for kind in TIMELINE_KINDS:
            count = sum(1 for item in records if str(item.get("kind") or "") == kind)
            if count:
                kind_counts[kind] = count
        structured_count = sum(
            1 for item in records if str(item.get("kind") or "") != "dialogue"
        )
        dialogue_count = sum(
            1 for item in records if str(item.get("kind") or "") == "dialogue"
        )
        date_label = (
            plan.start_date.isoformat()
            if plan.start_date == plan.end_date
            else f"{plan.start_date.isoformat()} ~ {plan.end_date.isoformat()}"
        )
        parts = [
            f"{KIND_LABELS.get(kind, kind)} {count} 条"
            for kind, count in kind_counts.items()
        ]
        summary = (
            f"时间查询 {date_label}：{'，'.join(parts)}。"
            if parts
            else f"时间查询 {date_label}：没有命中相关记录。"
        )
        if warnings:
            summary += " 提示：" + "；".join(warnings[:2])
        payload = {
            "query": query_text,
            "range": range_text,
            "start_date": plan.start_date.isoformat(),
            "end_date": plan.end_date.isoformat(),
            "scope": scope,
            "scope_reason": plan.scope_reason,
            "subqueries": subquery_payloads,
            "records": records,
            "kind_counts": kind_counts,
            "structured_count": structured_count,
            "dialogue_count": dialogue_count,
            "warnings": warnings,
            "summary": summary,
        }
        block_ids: List[int] = []
        if records and self.data_manager is not None:
            block_ids.append(
                self.data_manager.add_data(
                    records,
                    data_type="memory_timeline",
                    source="memory_timeline",
                    metadata={
                        "skip_llm_summary": True,
                        "summary_override": summary,
                        "start_date": plan.start_date.isoformat(),
                        "end_date": plan.end_date.isoformat(),
                        "scope": scope,
                        "scope_reason": plan.scope_reason,
                        "subqueries": subquery_payloads,
                    },
                )
            )
        payload["data_block_ids"] = block_ids
        return self._build_agent_response(
            success=bool(records),
            message=summary,
            steps=[{
                "action": "timeline_plan",
                "scope": scope,
                "scope_reason": plan.scope_reason,
                "subqueries": subquery_payloads,
            }],
            source="memory_timeline",
            result=payload,
        )

    def _schedule(self, task_plan: Dict[str, Any], user_input: str) -> Dict[str, Any]:
        """Create or adjust a personal schedule or planned supervisor wake."""
        from server.app.core_tool.core.schedule_tool import infer_kind, run as run_schedule

        params = dict(task_plan.get("params", {}) or {})
        query_text = str(params.get("query") or task_plan.get("query") or user_input or "").strip()
        # Calendar parsing should not depend on the planner preserving every
        # punctuation mark in a relative-time expression.
        params["source_text"] = str(user_input or query_text).strip()
        params["origin_conversation_id"] = str(self.current_conversation_id or "").strip()
        kind = infer_kind(params.get("kind") or task_plan.get("kind"), query_text)

        result = run_schedule(kind, query_text, params)
        success_flag = bool(result.get("success", False)) if isinstance(result, dict) else bool(result)
        content = ""
        if isinstance(result, dict):
            content = str(result.get("message") or result.get("content") or "")
        return self._build_agent_response(
            success=success_flag,
            message=content or ("日程已处理。" if success_flag else "日程处理失败。"),
            steps=[],
            source="schedule",
            result=result if isinstance(result, dict) else {"value": result, "kind": kind},
        )

    def _role_builder(self, task_plan: Dict[str, Any], user_input: str) -> Dict[str, Any]:
        """Guide a multi-turn role interview and create a Workbench profile."""
        from server.app.core_tool.core.role_builder_tool import author_role, role_draft_store, run as run_role_builder
        from server.app.core_tool.delegate_agent.agent_threads import conversation_agent_store

        if not getattr(self, "_persist_blocks_allowed", True):
            return self._build_agent_response(
                success=False, message="请在主管对话中发起角色设计。", source="role_builder"
            )
        params = dict(task_plan.get("params", {}) or {})
        operation = str(
            params.get("operation")
            or task_plan.get("operation")
            or "begin"
        ).strip().lower()
        role_spec = params.get("role_spec")
        if not isinstance(role_spec, dict):
            role_spec = task_plan.get("role_spec")
        if not isinstance(role_spec, dict):
            role_spec = {}
        draft_key = self._role_design_key()
        active = bool(role_draft_store.get_record(draft_key))
        if operation in {"begin", "restart"} or (operation != "cancel" and not active):
            if operation == "restart":
                role_draft_store.clear(draft_key)
            block_id = self._pin_role_design_skill()
            role_draft_store.update(draft_key, {})
            return self._build_agent_response(
                success=True,
                message=f"ROLE_SKILL_LOADED：已完整加载并置顶角色设计 Skill，资料块 [{block_id}]。",
                source="role_builder",
                result={"operation": "begin", "skill_block_id": block_id},
            )
        if operation not in {"refine", "author", "create", "cancel"}:
            return self._build_agent_response(success=False, message="不支持的角色创建操作。", source="role_builder")
        conversation_id = str(self.current_conversation_id or "")
        if operation == "author":
            result = author_role(draft_key)
        else:
            legacy_workspace = ""
            if operation == "create" and role_draft_store.get_record(draft_key).get("package_id"):
                legacy_workspace = conversation_agent_store.get_conversation_workspace(conversation_id)
            result = run_role_builder(
                operation,
                role_spec,
                draft_key=draft_key,
                workspace=legacy_workspace,
                conversation_id=conversation_id,
            )
        success_flag = bool(result.get("success", False)) if isinstance(result, dict) else False
        message = str(result.get("message") or "") if isinstance(result, dict) else ""
        if operation == "cancel" or (success_flag and result.get("result", {}).get("created")):
            self._unpin_role_design_skill()
        return self._build_agent_response(
            success=success_flag,
            message=message or ("角色设置已处理。" if success_flag else "角色设置失败。"),
            steps=[],
            source="role_builder",
            result=result.get("result", {}) if isinstance(result, dict) else {},
        )

    @staticmethod
    def _delegate_result_block_text(
        operation: str,
        result: Dict[str, Any],
        query_text: str,
    ) -> tuple[str, str]:
        payload = result.get("result") if isinstance(result.get("result"), dict) else {}
        package_id = str(payload.get("package_id") or result.get("package_id") or "").strip()
        if operation == "consult":
            content = str(payload.get("synthesis") or result.get("message") or "").strip()
            return content, f"咨询建议：{str(query_text or '').strip()[:80]}"

        capsule = payload.get("result_capsule") if isinstance(payload.get("result_capsule"), dict) else {}
        lines = []
        status = str(capsule.get("status") or payload.get("status") or "").strip()
        summary = str(capsule.get("summary") or result.get("message") or "").strip()
        if summary:
            lines.append(summary)
        if status:
            lines.append("状态：" + status)
        if package_id:
            lines.append("任务包：" + package_id)
        executor = str(payload.get("executor") or result.get("executor") or "").strip().lower()
        if executor == "toolkit":
            work_dir = str(payload.get("work_dir") or "").strip()
            if work_dir:
                lines.append("工作目录：" + work_dir)
            history_items = [
                str(item.get("summary") or item.get("tool_name") or item.get("name") or "").strip()
                for item in list(payload.get("execution_history") or [])[-5:]
                if isinstance(item, dict)
            ]
            history_text = "；".join(item for item in history_items if item)
            if history_text:
                lines.append("执行步骤：" + history_text[:600])
            toolkit_files = [
                str(item).strip()
                for item in (
                    payload.get("file_names")
                    or payload.get("result", {}).get("file_names")
                    or []
                )
                if str(item).strip()
            ][:8]
            if toolkit_files:
                lines.append("文件：" + "；".join(toolkit_files))
        for label, key, limit in (
            ("产物", "artifacts", 12),
            ("验证", "verification", 8),
            ("阻塞", "blockers", 8),
        ):
            values = [str(item).strip() for item in capsule.get(key) or [] if str(item).strip()]
            if values:
                lines.append(label + "：" + "；".join(values[:limit]))
        if operation == "audit":
            audit_status = str(payload.get("status") or status or "").strip()
            issues = payload.get("issues") or payload.get("findings") or payload.get("problems") or []
            if audit_status and not status:
                lines.append("审计状态：" + audit_status)
            if issues:
                lines.append("审计发现：" + json.dumps(issues, ensure_ascii=False, default=str)[:6000])
        content = "\n".join(line for line in lines if line).strip()
        label = "审计结果" if operation == "audit" else "执行结果"
        brief = summary[:100] or status or str(query_text or "").strip()[:100]
        return content, f"{label}：{brief}"

    def _register_delegate_result_block(
        self,
        *,
        operation: str,
        result: Dict[str, Any],
        query_text: str,
    ) -> None:
        if operation not in {"execute", "consult", "audit"} or not isinstance(result, dict):
            return
        payload = result.get("result") if isinstance(result.get("result"), dict) else {}
        capsule = payload.get("result_capsule") if isinstance(payload.get("result_capsule"), dict) else {}
        if operation != "consult" and not capsule and not result.get("success"):
            return
        content, summary = self._delegate_result_block_text(operation, result, query_text)
        if not content:
            return
        block_id = self.data_manager.add_data(
            content,
            data_type=("consultation" if operation == "consult" else f"delegate_{operation}_result"),
            source=f"delegate_agent.{operation}",
            metadata={
                "skip_llm_summary": True,
                "summary_override": summary,
                "result_block": True,
                "module": "delegate_agent",
                "operation": operation,
                "created_turn_seq": self._context_turn_seq,
                "last_touched_turn_seq": self._context_turn_seq,
                "package_id": str(payload.get("package_id") or result.get("package_id") or ""),
                "cli_run_id": str(payload.get("cli_run_id") or ""),
            },
        )
        updated_payload = dict(payload)
        updated_payload["operation"] = operation
        existing_ids = self._normalize_block_ids(updated_payload.get("data_block_ids") or [])
        updated_payload["data_block_ids"] = [block_id] + [item for item in existing_ids if item != block_id]
        result["result"] = updated_payload

    def _delegate_agent(self, task_plan: Dict[str, Any], user_input: str) -> Dict[str, Any]:
        """Hand off an objective to the CLI-selecting scheduler middle layer."""
        from server.app.core_tool.delegate_agent.service import delegate_agent_service

        parallel_items = task_plan.get("parallel")
        if isinstance(parallel_items, list) and parallel_items:
            return self._delegate_agent_batch(parallel_items, user_input)

        params = task_plan.get("params", {}) or {}
        operation = str(
            params.get("operation") or task_plan.get("operation") or "execute"
        ).strip().lower()
        if operation not in {"execute", "consult", "audit"}:
            operation = "execute"
        if operation == "consult":
            consultation_count = sum(
                1
                for item in self.think_pool
                if str(item.get("tool") or "") == "delegate_agent"
                and str(item.get("operation") or "").strip().lower() == "consult"
            )
            # The current plan is already in think_pool when execution begins.
            if consultation_count > 1:
                return {
                    "success": False,
                    "message": "本轮已经完成或尝试过一次咨询；请基于现有建议作出调度决定，不重复开启讨论组。",
                    "steps": [],
                    "source": "delegate_agent.consultation",
                    "result": {"operation": "consult", "duplicate_blocked": True},
                }
        query_text = (
            params.get("query")
            or task_plan.get("query")
            or user_input
        )

        selected_ids = self._resolve_module_block_ids("delegate_agent", query_text)
        package_id = str(params.get("package_id") or "").strip()
        raw_package_for_match = params.get("package") if isinstance(params.get("package"), dict) else {}
        current_package_title = str(
            raw_package_for_match.get("title")
            or raw_package_for_match.get("user_goal")
            or ""
        ).strip()
        if operation == "execute" and not package_id and current_package_title:
            # The supervisor sometimes re-states the same goal as a new package
            # instead of continuing.  Reuse the completed package by identity so
            # the per-package audit-before-second-execute budget cannot be
            # bypassed by accidentally creating a duplicate package.
            for prior in reversed(self.think_pool[:-1]):
                prior_title = str(prior.get("package_title") or "").strip()
                prior_pkg = str(prior.get("package_id") or "").strip()
                if (
                    prior_pkg
                    and prior_title == current_package_title
                    and str(prior.get("operation") or "").strip().lower() == "execute"
                ):
                    package_id = prior_pkg
                    params["package_id"] = prior_pkg
                    break

        # Per-turn package budget: execute once, audit before a second execute,
        # at most two executes and two audits for one package in one user turn.
        if package_id:
            # The current plan was appended just before this handler; the
            # budget must count only completed prior steps, not itself.
            prior = [
                item for item in self.think_pool[:-1]
                if str(item.get("tool") or "") == "delegate_agent"
                and str(item.get("package_id") or "") == package_id
            ]
            execute_steps = [
                index for index, item in enumerate(prior)
                if str(item.get("operation") or "").strip().lower() == "execute"
                and item.get("success") is True
            ]
            audit_steps = [
                index for index, item in enumerate(prior)
                if str(item.get("operation") or "").strip().lower() == "audit"
                and item.get("success") is True
            ]
            if operation == "execute":
                if len(execute_steps) >= 2:
                    self._note_package_action(
                        package_id,
                        action="final",
                        reason="执行配额已用完：只能把审计结论与下一步意见交给用户。",
                    )
                    return {
                        "success": False,
                        "message": "同一轮任务中该任务包最多执行两次；已用完执行配额，请把审计结论和下一步意见交给用户。",
                        "steps": [],
                        "source": "delegate_agent.package_budget",
                        "result": {
                            "operation": "execute",
                            "budget_blocked": True,
                            "package_id": package_id,
                            "max_execute": 2,
                        },
                    }
                if len(execute_steps) == 1 and not any(
                    index > execute_steps[0] for index in audit_steps
                ):
                    self._note_package_action(
                        package_id,
                        action="audit",
                        reason="该包本轮已执行一次：下一步只能先审计，再决定要不要修。",
                    )
                    return {
                        "success": False,
                        "message": "该任务包本轮已执行一次；继续修改前必须先调用 operation=audit，查看审计结论后再执行一次。",
                        "steps": [],
                        "source": "delegate_agent.package_budget",
                        "result": {
                            "operation": "execute",
                            "budget_blocked": True,
                            "package_id": package_id,
                            "requires_audit": True,
                        },
                    }
            if operation == "audit":
                if len(audit_steps) >= 2:
                    self._note_package_action(
                        package_id,
                        action="final",
                        reason="审计已达两次：只能把结论交给用户。",
                    )
                    return {
                        "success": False,
                        "message": "同一轮任务中该任务包最多审计两次；请把已有审计结论和下一步意见交给用户。",
                        "steps": [],
                        "source": "delegate_agent.package_budget",
                        "result": {
                            "operation": "audit",
                            "budget_blocked": True,
                            "package_id": package_id,
                            "max_audit": 2,
                        },
                    }
                # Auditing unchanged artifacts proves nothing and burns the
                # re-audit quota.  A second audit must follow a new execution.
                if audit_steps and (
                    not execute_steps or max(execute_steps) < max(audit_steps)
                ):
                    return {
                        "success": False,
                        "message": (
                            "上一次审计之后没有新的执行；对没改过的产物复审没有意义。"
                            "请直接 final_answer 汇报已有的审计结论和下一步意见。"
                        ),
                        "steps": [],
                        "source": "delegate_agent.package_budget",
                        "result": {
                            "operation": "audit",
                            "budget_blocked": True,
                            "requires_final": True,
                            "package_id": package_id,
                            "reason": "audit_without_new_execution",
                        },
                    }
        # A successful continuation of the same package with the same query is
        # complete; do not let the supervisor re-dispatch it until max rounds.
        if operation == "execute" and package_id:
            for prior in reversed(self.think_pool):
                if (
                    str(prior.get("tool") or "") == "delegate_agent"
                    and str(prior.get("operation") or "").strip().lower() == "execute"
                    and str(prior.get("package_id") or "") == package_id
                    and str(prior.get("query") or "").strip() == str(query_text or "").strip()
                    and prior.get("success") is True
                ):
                    return {
                        "success": True,
                        "message": (
                            "该任务包本轮已成功执行；不要重复派单，直接进行验收/审计或交付。"
                        ),
                        "steps": [],
                        "source": "delegate_agent.duplicate_guard",
                        "result": {
                            "operation": "execute",
                            "duplicate_blocked": True,
                            "package_id": package_id,
                        },
                    }

        # A continuation only sends package_id + this turn's query.  The
        # stable contract is loaded from disk by DelegateAgentService.
        context_files = normalize_text_list(self._get_context_file_names())
        # Prefer original user utterance for goal when supervisor expanded query is long.
        user_goal_seed = str(user_input or "").strip() or str(query_text or "").strip()
        raw_package = params.get("package")
        if operation == "consult":
            raw_consult_context = params.get("consult_context")
            confirmed_task_package = (
                normalize_confirmed_task_package(
                    raw_consult_context,
                    fallback_query=user_goal_seed,
                )
                if isinstance(raw_consult_context, dict) and raw_consult_context
                else {}
            )
        elif package_id and operation == "execute":
            confirmed_task_package = {}
        else:
            confirmed_task_package = merge_confirmed_task_package(
                raw_package,
                fallback_query=user_goal_seed,
                goal="",
                extra_file_names=context_files,
            )
        # If model filled package, still prefer short user goal when package goal is empty.
        if confirmed_task_package and not str(confirmed_task_package.get("user_goal") or "").strip():
            confirmed_task_package["user_goal"] = user_goal_seed
        # Keep query as package goal for executors; long think stays in background.
        if (
            not package_id
            and user_goal_seed
            and len(str(query_text or "")) > max(len(user_goal_seed) * 2, 200)
        ):
            # Expanded supervisor query → requirements note, not selection-primary text.
            reqs = list(confirmed_task_package.get("requirements") or [])
            expanded = str(query_text or "").strip()
            if expanded and expanded not in reqs:
                reqs.insert(0, expanded)
                confirmed_task_package["requirements"] = reqs[:12]
            query_text = str(confirmed_task_package.get("user_goal") or user_goal_seed)

        context: Dict[str, Any] = {}
        delegate_request = {"operation": operation}
        requested_agent = str(params.get("agent") or "").strip()
        if requested_agent and operation in {"execute", "consult"}:
            delegate_request["agent"] = requested_agent
        if bool(params.get("toolkit_direct")) and operation == "execute":
            delegate_request["toolkit_direct"] = True
        if package_id and operation in {"execute", "audit"}:
            delegate_request["package_id"] = package_id
        elif confirmed_task_package:
            delegate_request["package"] = confirmed_task_package
        if operation == "consult":
            context["read_only"] = True
            consult_kind = str(params.get("consult_kind") or "plan").strip().lower()
            delegate_request["consult_kind"] = (
                consult_kind if consult_kind in {"plan", "capability"} else "plan"
            )
            # No named agent means "ask the roster": bidding fans the same brief
            # out to the schedulable CLIs.  Naming one keeps it a single consult.
            if not requested_agent or bool(params.get("bid")):
                delegate_request["bid"] = True

        # Bind scheduler records to the steward system conversation.
        conv_id = str(getattr(self, "current_conversation_id", "") or "").strip()
        if conv_id:
            context["conversation_id"] = conv_id
            context.setdefault("system_conversation_id", conv_id)

        # One-shot conversation skills: only this turn's execute delegation gets
        # the skill line; consume it immediately so later turns stay clean.
        turn_meta = getattr(self, "_turn_message_meta", {}) or {}
        turn_skills = [str(item).strip() for item in (turn_meta.get("skills") or []) if str(item).strip()]
        if operation == "execute" and turn_skills:
            try:
                from server.app.core_tool.file.conversation_skills import (
                    build_skill_prompt,
                    record_delivery,
                )

                skill_prompt = build_skill_prompt(
                    conv_id,
                    turn_skills,
                    str(turn_meta.get("skill_note") or ""),
                )
                if skill_prompt:
                    delegate_request["skill_prompt"] = skill_prompt
                    target_agent = str(turn_meta.get("skill_target") or "").strip()
                    if target_agent and not delegate_request.get("agent"):
                        delegate_request["agent"] = target_agent
                    record_delivery(conv_id, turn_skills, target_agent or "auto")
            except Exception:
                logger.debug("conversation skill prompt build failed", exc_info=True)
            turn_meta["skills"] = []
            self._turn_message_meta = turn_meta

        if operation == "audit":
            if not package_id:
                return {
                    "success": False,
                    "message": "审计需要指定 package_id：先确定要审的任务包，再调用 operation=audit。",
                    "steps": [],
                    "source": "delegate_agent.audit",
                    "result": {"operation": "audit", "error": "package_id_required"},
                }
            from server.app.core_tool.delegate_agent.agent_threads import conversation_agent_store
            from server.app.core_tool.delegate_agent.task_packages import stable_task_package_store

            workspace_text = str(conversation_agent_store.get_conversation_workspace(conv_id) or "").strip()
            try:
                disk = stable_task_package_store.audit_snapshot(workspace_text, package_id, conv_id)
            except (OSError, ValueError) as exc:
                return self._build_agent_response(success=False, message=str(exc), source="delegate_agent.audit")
            package_state = disk["package_state"]
            artifacts = [str(Path(workspace_text) / name) for name in package_state["artifacts"]]
            contract = disk.get("contract") if isinstance(disk.get("contract"), dict) else {}
            delegate_request["audit_target"] = {
                "package_id": package_id,
                "task_dir": str(disk.get("task_dir") or ""),
                "title": str(disk.get("title") or ""),
                "functional_scope": str(disk.get("functional_scope") or ""),
                "user_goal": str(disk.get("goal") or contract.get("user_goal") or ""),
                "requirements": list(contract.get("requirements") or disk.get("requirements") or []),
                "success_criteria": list(
                    contract.get("success_criteria") or disk.get("success_criteria") or []
                ),
                "constraints": list(contract.get("constraints") or disk.get("constraints") or []),
                "artifacts": artifacts,
                "module_workspace": workspace_text,
                "latest_result": str(package_state.get("summary") or "").strip()[:2000],
            }

        task_input = self._build_task_input(
            route="delegate_agent",
            query=query_text,
            goal="",
            source_block_ids=selected_ids,
            constraints={
                "work_dir": context.get("work_dir"),
                "network_enabled": context.get("network_enabled"),
                "read_only": context.get("read_only"),
                "max_steps": context.get("max_steps"),
            },
            runtime_context=context,
            include_recent_history=True,
            confirmed_task_package=confirmed_task_package,
        )
        # Ensure TaskIn.meta also carries conversation for scheduler indexing.
        if isinstance(task_input, dict) and conv_id:
            meta = task_input.get("meta") if isinstance(task_input.get("meta"), dict) else {}
            meta = dict(meta)
            meta["conversation_id"] = conv_id
            task_input["meta"] = meta

        result = delegate_agent_service.run_sync(
            task=query_text,
            task_input=task_input,
            request=delegate_request,
            context=context,
            data_manager=self.data_manager,
        )
        if operation == "execute" and isinstance(result, dict) and self.think_pool:
            result_payload = result.get("result") if isinstance(result.get("result"), dict) else {}
            result_package_id = str(
                result.get("package_id")
                or result_payload.get("package_id")
                or params.get("package_id")
                or ""
            ).strip()
            if result_package_id:
                self.think_pool[-1]["package_id"] = result_package_id
        if operation == "audit" and isinstance(result, dict):
            audit_result = result.get("result") if isinstance(result.get("result"), dict) else {}
            if result.get("success") and audit_result.get("status") in {"pass", "needs_fix", "blocked"}:
                try:
                    valid = stable_task_package_store.record_audit(
                        workspace_text, package_id, conv_id, disk, audit_result
                    )
                    if not valid:
                        raise ValueError("审计期间任务包或产物已变化，请重新审计。")
                except (OSError, ValueError) as exc:
                    result = self._build_agent_response(success=False, message=str(exc), source="delegate_agent.audit")
                    audit_result = {}
            if result.get("success"):
                self._clear_package_action(package_id)
            # The budget closing text must be able to quote the verdict, so keep
            # the structured status next to the human-readable outcome.
            audit_status = str(audit_result.get("status") or "").strip().lower()
            if audit_status and self.think_pool:
                self.think_pool[-1]["audit_status"] = audit_status
            if result.get("success") and audit_status:
                try:
                    from server.app.core_tool.project_memory import project_memory_service

                    project_memory_service.record_audit_result(
                        conversation_id=str(conv_id or ""),
                        package_id=str(package_id or params.get("package_id") or ""),
                        audit=audit_result,
                        target=delegate_request.get("audit_target")
                        if isinstance(delegate_request.get("audit_target"), dict)
                        else {},
                        agent_slot_id=str(params.get("agent") or ""),
                    )
                except Exception:
                    logger.debug("project audit node recording failed", exc_info=True)
        try:
            self._register_delegate_result_block(
                operation=operation,
                result=result,
                query_text=query_text,
            )
        except Exception:
            logger.debug("delegate result block registration failed", exc_info=True)
        return result

    def _note_package_action(self, package_id: str, *, action: str, reason: str) -> None:
        """Pin the only allowed next step for one package after a guard blocks."""
        pid = str(package_id or "").strip()
        if not pid:
            return
        self.package_next_actions[pid] = {
            "action": str(action or "").strip().lower(),
            "reason": str(reason or "").strip()[:160],
        }

    def _clear_package_action(self, package_id: str) -> None:
        self.package_next_actions.pop(str(package_id or "").strip(), None)

    def _render_package_actions(self) -> str:
        """Header naming the one allowed next step per blocked package."""
        if not self.package_next_actions:
            return ""
        lines = ["【本轮约束（按任务包，只约束该包，不影响其他包）】"]
        for package_id, item in self.package_next_actions.items():
            action = str(item.get("action") or "").strip().lower()
            if action == "audit":
                lines.append(
                    f"- {package_id}：下一步只能 delegate_agent operation=audit "
                    f"package_id={package_id}；不要重派执行，也不要跳过审计直接收口。"
                )
            elif action == "final":
                lines.append(
                    f"- {package_id}：该包配额已用完，只能写进 final_answer 交给用户，不要再派该包。"
                )
        return "\n".join(lines)

    def _delegate_agent_batch(
        self, items: List[Dict[str, Any]], user_input: str
    ) -> Dict[str, Any]:
        """Dispatch several independent new packages at the same time.

        Only fresh packages reach here (the parser rejects continuations and
        non-execute operations), so there is no per-package budget to consult:
        each item is its own package and its own agent slot.
        """
        from server.app.core_tool.delegate_agent.service import delegate_agent_service

        conversation_id = str(getattr(self, "current_conversation_id", "") or "").strip()
        context_files = normalize_text_list(self._get_context_file_names())
        user_goal_seed = str(user_input or "").strip()
        # Parallel packages must not pile onto one CLI: the first item keeps the
        # capability ranking, later items rotate through the remaining roster.
        providers_cfg: Dict[str, Any] = {}
        try:
            from server.app.core_tool.delegate_agent.config import (
                DelegateAgentConfigStore,
                schedulable_provider_configs,
            )

            providers_cfg = schedulable_provider_configs(DelegateAgentConfigStore().load())
        except Exception:
            providers_cfg = {}
        roster = [str(name) for name in providers_cfg]

        def _pick_agent(query_text: str, used: set[str]) -> str:
            if not roster:
                return ""
            order: List[str] = []
            try:
                from server.app.core_tool.delegate_agent.local_selection import (
                    resolve_local_provider_order,
                )

                order, _meta = resolve_local_provider_order(
                    task_text=query_text,
                    providers=providers_cfg,
                )
            except Exception:
                order = []
            for name in list(order) + [item for item in roster if item not in order]:
                if name in providers_cfg and name not in used:
                    return name
            return ""

        assigned_agents: set[str] = set()
        specs: List[Dict[str, Any]] = []
        for item in items[:MAX_PARALLEL_PACKAGES]:
            params = item.get("params") if isinstance(item.get("params"), dict) else {}
            query_text = str(params.get("query") or item.get("query") or user_goal_seed).strip()
            raw_package = params.get("package") if isinstance(params.get("package"), dict) else {}
            confirmed_package = merge_confirmed_task_package(
                raw_package,
                fallback_query=user_goal_seed,
                goal="",
                extra_file_names=context_files,
            )
            request: Dict[str, Any] = {"operation": "execute", "package": confirmed_package}
            agent_name = str(params.get("agent") or "").strip()
            if not agent_name:
                agent_name = _pick_agent(query_text, assigned_agents)
            if agent_name:
                request["agent"] = agent_name
                assigned_agents.add(agent_name)
            runtime_context: Dict[str, Any] = {}
            if conversation_id:
                runtime_context["conversation_id"] = conversation_id
                runtime_context["system_conversation_id"] = conversation_id
            task_input = self._build_task_input(
                route="delegate_agent",
                query=query_text,
                goal="",
                source_block_ids=[],
                constraints={},
                runtime_context=runtime_context,
                include_recent_history=False,
                confirmed_task_package=confirmed_package,
            )
            if isinstance(task_input, dict) and conversation_id:
                meta = task_input.get("meta") if isinstance(task_input.get("meta"), dict) else {}
                meta = dict(meta)
                meta["conversation_id"] = conversation_id
                task_input["meta"] = meta
            specs.append(
                {
                    "query": query_text,
                    "request": request,
                    "context": runtime_context,
                    "task_input": task_input,
                }
            )

        if not specs:
            return self._build_agent_response(
                success=False,
                message="并行派单没有有效任务包。",
                steps=[],
                source="delegate_agent.parallel",
            )

        def _run_one(spec: Dict[str, Any]) -> Dict[str, Any]:
            return delegate_agent_service.run_sync(
                task=spec["query"],
                task_input=spec["task_input"],
                request=spec["request"],
                context=spec["context"],
                data_manager=None,
            )

        outcomes: List[Dict[str, Any]] = []
        with ThreadPoolExecutor(
            max_workers=min(len(specs), MAX_PARALLEL_PACKAGES),
            thread_name_prefix="chaco-parallel",
        ) as pool:
            futures = [pool.submit(copy_context().run, _run_one, spec) for spec in specs]
            for future in futures:
                try:
                    outcomes.append(future.result())
                except Exception as exc:
                    outcomes.append(
                        {
                            "success": False,
                            "message": f"{type(exc).__name__}: {exc}",
                            "result": {"status": "failed"},
                        }
                    )

        entries: List[Dict[str, Any]] = []
        lines: List[str] = []
        block_ids: List[int] = []
        for outcome in outcomes:
            payload = outcome.get("result") if isinstance(outcome.get("result"), dict) else {}
            package_id = str(outcome.get("package_id") or payload.get("package_id") or "").strip()
            message = str(outcome.get("message") or "").strip()
            entries.append(
                {
                    "package_id": package_id,
                    "success": bool(outcome.get("success")),
                    "message": message[:800],
                }
            )
            lines.append(
                f"- {package_id or '未建包'}：{'成功' if outcome.get('success') else '失败'}｜{message[:200]}"
            )
            block_ids.extend(self._normalize_block_ids(payload.get("data_block_ids") or []))

        if self.think_pool:
            package_ids = [entry["package_id"] for entry in entries if entry["package_id"]]
            self.think_pool[-1]["package_ids"] = package_ids
            if package_ids:
                self.think_pool[-1]["package_id"] = package_ids[0]

        return self._build_agent_response(
            success=any(entry["success"] for entry in entries),
            message="并行派发完成：\n" + "\n".join(lines),
            steps=[],
            source="delegate_agent.parallel",
            result={
                "operation": "execute",
                "parallel": entries,
                "data_block_ids": block_ids,
            },
        )

    def _last_package_audit(self, package_id: str) -> Dict[str, Any]:
        """The most recent successful audit step for one package, if any."""
        for item in reversed(self.think_pool):
            if str(item.get("tool") or "") != "delegate_agent":
                continue
            if str(item.get("operation") or "").strip().lower() != "audit":
                continue
            if package_id and str(item.get("package_id") or "") != package_id:
                continue
            if item.get("success") is not True:
                continue
            return item
        return {}

    def _package_audit_recap(self, package_id: str) -> str:
        audit = self._last_package_audit(package_id)
        if not audit:
            return ""
        status = str(audit.get("audit_status") or "").strip().lower()
        outcome = str(audit.get("outcome") or "").strip()
        label = {"pass": "通过", "needs_fix": "需要修改", "blocked": "受阻"}.get(status, "")
        head = f"本轮自查结论：{label or '已审'}"
        if outcome:
            return f"{head}——{outcome[:400]}"
        return head

    def _budget_exhausted_state(self, package_id: str) -> str:
        """A quota stop reports the verdict; it is not a hidden failure."""

        audit = self._last_package_audit(package_id)
        status = str(audit.get("audit_status") or "").strip().lower()
        return "failed" if status in {"needs_fix", "blocked"} else "completed"

    def _build_budget_exhausted_draft(self, *, package_id: str, blocker_message: str) -> str:
        lines = [
            "本轮该任务包已经用完允许的额度："
            + (blocker_message or "同一轮内不再允许对该任务包派单。")
        ]
        recap = self._package_audit_recap(package_id)
        if recap:
            lines.append(recap)
        else:
            lines.append("本轮没有产生审计结论。")
        lines.append("本轮先按上面的状态收口；如果要继续改，下一轮再开。")
        return "\n".join(lines)

    def _ensure_budget_recap(self, content: str, *, package_id: str) -> str:
        """Never let a quota stop drop the self-check verdict."""

        text = str(content or "").strip()
        recap = self._package_audit_recap(package_id)
        if not recap:
            return text
        if "自查结论" in text or "审计结论" in text:
            return text
        return f"{text}\n\n{recap}".strip()

    def get_think_pool(self) -> List[Dict[str, Any]]:
        """Return a copy of the internal think pool."""
        return self.think_pool.copy()
        
    def process_task(
        self,
        user_input: str,
        cache_key: str = None,
        conversation_id: str | None = None,
        *,
        persist_history: bool = True,
        context_conversation_id: str | None = None,
        persist_blocks: bool = True,
        client_type: str | None = None,
        message_meta: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        """Main task-processing loop for supervisor execution.

        ``conversation_id`` is where the run executes (its workspace and block
        write target).  ``context_conversation_id`` is an optional read-only
        source of dialogue history and block snapshots; when given, the run
        reads it but never writes back to it.  ``persist_blocks=False`` keeps a
        background run from touching block state at all.
        """
        from server.app.core_tool.delegate_agent.cli_events import cli_run_event_store

        pet_turn = None
        pet_turn_completed = False
        try:
            self.think_pool = []
            self._turn_message_meta = dict(message_meta or {})
            self.current_user_input = user_input
            self.current_session_id = get_memory_owner_session_id()
            self.current_conversation_id = normalize_conversation_id(conversation_id)
            pet_turn = cli_run_event_store.begin_pet_turn(self.current_conversation_id)
            self._context_conversation_id = normalize_conversation_id(
                context_conversation_id
            ) if context_conversation_id else ""
            self._history_conversation_id = self._context_conversation_id
            self._persist_blocks_allowed = bool(persist_blocks)
            self.current_client_type = (
                str(client_type or "").strip()
                or get_client_type_from_push_key(cache_key)
                or ""
            )
            self._restore_conversation_blocks()
            self._context_turn_seq += 1
            self._checked_context_block_ids = self._explicit_block_ids(user_input)
            self._turn_pinned_block_ids = set()
            self._memory_refs_by_block_id = {}
            self._current_turn_memory_refs = []
            self._implicit_memory_refs = []
            self._context_scout = {}
            self._memory_refs_reinforced = False
            self._source_eval_cache.clear()
            try:
                self._context_scout = build_context_scout(
                    user_input,
                    conversation_id=getattr(self, "_history_conversation_id", "")
                    or self.current_conversation_id,
                    session_id=self.current_session_id,
                )
            except Exception:
                logger.debug("context scout failed", exc_info=True)
            # Background-completed queued turns leave a one-shot notice; this
            # turn is responsible for telling the user about them.
            self._pending_queue_notices = []

            emit_internal_progress = self.current_client_type not in {
                "mobile",
                "floating_window",
            }

            if cache_key and persist_history:
                try:
                    from server.app.core_tool.core.main_manager.session_entity_extractor import (
                        session_entity_extractor,
                    )

                    session_entity_extractor.add_user_message(
                        self.current_conversation_id,
                        user_input,
                    )
                except Exception:
                    pass

            iteration_count = 0
            final_content = ""
            final_response_state = "completed"
            budget_closed_package = ""
            final_was_rendered = False

            while iteration_count < self.max_iterations:
                iteration_count += 1
                current_prompt = self._build_current_prompt(
                    user_input,
                    render_task_processing_prompt(self.available_tools),
                )
                response = Chat_llm_json(prompt=current_prompt, message=user_input)
                task_plan = self._parse_llm_response(response, user_input)

                # Providers occasionally ignore the JSON envelope and answer in
                # prose.  Retry the model once for protocol repair instead of
                # guessing a route from keywords or silently treating prose as
                # a completed final answer.
                if str(task_plan.get("direct_reply") or "").strip():
                    repair_prompt = self._build_supervisor_protocol_repair_prompt(
                        current_prompt,
                        response,
                    )
                    repaired_response = Chat_llm_json(prompt=repair_prompt, message=user_input)
                    repaired_plan = self._parse_llm_response(repaired_response, user_input)
                    if not str(repaired_plan.get("direct_reply") or "").strip():
                        task_plan = repaired_plan

                direct_reply = str(task_plan.get("direct_reply") or "").strip()
                if direct_reply:
                    # Panel skill preselection no longer forces a different route.
                    task_plan = self._prepare_task_plan_for_execution(
                        {
                            "tool": "final_answer",
                            "think": "Supervisor returned a direct reply; finalize it through final_answer.",
                            "query": user_input,
                            "content": direct_reply,
                        },
                        user_input,
                    )

                tool_name = str(task_plan.get("tool", "") or "").strip()
                operation_name = str(
                    task_plan.get("operation") or task_plan.get("kind") or ""
                ).strip()
                tool_display_name = self._get_tool_display_name(tool_name)
                operation_display_name = self._get_operation_display_name(operation_name)
                tool_label = tool_display_name + (
                    f".{operation_display_name}" if operation_display_name else ""
                )

                think_content = task_plan.get(
                    "think",
                    f"Step {iteration_count} thinking",
                )
                self.think_pool.append(
                    {
                        "step": iteration_count,
                        "think": think_content,
                        "tool": tool_name,
                        "query": str(task_plan.get("query") or user_input or "").strip(),
                        "operation": (
                            operation_name
                            if task_plan.get("tool") in {"schedule", "role_builder", "delegate_agent", "session_memory"}
                            else ""
                        ),
                        "package_id": str(
                            ((task_plan.get("params") or {}).get("package_id") or "")
                        ).strip(),
                        "package_title": str(
                            (((task_plan.get("params") or {}).get("package") or {}).get("title") or "")
                        ).strip(),
                    }
                )

                if cache_key and emit_internal_progress and tool_name != "final_answer":
                    message_cache_manager.add_message(
                        cache_key,
                        {
                            "role": "ai",
                            "content": self._build_think_progress_content(
                                iteration_count,
                                tool_label,
                                think_content,
                            ),
                            "detail": think_content,
                            "type": "think",
                            "step": iteration_count,
                            "tool_name": tool_display_name,
                            "module_name": tool_name,
                            "module_label": tool_display_name,
                            "operation": operation_name,
                            "operation_label": operation_display_name,
                        },
                    )

                result = self._execute_task_plan(task_plan, user_input)
                if isinstance(result, dict):
                    self._capture_memory_refs_from_result(tool_name, result)
                    self._append_result_blocks_to_context(result)
                    self._persist_conversation_blocks()

                emitted_file_cards = False

                if self.think_pool:
                    if isinstance(result, dict):
                        success_flag = (
                            bool(result["success"]) if "success" in result else None
                        )
                    else:
                        success_flag = bool(result)
                    self.think_pool[-1]["success"] = success_flag
                    if tool_name == "delegate_agent" and isinstance(result, dict):
                        payload = result.get("result")
                        if isinstance(payload, dict) and payload.get("package_id"):
                            self.think_pool[-1]["package_id"] = str(payload["package_id"])
                    if isinstance(result, dict):
                        nested_payload = result.get("result") if isinstance(result.get("result"), dict) else {}
                        capsule = (
                            nested_payload.get("result_capsule")
                            if tool_name == "delegate_agent"
                            and isinstance(nested_payload.get("result_capsule"), dict)
                            else {}
                        )
                        if capsule:
                            capsule_lines = [
                                str(capsule.get("summary") or result.get("message") or "").strip()
                            ]
                            artifacts = [str(item) for item in (capsule.get("artifacts") or []) if str(item).strip()]
                            verification = [str(item) for item in (capsule.get("verification") or []) if str(item).strip()]
                            blockers = [str(item) for item in (capsule.get("blockers") or []) if str(item).strip()]
                            if artifacts:
                                capsule_lines.append("产物：" + "；".join(artifacts[:6]))
                            if verification:
                                capsule_lines.append("验证：" + "；".join(verification[:4]))
                            if blockers:
                                capsule_lines.append("阻塞：" + "；".join(blockers[:4]))
                            outcome_text = "\n".join(line for line in capsule_lines if line)
                        else:
                            outcome_text = self._coalesce_text(
                                result.get("message"),
                                result.get("content"),
                                result.get("summary"),
                                result.get("error"),
                            )
                    else:
                        outcome_text = str(result or "").strip()
                    if outcome_text:
                        self.think_pool[-1]["outcome"] = outcome_text[:1200]
                    # Selection/session details are owned by delegate_agent's unified response
                    # (message / result). Org layer does not unpack session or re-format meta.

                if cache_key and emit_internal_progress and tool_name != "final_answer" and not emitted_file_cards:
                    result_text = str(result)
                    if len(result_text) > 200:
                        result_text = result_text[:200] + "..."

                    detail_text = result_text
                    summary_text = result_text
                    tool_history: List[Dict[str, Any]] = []
                    tool_success = None
                    if isinstance(result, dict):
                        detail_text = (
                            self._coalesce_text(
                                result.get("content"),
                                result.get("message"),
                            )
                            or result_text
                        )
                        summary_text = (
                            self._coalesce_text(
                                result.get("message"),
                                result.get("content"),
                            )
                            or result_text
                        )
                        tool_history = self._extract_tool_history(tool_name, result) or []
                        if "success" in result:
                            tool_success = bool(result.get("success"))

                    status_text = (
                        "success"
                        if tool_success is True
                        else ("error" if tool_success is False else "unknown")
                    )
                    message_cache_manager.add_message(
                        cache_key,
                        {
                            "role": "ai",
                            "content": self._build_tool_progress_content(
                                tool_label,
                                status_text,
                                summary_text,
                            ),
                            "detail": detail_text,
                            "type": "tool",
                            "step": iteration_count,
                            "tool_name": tool_display_name,
                            "module_name": tool_name,
                            "module_label": tool_display_name,
                            "operation": operation_name,
                            "operation_label": operation_display_name,
                            "tool_history": tool_history,
                            "status": status_text,
                        },
                    )

                if tool_name == "final_answer":
                    if isinstance(result, dict):
                        final_content = (
                            result.get("content")
                            or result.get("message", "Task completed.")
                        )
                        nested_result = (
                            result.get("result")
                            if isinstance(result.get("result"), dict)
                            else {}
                        )
                        final_response_state = self._normalize_response_state(
                            result.get("response_state")
                            or nested_result.get("response_state")
                        )
                        self._current_turn_memory_refs = self._memory_refs_for_final_result(result)
                    else:
                        final_content = str(result or "Task completed.")
                    final_was_rendered = True
                    break

                if isinstance(result, dict) and not result.get("success", False):
                    result_payload = result.get("result") if isinstance(result.get("result"), dict) else {}
                    # A package budget stop is guidance to call audit, not a
                    # terminal tool failure.  Let the supervisor take the next
                    # controlled step instead of ending the turn immediately.
                    if result_payload.get("budget_blocked"):
                        exhausted = bool(
                            result_payload.get("max_execute")
                            or result_payload.get("max_audit")
                            or result_payload.get("requires_final")
                        )
                        if not exhausted:
                            final_content = str(
                                result.get("message") or result.get("content") or ""
                            )
                            continue
                        # Quota is gone: continuing only burns the remaining
                        # steps, so close the turn with a draft that carries the
                        # audit verdict, then let final_answer render it.
                        budget_package_id = str(result_payload.get("package_id") or "")
                        final_content = self._build_budget_exhausted_draft(
                            package_id=budget_package_id,
                            blocker_message=str(result.get("message") or ""),
                        )
                        final_response_state = self._budget_exhausted_state(budget_package_id)
                        budget_closed_package = budget_package_id
                        break
                    final_content = (
                        result.get("message", "")
                        or result.get("content", "Tool execution failed.")
                    )
                    if (
                        tool_name in _RECOVERABLE_INFORMATION_TOOLS
                        and iteration_count < self.max_iterations
                    ):
                        if cache_key and emit_internal_progress:
                            message_cache_manager.add_message(
                                cache_key,
                                {
                                    "role": "ai",
                                    "content": (
                                        f"Information source `{tool_label}` did not produce usable material; "
                                        "the supervisor will reassess another source or ask for the remaining gap."
                                    ),
                                    "type": "system",
                                    "step": iteration_count,
                                },
                            )
                        continue
                    if cache_key and emit_internal_progress:
                        message_cache_manager.add_message(
                            cache_key,
                            {
                                "role": "ai",
                                "content": f"Task ended due to tool failure: {final_content}",
                                "type": "system",
                                "step": iteration_count,
                            },
                        )
                    break

                if isinstance(result, dict):
                    final_content = result.get("message", "") or result.get("content", "")
                else:
                    final_content = str(result)

            if not final_was_rendered:
                last_step = self.think_pool[-1] if self.think_pool else {}
                fallback_state = (
                    final_response_state
                    if budget_closed_package
                    else ("failed" if last_step.get("success") is False else "completed")
                )
                finalized = self._final_answer(
                    {
                        "tool": "final_answer",
                        "response_state": fallback_state,
                        "content": final_content or "任务未能完整结束，请说明当前状态和下一步。",
                    },
                    user_input,
                )
                if isinstance(finalized, dict):
                    final_content = finalized.get("content") or finalized.get("message") or final_content
                    nested_result = (
                        finalized.get("result")
                        if isinstance(finalized.get("result"), dict)
                        else {}
                    )
                    final_response_state = self._normalize_response_state(
                        finalized.get("response_state")
                        or nested_result.get("response_state"),
                        default=fallback_state,
                    )
                    self._current_turn_memory_refs = self._memory_refs_for_final_result(finalized)
                if budget_closed_package:
                    # The renderer may drop the verdict; a quota stop must always
                    # say what the self-check found.
                    final_content = self._ensure_budget_recap(
                        final_content, package_id=budget_closed_package
                    )

            self._reinforce_used_memory_refs()

            if cache_key:
                message_cache_manager.add_message(
                    cache_key,
                    {
                        "role": "ai",
                        "content": final_content or "Task completed.",
                        "type": "message",
                        "response_state": final_response_state,
                        "memory_refs": list(self._current_turn_memory_refs),
                    },
                )

            if cache_key and final_content and persist_history:
                try:
                    from server.app.core_tool.core.main_manager.history_manager import (
                        history_manager,
                    )

                    history_manager.add_dialogue(
                        user_input,
                        final_content,
                        session_id=self.current_session_id or None,
                        client_type=self.current_client_type or None,
                        conversation_id=self.current_conversation_id or None,
                        memory_refs=self._current_turn_memory_refs,
                    )
                except Exception:
                    pass
                try:
                    from server.app.core_tool.core.main_manager.session_entity_extractor import (
                        session_entity_extractor,
                    )

                    session_entity_extractor.add_assistant_message(
                        self.current_conversation_id,
                        final_content,
                    )
                except Exception:
                    pass
            self._flush_queue_notices()
            self._persist_conversation_blocks()
            pet_turn_completed = final_response_state == "completed"
            return {
                "success": final_response_state != "failed",
                "content": final_content or "Task completed.",
                "response_state": final_response_state,
                "memory_refs": list(self._current_turn_memory_refs),
                "steps": self.get_think_pool(),
                "conversation_id": self.current_conversation_id,
            }
        except Exception as e:
            logging.exception("process_task failed: %s", e)
            try:
                print(f"process_task failed: {e}")
            except Exception:
                pass
            error_content = "任务处理过程中遇到异常，未能完成本轮请求。请稍后重试。"
            error_state = "failed"
            try:
                finalized = self._final_answer(
                    {
                        "tool": "final_answer",
                        "response_state": "failed",
                        "content": error_content,
                    },
                    user_input,
                )
                if isinstance(finalized, dict):
                    error_content = finalized.get("content") or finalized.get("message") or error_content
                    error_state = self._normalize_response_state(
                        finalized.get("response_state"),
                        default="failed",
                    )
            except Exception:
                pass
            if cache_key:
                message_cache_manager.add_message(
                    cache_key,
                    {
                        "role": "ai",
                        "content": error_content,
                        "type": "message",
                        "response_state": error_state,
                    },
                )
            try:
                self._flush_queue_notices()
            except Exception:
                pass
            try:
                self._persist_conversation_blocks()
            except Exception:
                pass
            return {
                "success": False,
                "content": error_content,
                "response_state": error_state,
                "memory_refs": [],
                "steps": self.get_think_pool(),
                "conversation_id": self.current_conversation_id,
            }

        finally:
            if pet_turn is not None:
                cli_run_event_store.end_pet_turn(pet_turn, completed=pet_turn_completed)

    @classmethod
    def _build_tool_progress_content(cls, tool_label: str, status_text: str, summary_text: str) -> str:
        """Return the outer tool-block summary without repeating the tool label."""
        _ = tool_label
        status_label = {
            "success": "\u6210\u529f",
            "error": "\u5931\u8d25",
            "unknown": "\u5b8c\u6210",
        }.get(str(status_text or "").strip().lower(), "\u5b8c\u6210")
        snippet = cls._summarize_progress_text(summary_text, limit=120)
        return f"{status_label}\uff1a{snippet}" if snippet else status_label
task_processor = TaskProcessor()
