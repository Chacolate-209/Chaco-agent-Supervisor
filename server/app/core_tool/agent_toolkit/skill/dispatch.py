from __future__ import annotations

from typing import Any, Dict, Mapping, Tuple


_NATIVE_KIND_TO_EXECUTOR = {
    "paper_search": "paper_search",
}

_PAPER_SEARCH_MODES = {
    "paper",
    "paper_search",
    "paper_download",
}


def _normalize_text(value: Any) -> str:
    return str(value or "").strip().lower().replace("-", "_")


def infer_native_executor(spec: Mapping[str, Any] | None) -> str:
    if not isinstance(spec, Mapping):
        return ""

    explicit = _normalize_text(
        spec.get("native_executor") or spec.get("nativeExecutor") or ""
    )
    if explicit:
        return explicit

    impl = spec.get("impl") if isinstance(spec.get("impl"), Mapping) else {}
    kind = _normalize_text(impl.get("kind") or impl.get("type") or "")
    if kind in _NATIVE_KIND_TO_EXECUTOR:
        return _NATIVE_KIND_TO_EXECUTOR[kind]

    entry = impl.get("entry") if isinstance(impl.get("entry"), Mapping) else {}
    agent_ref = _normalize_text(
        entry.get("agent")
        or entry.get("executor")
        or entry.get("handler")
        or ""
    )
    if "paper_search" in agent_ref:
        return "paper_search"

    return ""


def infer_search_mode(spec: Mapping[str, Any] | None) -> str:
    if not isinstance(spec, Mapping):
        return ""

    metadata = spec.get("metadata") if isinstance(spec.get("metadata"), Mapping) else {}
    for raw_value in (
        metadata.get("mode"),
        metadata.get("search_mode"),
        spec.get("search_mode"),
        spec.get("searchMode"),
    ):
        normalized = _normalize_text(raw_value)
        if normalized in _PAPER_SEARCH_MODES:
            return "paper"

    native_executor = infer_native_executor(spec)
    if native_executor == "paper_search":
        return "paper"

    return ""


def infer_dispatch_mode(spec: Mapping[str, Any] | None) -> str:
    if not isinstance(spec, Mapping):
        return "agent"

    explicit = _normalize_text(spec.get("dispatch_mode") or spec.get("dispatchMode") or "")
    if explicit in {"native", "agent"}:
        return explicit

    return "native" if infer_native_executor(spec) else "agent"


def split_skill_specs_by_dispatch(
    skill_specs: Mapping[str, Dict[str, Any]] | None,
) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    agent_specs: Dict[str, Dict[str, Any]] = {}
    native_specs: Dict[str, Dict[str, Any]] = {}

    for raw_skill_id, raw_spec in (skill_specs or {}).items():
        skill_id = str(raw_skill_id or "").strip()
        if not skill_id or not isinstance(raw_spec, dict):
            continue

        copied = dict(raw_spec)
        if infer_dispatch_mode(copied) == "native":
            native_specs[skill_id] = copied
        else:
            agent_specs[skill_id] = copied

    return agent_specs, native_specs
