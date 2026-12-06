"""Versioned policy and memory-scope metadata shared by execution layers.

This module deliberately does not turn every memory store into one schema.
User semantic memory, project graphs, task packages, role workspaces and
runtime state have different lifecycles.  It provides one inspectable contract
for their ownership and promotion boundaries, while enforcement stays at the
store/tool boundary that owns the data.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Dict, Iterable, List


POLICY_MANIFEST_VERSION = "1"
SCOPE_CONTRACT_VERSION = "1"


_SCOPE_DEFINITIONS: Dict[str, Dict[str, Any]] = {
    "user_global": {
        "visibility": "supervisor_retrieval",
        "writers": ["user", "semantic_memory_pipeline"],
        "promotion_target": "none",
        "retention": "long_term",
    },
    "project": {
        "visibility": "project_supervisor_and_related_task_retrieval",
        "writers": ["project_memory_service"],
        "promotion_target": "user_review_to_user_global",
        "retention": "project_archive",
    },
    "conversation_short_term": {
        "visibility": "current_conversation_supervisor",
        "writers": ["session_memory_tool"],
        "promotion_target": "source_labeled_semantic_fact_candidate",
        "retention": "bounded_conversation_lifecycle",
    },
    "task": {
        "visibility": "bound_executor_and_supervisor",
        "writers": ["task_package_store", "bound_executor_result"],
        "promotion_target": "project_node_candidate",
        "retention": "project_archive",
    },
    "role": {
        "visibility": "owning_role",
        "writers": ["role_context_service"],
        "promotion_target": "forbidden",
        "retention": "role_lifecycle",
    },
    "execution_run": {
        "visibility": "active_executor",
        "writers": ["toolkit_runtime"],
        "promotion_target": "task_result_or_project_node_candidate",
        "retention": "run_state",
    },
    "archive": {
        "visibility": "audited_retrieval",
        "writers": ["system_append_only"],
        "promotion_target": "explicit_retrieval_only",
        "retention": "archive_policy",
    },
    "collaboration": {
        "visibility": "owning_collaboration_workspace",
        "writers": ["collaboration_tool"],
        "promotion_target": "forbidden",
        "retention": "bounded_workspace_journal",
    },
    "site": {
        "visibility": "browser_automation",
        "writers": ["site_memory"],
        "promotion_target": "forbidden",
        "retention": "bounded_per_site_history",
    },
    "file_index": {
        "visibility": "file_search_and_library",
        "writers": ["file_summary_and_classifier"],
        "promotion_target": "explicit_user_or_task_reference_only",
        "retention": "library_metadata_lifecycle",
    },
}


_POLICIES: List[Dict[str, Any]] = [
    {
        "id": "POL-001",
        "name": "confirmed-task-boundary",
        "applies_to": ["supervisor", "task", "execution_run"],
        "priority": "protected",
        "enforcement": "task_package_and_router",
    },
    {
        "id": "POL-002",
        "name": "least-privilege-tool-and-file-access",
        "applies_to": ["role", "execution_run"],
        "priority": "protected",
        "enforcement": "tool_and_file_guards",
    },
    {
        "id": "POL-003",
        "name": "project-review-before-global-work-memory",
        "applies_to": ["project", "user_global"],
        "priority": "protected",
        "enforcement": "project_memory_service",
    },
    {
        "id": "POL-004",
        "name": "role-memory-is-not-user-memory",
        "applies_to": ["role", "user_global"],
        "priority": "protected",
        "enforcement": "role_context_service",
    },
    {
        "id": "POL-005",
        "name": "evidence-and-provenance-required-for-durable-memory",
        "applies_to": ["user_global", "project"],
        "priority": "protected",
        "enforcement": "semantic_memory_and_project_review",
    },
    {
        "id": "POL-006",
        "name": "operational-caches-are-not-user-memory",
        "applies_to": ["collaboration", "site", "file_index", "user_global"],
        "priority": "protected",
        "enforcement": "owning_cache_service",
    },
    {
        "id": "POL-007",
        "name": "conversation-memory-is-ai-selected-candidate-context",
        "applies_to": ["conversation_short_term", "user_global"],
        "priority": "protected",
        "enforcement": "session_memory_tool_and_semantic_memory_pipeline",
    },
]


def _clean(value: Any) -> str:
    return str(value or "").strip()


def policy_snapshot(*, applies_to: Iterable[str] | None = None) -> Dict[str, Any]:
    """Return a serialisable, bounded snapshot of policies relevant to a layer."""
    targets = {_clean(item) for item in (applies_to or []) if _clean(item)}
    policies = [
        deepcopy(policy)
        for policy in _POLICIES
        if not targets or targets.intersection(set(policy.get("applies_to") or []))
    ]
    return {"version": POLICY_MANIFEST_VERSION, "policies": policies}


def scope_contract(
    scope_type: str,
    *,
    scope_id: str = "",
    parent_scope_id: str = "",
) -> Dict[str, Any]:
    """Build a derived contract; callers must not accept it from model input."""
    normalized_scope = _clean(scope_type)
    if normalized_scope not in _SCOPE_DEFINITIONS:
        raise ValueError(f"unknown memory scope: {normalized_scope}")
    contract = {
        "version": SCOPE_CONTRACT_VERSION,
        "scope_type": normalized_scope,
        "scope_id": _clean(scope_id),
        "parent_scope_id": _clean(parent_scope_id),
        **deepcopy(_SCOPE_DEFINITIONS[normalized_scope]),
    }
    return contract


def task_scope_contract(*, package_id: str, conversation_id: str) -> Dict[str, Any]:
    return scope_contract(
        "task",
        scope_id=package_id,
        parent_scope_id=conversation_id,
    )


def execution_scope_contract(*, work_dir: str = "") -> Dict[str, Any]:
    return scope_contract("execution_run", scope_id=_clean(work_dir))


def validate_task_scope_contract(
    value: Any,
    *,
    package_id: str,
    conversation_id: str,
) -> Dict[str, Any]:
    """Reject a persisted task contract that no longer belongs to its package.

    The package store calls this on every continuation.  This protects the
    project boundary even if a stale or manually altered package metadata file
    is encountered.
    """
    if not isinstance(value, dict):
        raise ValueError("task package scope contract is invalid")
    expected = task_scope_contract(package_id=package_id, conversation_id=conversation_id)
    for key in ("version", "scope_type", "scope_id", "parent_scope_id", "visibility", "promotion_target"):
        if _clean(value.get(key)) != _clean(expected.get(key)):
            raise ValueError(f"task package scope contract mismatch: {key}")
    return expected
