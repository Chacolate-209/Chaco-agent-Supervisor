from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence
import json
import uuid


def _safe_json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)
def _to_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return _safe_json_dumps(value)
def normalize_text_list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        text = value.strip()
        return [text] if text else []
    if not isinstance(value, (list, tuple, set)):
        return []
    out: List[str] = []
    seen: set[str] = set()
    for item in value:
        text = str(item or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        out.append(text)
    return out


def normalize_int_list(value: Any) -> List[int]:
    if value is None:
        return []
    if not isinstance(value, (list, tuple, set)):
        value = [value]
    out: List[int] = []
    seen: set[int] = set()
    for item in value:
        try:
            number = int(item)
        except Exception:
            continue
        if number in seen:
            continue
        seen.add(number)
        out.append(number)
    return out


def _normalize_dict(value: Any) -> Dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


def _truncate_text(value: Any, limit: int) -> str:
    text = _to_text(value).strip()
    if len(text) <= limit:
        return text
    return text[:limit] + "...[truncated]"


def _new_task_id(route: str) -> str:
    prefix = str(route or "task").strip() or "task"
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return f"{prefix}-{stamp}-{uuid.uuid4().hex[:6]}"


BLOCK_CONSUMPTION_MODES = {"none", "summary", "full", "material"}


def normalize_block_consumption_mode(value: Any) -> str:
    """Normalize how a module receives supervisor data blocks.

    ``material`` means the full block must be persisted into the task package
    before an executor starts; it is not merely an inline prompt hint.
    """
    mode = str(value or "").strip().lower()
    if mode in BLOCK_CONSUMPTION_MODES:
        return mode
    return "none"


@dataclass
class CtxItem:
    id: str
    kind: str
    block_id: Optional[int] = None
    title: str = ""
    summary: str = ""
    content: str = ""
    source: str = ""
    delivery: str = "summary"
    priority: int = 0
    meta: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "CtxItem":
        return cls(
            id=str(raw.get("id") or "").strip(),
            kind=str(raw.get("kind") or "").strip() or "plain_text",
            block_id=int(raw["block_id"]) if raw.get("block_id") is not None else None,
            title=str(raw.get("title") or "").strip(),
            summary=str(raw.get("summary") or "").strip(),
            content=str(raw.get("content") or "").strip(),
            source=str(raw.get("source") or "").strip(),
            delivery=str(raw.get("delivery") or "").strip() or "summary",
            priority=int(raw.get("priority") or 0),
            meta=_normalize_dict(raw.get("meta")),
        )


@dataclass
class TaskContext:
    source_block_ids: List[int] = field(default_factory=list)
    items: List[CtxItem] = field(default_factory=list)
    file_names: List[str] = field(default_factory=list)
    consumption_mode: str = "none"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_block_ids": list(self.source_block_ids),
            "items": [item.to_dict() for item in self.items],
            "file_names": list(self.file_names),
            "consumption_mode": normalize_block_consumption_mode(
                self.consumption_mode,
            ),
        }

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "TaskContext":
        items: List[CtxItem] = []
        for item in raw.get("items") or []:
            if isinstance(item, CtxItem):
                items.append(item)
            elif isinstance(item, dict):
                items.append(CtxItem.from_dict(item))
        source_block_ids = normalize_int_list(raw.get("source_block_ids"))
        consumption_mode = normalize_block_consumption_mode(raw.get("consumption_mode"))
        if consumption_mode == "none":
            source_block_ids = []
            items = [item for item in items if item.kind != "data_block"]
        return cls(
            source_block_ids=source_block_ids,
            items=items,
            file_names=normalize_text_list(raw.get("file_names")),
            consumption_mode=consumption_mode,
        )


@dataclass
class TaskCapability:
    allowed_tool_keys: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "allowed_tool_keys": list(self.allowed_tool_keys),
        }

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "TaskCapability":
        return cls(
            allowed_tool_keys=normalize_text_list(raw.get("allowed_tool_keys")),
        )


@dataclass
class TaskConstraints:
    work_dir: str = ""
    network_enabled: Optional[bool] = None
    read_only: Optional[bool] = None
    max_steps: Optional[int] = None
    file_system_read_paths: List[str] = field(default_factory=list)
    file_system_write_paths: List[str] = field(default_factory=list)
    file_system_fixed_paths: List[str] = field(default_factory=list)
    file_system_normalize_workspace_prefix: Optional[bool] = None
    extra: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        data = {
            "work_dir": self.work_dir,
            "network_enabled": self.network_enabled,
            "read_only": self.read_only,
            "max_steps": self.max_steps,
            "file_system_read_paths": list(self.file_system_read_paths),
            "file_system_write_paths": list(self.file_system_write_paths),
            "file_system_fixed_paths": list(self.file_system_fixed_paths),
            "file_system_normalize_workspace_prefix": self.file_system_normalize_workspace_prefix,
        }
        data.update(self.extra)
        return data

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "TaskConstraints":
        extra = dict(raw) if isinstance(raw, dict) else {}
        known = (
            "work_dir",
            "network_enabled",
            "read_only",
            "max_steps",
            "file_system_read_paths",
            "file_system_write_paths",
            "file_system_fixed_paths",
            "file_system_normalize_workspace_prefix",
        )
        for key in known:
            extra.pop(key, None)
        max_steps = raw.get("max_steps") if isinstance(raw, dict) else None
        try:
            max_steps = int(max_steps) if max_steps is not None else None
        except Exception:
            max_steps = None
        network_enabled = raw.get("network_enabled") if isinstance(raw, dict) else None
        read_only = raw.get("read_only") if isinstance(raw, dict) else None
        raw_dict = raw if isinstance(raw, dict) else {}
        normalize_prefix = raw_dict.get("file_system_normalize_workspace_prefix")
        return cls(
            work_dir=str(raw_dict.get("work_dir") or "").strip(),
            network_enabled=bool(network_enabled) if network_enabled is not None else None,
            read_only=bool(read_only) if read_only is not None else None,
            max_steps=max_steps,
            file_system_read_paths=normalize_text_list(raw_dict.get("file_system_read_paths")),
            file_system_write_paths=normalize_text_list(raw_dict.get("file_system_write_paths")),
            file_system_fixed_paths=normalize_text_list(raw_dict.get("file_system_fixed_paths")),
            file_system_normalize_workspace_prefix=(
                bool(normalize_prefix) if normalize_prefix is not None else None
            ),
            extra=extra,
        )


@dataclass
class TaskIn:
    task_id: str
    route: str
    query: str
    goal: str = ""
    module_args: Dict[str, Any] = field(default_factory=dict)
    context: TaskContext = field(default_factory=TaskContext)
    capability: TaskCapability = field(default_factory=TaskCapability)
    constraints: TaskConstraints = field(default_factory=TaskConstraints)
    runtime_context: Dict[str, Any] = field(default_factory=dict)
    meta: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "route": self.route,
            "query": self.query,
            "goal": self.goal,
            "module_args": dict(self.module_args),
            "context": self.context.to_dict(),
            "capability": self.capability.to_dict(),
            "constraints": self.constraints.to_dict(),
            "runtime_context": dict(self.runtime_context),
            "meta": dict(self.meta),
        }

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "TaskIn":
        route = str(raw.get("route") or "").strip()
        return cls(
            task_id=str(raw.get("task_id") or "").strip() or _new_task_id(route or "task"),
            route=route,
            query=str(raw.get("query") or "").strip(),
            goal=str(raw.get("goal") or "").strip(),
            module_args=_normalize_dict(raw.get("module_args")),
            context=TaskContext.from_dict(_normalize_dict(raw.get("context"))),
            capability=TaskCapability.from_dict(_normalize_dict(raw.get("capability"))),
            constraints=TaskConstraints.from_dict(_normalize_dict(raw.get("constraints"))),
            runtime_context=_normalize_dict(raw.get("runtime_context")),
            meta=_normalize_dict(raw.get("meta")),
        )


# ---------------------------------------------------------------------------
# Toolkit handoff contract: core tools + capability / workspace normalize
# ---------------------------------------------------------------------------

# Single source of truth for the bounded Toolkit file utility. Simple workspace
# edits and explicit deletion are resident; shell and professional content
# production still belong to scheduled CLIs.
CORE_TOOL_KEYS: tuple[str, ...] = (
    "file_system---write_file",
    "file_system---append_file",
    "file_system---read_file",
    "file_system---extract_file_text",
    "file_system---list_files",
    "file_system---delete_path",
    "file_system---replace_text",
    "file_system---replace_file_lines",
    "file_system---search_file_name",
    "file_system---search_file_content",
    "file_system---search_warehouse",
    "file_system---copy_into_workspace",
    "file_system---move_into_workspace",
)

# Path defaults by caller profile (used when paths are empty after merge).
CALLER_WORKSPACE_DEFAULTS: Dict[str, Dict[str, Any]] = {
    "workbench_role": {
        # Host-wide read/copy-source; writes stay under the role workspace.
        "file_system_read_paths": ["*"],
        "file_system_write_paths": ["work", "results"],
        "file_system_normalize_workspace_prefix": True,
    },
    "scheduler_toolkit": {
        # Supervisor Toolkit is a bounded material organizer. Its work_dir is
        # the fixed supervisor/materials directory; project work belongs to CLIs.
        "file_system_read_paths": ["."],
        "file_system_write_paths": ["."],
        "file_system_normalize_workspace_prefix": False,
    },
    "default": {
        "file_system_read_paths": ["*"],
        "file_system_write_paths": ["."],
        "file_system_normalize_workspace_prefix": False,
    },
    "chaco_worker": {
        # Helper worker: read may include host files (copy into workspace); writes stay in workspace.
        "file_system_read_paths": ["*"],
        "file_system_write_paths": ["."],
        "file_system_normalize_workspace_prefix": False,
    },
}


def get_core_tool_keys() -> List[str]:
    """Return the narrow resident file-utility tool list."""
    return list(CORE_TOOL_KEYS)


def normalize_tool_key(value: Any) -> str:
    """Validate the canonical ``server---tool`` identifier."""
    text = str(value or "").strip()
    if not text or "---" not in text:
        return ""
    left, right = text.split("---", 1)
    left = left.strip()
    right = right.strip()
    return f"{left}---{right}" if left and right else ""


def is_core_tool_key(value: Any) -> bool:
    """Whether a tool key matches a core pattern (fnmatch-style suffix *)."""
    key = normalize_tool_key(value)
    if not key:
        return False
    for pattern in CORE_TOOL_KEYS:
        if pattern.endswith("---*"):
            prefix = pattern[: -len("---*")] + "---"
            if key == pattern or key.startswith(prefix):
                return True
        elif key == pattern:
            return True
    return False


def normalize_allowed_tool_keys(*, caller_profile: str = "") -> List[str]:
    """Return the fixed file-tool contract, narrowed for supervisor materials."""
    keys = get_core_tool_keys()
    if str(caller_profile or "").strip().lower() == "scheduler_toolkit":
        # search_warehouse bypasses WorkspaceScope and searches the complete
        # Chaco file library. Supervisor Toolkit is intentionally materials-only.
        keys = [key for key in keys if key != "file_system---search_warehouse"]
    return keys


def resolve_caller_profile(
    *,
    caller_profile: str = "",
    runtime_context: Optional[Dict[str, Any]] = None,
) -> str:
    """Resolve canonical caller_profile for workspace defaults."""
    rt = runtime_context if isinstance(runtime_context, dict) else {}
    candidates = (caller_profile, rt.get("caller_profile"))
    for raw in candidates:
        text = str(raw or "").strip()
        if not text:
            continue
        lowered = text.lower()
        if lowered in CALLER_WORKSPACE_DEFAULTS:
            return lowered
    return "default"


def normalize_workspace_paths(
    *,
    caller_profile: str = "default",
    read_paths: Any = None,
    write_paths: Any = None,
    fixed_paths: Any = None,
    normalize_workspace_prefix: Any = None,
) -> Dict[str, Any]:
    """Fill and normalize file R/W path policy (never leave unconfigured)."""
    profile = str(caller_profile or "default").strip().lower() or "default"
    defaults = CALLER_WORKSPACE_DEFAULTS.get(profile) or CALLER_WORKSPACE_DEFAULTS["default"]

    read = normalize_text_list(read_paths)
    write = normalize_text_list(write_paths)
    fixed = normalize_text_list(fixed_paths)
    if not read:
        read = list(defaults.get("file_system_read_paths") or ["."])
    if not write:
        write = list(defaults.get("file_system_write_paths") or ["."])

    if normalize_workspace_prefix is None:
        prefix_flag = bool(defaults.get("file_system_normalize_workspace_prefix", False))
    else:
        prefix_flag = bool(normalize_workspace_prefix)

    def _clean(paths: Sequence[str]) -> List[str]:
        out: List[str] = []
        seen: set[str] = set()
        for item in paths:
            text = str(item or "").strip().replace("\\", "/")
            if not text:
                continue
            key = text.lower()
            if key in seen:
                continue
            seen.add(key)
            out.append(text)
        return out or ["."]

    return {
        "file_system_read_paths": _clean(read),
        "file_system_write_paths": _clean(write),
        "file_system_fixed_paths": _clean(fixed) if fixed else [],
        "file_system_normalize_workspace_prefix": prefix_flag,
    }


def ensure_task_package(
    meta: Optional[Dict[str, Any]] = None,
    *,
    query: str = "",
    goal: str = "",
    file_names: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Ensure ``confirmed_task_package`` exists on meta (returns package dict)."""
    meta_dict = dict(meta or {})
    existing = meta_dict.get("confirmed_task_package")
    if isinstance(existing, dict) and (
        str(existing.get("user_goal") or "").strip()
        or str(existing.get("title") or "").strip()
        or existing.get("requirements")
        or existing.get("deliverables")
    ):
        package = normalize_confirmed_task_package(
            existing,
            fallback_query=query,
            goal=goal,
        )
    else:
        package = build_default_confirmed_task_package(
            query=query,
            goal=goal,
            file_names=file_names,
        )
    return package


def apply_toolkit_handoff_normalize(packet: "TaskIn") -> "TaskIn":
    """Normalize capability + workspace + package on a TaskIn (contract layer)."""
    if not isinstance(packet, TaskIn):
        packet = ensure_task_in(packet)

    profile = resolve_caller_profile(
        runtime_context=packet.runtime_context,
    )
    packet.runtime_context = dict(packet.runtime_context or {})
    packet.runtime_context.setdefault("caller_profile", profile)

    # Toolkit capability is fixed to its resident file tools.
    keys = normalize_allowed_tool_keys(caller_profile=profile)
    packet.capability.allowed_tool_keys = keys

    # Workspace paths
    ws = normalize_workspace_paths(
        caller_profile=profile,
        read_paths=packet.constraints.file_system_read_paths
        or packet.runtime_context.get("file_system_read_paths"),
        write_paths=packet.constraints.file_system_write_paths
        or packet.runtime_context.get("file_system_write_paths"),
        fixed_paths=packet.constraints.file_system_fixed_paths
        or packet.runtime_context.get("file_system_fixed_paths"),
        normalize_workspace_prefix=(
            packet.constraints.file_system_normalize_workspace_prefix
            if packet.constraints.file_system_normalize_workspace_prefix is not None
            else packet.runtime_context.get("file_system_normalize_workspace_prefix")
        ),
    )
    packet.constraints.file_system_read_paths = list(ws["file_system_read_paths"])
    packet.constraints.file_system_write_paths = list(ws["file_system_write_paths"])
    packet.constraints.file_system_fixed_paths = list(ws["file_system_fixed_paths"])
    packet.constraints.file_system_normalize_workspace_prefix = bool(
        ws["file_system_normalize_workspace_prefix"]
    )

    # Package
    package = ensure_task_package(
        packet.meta,
        query=packet.query,
        goal=packet.goal,
        file_names=packet.context.file_names,
    )
    packet.meta = dict(packet.meta or {})
    packet.meta["confirmed_task_package"] = package
    return packet


# ---------------------------------------------------------------------------
# Confirmed task package (organization layer → scheduler handoff contract)
# ---------------------------------------------------------------------------

def _package_list_field(raw: Dict[str, Any], *keys: str) -> List[str]:
    items: List[str] = []
    for key in keys:
        value_item = raw.get(key)
        if isinstance(value_item, str):
            if value_item.strip():
                items.append(value_item.strip())
        elif isinstance(value_item, (list, tuple, set)):
            for entry in value_item:
                text = str(entry or "").strip() if not isinstance(entry, dict) else ""
                if text:
                    items.append(text)
    return normalize_text_list(items)


def _package_materials_field(raw: Dict[str, Any]) -> List[Dict[str, str]]:
    raw_materials = raw.get("materials") or []
    if isinstance(raw_materials, (str, dict)):
        raw_materials = [raw_materials]
    out: List[Dict[str, str]] = []
    if isinstance(raw_materials, (list, tuple, set)):
        for item in raw_materials:
            if isinstance(item, dict):
                path = str(item.get("path") or "").strip()
                summary = str(item.get("summary") or "").strip()
            else:
                path = str(item or "").strip()
                summary = ""
            if not path and not summary:
                continue
            out.append({"path": path, "summary": summary})
    return out[:20]


def _package_scope(raw: Dict[str, Any]) -> Dict[str, List[str]]:
    scope_raw = raw.get("scope") if isinstance(raw.get("scope"), dict) else {}
    in_scope = _package_list_field(scope_raw, "in_scope")
    out_scope = _package_list_field(scope_raw, "out_of_scope")
    return {"in_scope": in_scope, "out_of_scope": out_scope}


def _package_text_field(raw: Dict[str, Any], *keys: str) -> str:
    for key in keys:
        candidate = raw.get(key)
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip()
    return ""


def normalize_confirmed_task_package(
    value: Any,
    *,
    fallback_query: str = "",
    goal: str = "",
) -> Dict[str, Any]:
    """Normalize supervisor / system task package into the shared schema."""
    raw = value if isinstance(value, dict) else {}
    package = {
        "title": _package_text_field(raw, "title") or "已确认任务",
        "user_goal": _package_text_field(raw, "user_goal", "goal") or str(fallback_query or "").strip(),
        # Functional scope describes the outcome's use domain / task area. It
        # supports experience retrieval; it is not a long-term ownership scope.
        "functional_scope": _package_text_field(raw, "functional_scope", "功能范围"),
        "background": _package_text_field(raw, "background"),
        "requirements": _package_list_field(raw, "requirements"),
        "scope": _package_scope(raw),
        "materials": _package_materials_field(raw),
        "deliverables": _package_list_field(raw, "deliverables"),
        "success_criteria": _package_list_field(
            raw,
            "success_criteria",
            "acceptance",
        ),
        "constraints": _package_list_field(raw, "constraints"),
        "assumptions": _package_list_field(raw, "assumptions"),
        "open_questions": _package_list_field(raw, "open_questions"),
    }
    package["success_criteria_source"] = (
        "generic" if _success_criteria_is_generic(package["success_criteria"])
        else "provided"
    )
    if goal and not package["background"]:
        package["background"] = str(goal).strip()
    return package


def _infer_package_deliverables(query: str) -> List[str]:
    text = str(query or "").strip()
    if not text:
        return []
    lowered = text.lower()
    if any(
        m in lowered
        for m in (
            "工作区",
            "workspace",
            "草稿",
            "markdown",
            ".md",
            "写入",
            "写到",
            "生成文件",
            "通知",
            "日报",
            "报告",
        )
    ):
        return ["在工作区产出约定文件/草稿，路径可用且可继续修改"]
    return [f"完成并交付与以下目标对应的成果：{_truncate_text(text, 160)}"]


_GENERIC_CRITERIA_MARKERS = (
    "满足 user_goal",
    "满足目标",
    "满足要求",
    "对应成果",
    "结果可打开",
    "结果可核对",
    "结果可使用",
)


def _success_criteria_is_generic(values: List[str]) -> bool:
    texts = [str(item).strip() for item in (values or []) if str(item).strip()]
    if not texts:
        return True
    return all(any(marker in text for marker in _GENERIC_CRITERIA_MARKERS) for text in texts)


def _infer_package_success_criteria(query: str) -> List[str]:
    text = str(query or "").strip()
    if not text:
        return ["满足 user_goal 与 requirements"]
    return [
        "产出与 user_goal 对应的成果；如用户指定了形式、格式或路径，应符合该约定",
        "结果可打开、阅读或实际使用；无法满足的要求需明确列出，不得声称完成",
    ]


def build_default_confirmed_task_package(
    *,
    query: str,
    goal: str = "",
    file_names: Optional[Sequence[str]] = None,
    materials: Optional[Sequence[Any]] = None,
    title: str = "已确认任务",
) -> Dict[str, Any]:
    """Template + light fill for organization→scheduler handoff when model omits package."""
    q = str(query or "").strip()
    g = str(goal or "").strip()
    material_rows: List[Dict[str, str]] = []
    if materials:
        material_rows.extend(_package_materials_field({"materials": list(materials)}))
    for name in normalize_text_list(file_names or []):
        material_rows.append({"path": name, "summary": "主管调度阶段选入的相关文件"})
    # de-dupe materials by path
    seen_paths: set[str] = set()
    deduped_materials: List[Dict[str, str]] = []
    for row in material_rows:
        key = row.get("path") or row.get("summary") or ""
        if key in seen_paths:
            continue
        seen_paths.add(key)
        deduped_materials.append(row)

    background_parts = [p for p in (g,) if p]
    package = {
        "title": str(title or "已确认任务").strip() or "已确认任务",
        "user_goal": q,
        "functional_scope": "",
        "background": "\n".join(background_parts).strip(),
        "requirements": [q] if q else [],
        "scope": {"in_scope": [], "out_of_scope": []},
        "materials": deduped_materials[:20],        "deliverables": _infer_package_deliverables(q),
        "success_criteria": _infer_package_success_criteria(q),
        "success_criteria_source": "generic_fallback",
        "constraints": [],
        "assumptions": [],
        "open_questions": [],
    }
    return package


def merge_confirmed_task_package(
    primary: Any,
    *,
    fallback_query: str = "",
    goal: str = "",
    extra_file_names: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Normalize model package if present; otherwise build default and enrich materials."""
    if isinstance(primary, dict) and primary:
        package = normalize_confirmed_task_package(
            primary,
            fallback_query=fallback_query,
            goal=goal,
        )
    else:
        package = build_default_confirmed_task_package(
            query=fallback_query,
            goal=goal,
            file_names=extra_file_names,
        )
    # Always merge file names into materials when provided.
    if extra_file_names:
        existing = {str(m.get("path") or "") for m in package.get("materials") or [] if isinstance(m, dict)}
        materials = list(package.get("materials") or [])
        for name in normalize_text_list(extra_file_names):
            if name in existing:
                continue
            materials.append({"path": name, "summary": "主管调度阶段选入的相关文件"})
            existing.add(name)
        package["materials"] = materials[:20]
    if not package.get("deliverables"):
        package["deliverables"] = _infer_package_deliverables(
            str(package.get("user_goal") or fallback_query or "")
        )
    if not package.get("success_criteria"):
        package["success_criteria"] = _infer_package_success_criteria(
            str(package.get("user_goal") or fallback_query or "")
        )
        package["success_criteria_source"] = "generic_fallback"
    elif not package.get("success_criteria_source"):
        package["success_criteria_source"] = (
            "generic" if _success_criteria_is_generic(package["success_criteria"])
            else "provided"
        )
    if not package.get("user_goal") and fallback_query:
        package["user_goal"] = str(fallback_query).strip()
    return package


def selection_text_from_task_package(
    package: Any,
    *,
    query: str = "",
    goal: str = "",
    max_chars: int = 1200,
) -> str:
    """Build brief-ranking text from package fields (prefer structured over prose dump).

    Used by the scheduler so auto-selection is driven by handoff contract fields,
    not by long expanded supervisor monologues.
    """
    pkg = package if isinstance(package, dict) else {}
    parts: List[str] = []

    def add(text: Any) -> None:
        s = str(text or "").strip()
        if s:
            parts.append(s)

    add(pkg.get("title"))
    add(pkg.get("functional_scope"))
    add(pkg.get("user_goal"))
    # Keep background short — often contains think notes.
    bg = str(pkg.get("background") or "").strip()
    if bg:
        parts.append(_truncate_text(bg, 240))

    for key in ("requirements", "deliverables", "success_criteria", "constraints", "assumptions"):
        for item in pkg.get(key) or []:
            add(item)

    scope = pkg.get("scope") if isinstance(pkg.get("scope"), dict) else {}
    for item in scope.get("in_scope") or []:
        add(item)
    for item in scope.get("out_of_scope") or []:
        add(f"不做:{item}")

    for mat in pkg.get("materials") or []:
        if isinstance(mat, dict):
            add(" ".join(x for x in (mat.get("path"), mat.get("summary")) if x))
        else:
            add(mat)

    structured = " ".join(parts).strip()
    # Only fall back to freeform query when package is thin.
    if len(structured) < 24:
        add(goal)
        add(_truncate_text(query, 400))
    elif query and str(pkg.get("user_goal") or "").strip() != str(query or "").strip():
        # Short query as hint only when different from goal (avoid double long dump).
        q = str(query or "").strip()
        if q and len(q) <= 160:
            add(q)

    text = " ".join(parts).strip()
    return _truncate_text(text, max_chars) if max_chars > 0 else text


def extract_confirmed_task_package(container: Any) -> Dict[str, Any]:
    """Pull the internal package from TaskIn meta/runtime context."""
    if isinstance(container, TaskIn):
        meta = container.meta if isinstance(container.meta, dict) else {}
        pkg = meta.get("confirmed_task_package")
        if isinstance(pkg, dict) and pkg:
            return dict(pkg)
        rt = container.runtime_context if isinstance(container.runtime_context, dict) else {}
        pkg = rt.get("confirmed_task_package")
        if isinstance(pkg, dict) and pkg:
            return dict(pkg)
        return {}
    if not isinstance(container, dict):
        return {}
    meta = container.get("meta")
    if isinstance(meta, dict) and isinstance(meta.get("confirmed_task_package"), dict):
        return dict(meta["confirmed_task_package"])
    runtime = container.get("runtime_context")
    if isinstance(runtime, dict) and isinstance(runtime.get("confirmed_task_package"), dict):
        return dict(runtime["confirmed_task_package"])
    return {}


@dataclass
class BlockArtifact:
    data: Any
    data_type: str
    source: str
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "data": self.data,
            "data_type": self.data_type,
            "source": self.source,
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "BlockArtifact":
        return cls(
            data=raw.get("data"),
            data_type=str(raw.get("data_type") or "").strip(),
            source=str(raw.get("source") or "").strip(),
            metadata=_normalize_dict(raw.get("metadata")),
        )


@dataclass
class TaskArtifacts:
    file_names: List[str] = field(default_factory=list)
    structured_data: Dict[str, Any] = field(default_factory=dict)
    block_payloads: List[BlockArtifact] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "file_names": list(self.file_names),
            "structured_data": dict(self.structured_data),
            "block_payloads": [item.to_dict() for item in self.block_payloads],
        }

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "TaskArtifacts":
        payloads: List[BlockArtifact] = []
        for item in raw.get("block_payloads") or []:
            if isinstance(item, BlockArtifact):
                payloads.append(item)
            elif isinstance(item, dict):
                payloads.append(BlockArtifact.from_dict(item))
        return cls(
            file_names=normalize_text_list(raw.get("file_names")),
            structured_data=_normalize_dict(raw.get("structured_data")),
            block_payloads=payloads,
        )


@dataclass
class TaskLineage:
    input_block_ids: List[int] = field(default_factory=list)
    consumed_block_ids: List[int] = field(default_factory=list)
    derived_from_block_ids: List[int] = field(default_factory=list)
    produced_block_ids: List[int] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "input_block_ids": list(self.input_block_ids),
            "consumed_block_ids": list(self.consumed_block_ids),
            "derived_from_block_ids": list(self.derived_from_block_ids),
            "produced_block_ids": list(self.produced_block_ids),
        }

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "TaskLineage":
        return cls(
            input_block_ids=normalize_int_list(raw.get("input_block_ids")),
            consumed_block_ids=normalize_int_list(raw.get("consumed_block_ids")),
            derived_from_block_ids=normalize_int_list(raw.get("derived_from_block_ids")),
            produced_block_ids=normalize_int_list(raw.get("produced_block_ids")),
        )


@dataclass
class TaskNextContext:
    append_block_ids: List[int] = field(default_factory=list)
    append_file_names: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "append_block_ids": list(self.append_block_ids),
            "append_file_names": list(self.append_file_names),
        }

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "TaskNextContext":
        return cls(
            append_block_ids=normalize_int_list(raw.get("append_block_ids")),
            append_file_names=normalize_text_list(raw.get("append_file_names")),
        )


@dataclass
class TaskOut:
    success: bool
    summary: str = ""
    output_text: str = ""
    source: str = ""
    steps: List[Dict[str, Any]] = field(default_factory=list)
    artifacts: TaskArtifacts = field(default_factory=TaskArtifacts)
    lineage: TaskLineage = field(default_factory=TaskLineage)
    next_context: TaskNextContext = field(default_factory=TaskNextContext)
    meta: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "success": bool(self.success),
            "summary": self.summary,
            "output_text": self.output_text,
            "source": self.source,
            "steps": list(self.steps),
            "artifacts": self.artifacts.to_dict(),
            "lineage": self.lineage.to_dict(),
            "next_context": self.next_context.to_dict(),
            "meta": dict(self.meta),
        }

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "TaskOut":
        return cls(
            success=bool(raw.get("success")),
            summary=str(raw.get("summary") or "").strip(),
            output_text=str(raw.get("output_text") or "").strip(),
            source=str(raw.get("source") or "").strip(),
            steps=[item for item in (raw.get("steps") or []) if isinstance(item, dict)],
            artifacts=TaskArtifacts.from_dict(_normalize_dict(raw.get("artifacts"))),
            lineage=TaskLineage.from_dict(_normalize_dict(raw.get("lineage"))),
            next_context=TaskNextContext.from_dict(_normalize_dict(raw.get("next_context"))),
            meta=_normalize_dict(raw.get("meta")),
        )


def ensure_task_in(value: Any, *, route: str = "", query: str = "") -> TaskIn:
    if isinstance(value, TaskIn):
        return value
    if isinstance(value, dict):
        return TaskIn.from_dict(value)
    return TaskIn(
        task_id=_new_task_id(route or "task"),
        route=str(route or "").strip(),
        query=str(query or value or "").strip(),
    )


def ensure_task_out(value: Any) -> TaskOut:
    if isinstance(value, TaskOut):
        return value
    if isinstance(value, dict):
        return TaskOut.from_dict(value)
    return TaskOut(success=False, summary=str(value or "").strip(), output_text=str(value or "").strip())


def build_context_items_from_blocks(
    data_manager: Any,
    block_ids: Sequence[int],
    *,
    max_items: int = 8,
    max_item_chars: int = 1600,
    consumption_mode: str,
) -> List[CtxItem]:
    if data_manager is None:
        return []

    mode = normalize_block_consumption_mode(consumption_mode)
    if mode == "none":
        return []
    deliver_content = mode in {"full", "material"}

    items: List[CtxItem] = []
    for priority, block_id in enumerate(normalize_int_list(block_ids), start=1):
        if len(items) >= max_items:
            break
        block = data_manager.get_block(int(block_id))
        if block is None:
            continue
        content = ""
        if deliver_content and hasattr(data_manager, "get_block_text"):
            try:
                content = str(data_manager.get_block_text(int(block_id), max_chars=max_item_chars) or "").strip()
            except Exception:
                content = ""
        items.append(
            CtxItem(
                id=f"block:{block.id}",
                kind="data_block",
                block_id=block.id,
                title=f"{block.type} | {block.source}",
                summary=str(block.summary or "").strip(),
                content=content,
                source=str(block.source or "").strip(),
                delivery=mode if content else "summary",
                priority=priority,
                meta={
                    "type": block.type,
                    "timestamp": block.timestamp,
                    "parent_id": block.parent_id,
                    "is_chunked": bool(block.is_chunked),
                    "metadata": {
                        key: value
                        for key, value in dict(block.metadata or {}).items()
                        if not str(key).startswith("_")
                    },
                },
            )
        )
    return items


def render_context_items(
    items: Sequence[CtxItem | Dict[str, Any]],
    *,
    file_names: Optional[Sequence[str]] = None,
    max_chars: int = 6000,
    include_content: bool = True,
) -> str:
    lines: List[str] = []
    used = 0

    normalized_items: List[CtxItem] = []
    for item in items:
        if isinstance(item, CtxItem):
            normalized_items.append(item)
        elif isinstance(item, dict):
            normalized_items.append(CtxItem.from_dict(item))

    normalized_file_names = normalize_text_list(file_names)
    if normalized_file_names:
        block = "Files:\n" + "\n".join([f"- {name}" for name in normalized_file_names]) + "\n"
        if len(block) >= max_chars:
            return block[:max_chars]
        lines.append(block.rstrip())
        used += len(block)

    for item in normalized_items:
        entry_lines = [f"[{item.id}] {item.kind} | {item.source or item.title or 'context'}"]
        if item.title and item.source and item.title != item.source:
            entry_lines.append(f"Title: {item.title}")
        if item.summary:
            entry_lines.append(f"Summary: {item.summary}")
        if include_content and item.content:
            entry_lines.append("Content:")
            entry_lines.append(item.content)
        entry = "\n".join(entry_lines).strip() + "\n"
        if used + len(entry) > max_chars:
            remaining = max_chars - used
            if remaining <= 0:
                break
            entry = entry[:remaining] + "...[truncated]"
            lines.append(entry)
            used = max_chars
            break
        lines.append(entry.rstrip())
        used += len(entry)

    return "\n\n".join([line for line in lines if line]).strip()


def build_task_in(
    *,
    route: str,
    query: str,
    goal: str = "",
    data_manager: Any = None,
    source_block_ids: Optional[Sequence[int]] = None,
    file_names: Optional[Sequence[str]] = None,
    module_args: Optional[Dict[str, Any]] = None,
    capability: Optional[Dict[str, Any]] = None,
    constraints: Optional[Dict[str, Any]] = None,
    runtime_context: Optional[Dict[str, Any]] = None,
    meta: Optional[Dict[str, Any]] = None,
    max_items: int = 8,
    max_item_chars: int = 1600,
    block_consumption: str,
) -> TaskIn:
    consumption_mode = normalize_block_consumption_mode(block_consumption)
    block_ids = (
        []
        if consumption_mode == "none"
        else normalize_int_list(source_block_ids)
    )
    context_items = build_context_items_from_blocks(
        data_manager,
        block_ids,
        max_items=max_items,
        max_item_chars=max_item_chars,
        consumption_mode=consumption_mode,
    )
    return TaskIn(
        task_id=_new_task_id(route),
        route=str(route or "").strip(),
        query=str(query or "").strip(),
        goal=str(goal or "").strip(),
        module_args=dict(module_args or {}),
        context=TaskContext(
            source_block_ids=block_ids,
            items=context_items,
            file_names=normalize_text_list(file_names),
            consumption_mode=consumption_mode,
        ),
        capability=TaskCapability.from_dict(_normalize_dict(capability)),
        constraints=TaskConstraints.from_dict(_normalize_dict(constraints)),
        runtime_context=dict(runtime_context or {}),
        meta=dict(meta or {}),
    )


def task_in_runtime_context(task_input: TaskIn | Dict[str, Any]) -> Dict[str, Any]:
    packet = ensure_task_in(task_input)
    runtime = dict(packet.runtime_context)
    capability = packet.capability
    constraints = packet.constraints

    if capability.allowed_tool_keys:
        runtime.setdefault("allowed_tool_keys", list(capability.allowed_tool_keys))
    if packet.context.file_names:
        runtime.setdefault("file_names", list(packet.context.file_names))
    confirmed_task_package = packet.meta.get("confirmed_task_package")
    if isinstance(confirmed_task_package, dict) and confirmed_task_package:
        runtime.setdefault("confirmed_task_package", dict(confirmed_task_package))

    if constraints.work_dir:
        runtime.setdefault("work_dir", constraints.work_dir)
    if constraints.network_enabled is not None:
        runtime.setdefault("network_enabled", constraints.network_enabled)
    if constraints.read_only is not None:
        runtime.setdefault("read_only", constraints.read_only)
    if constraints.max_steps is not None:
        runtime.setdefault("max_steps", constraints.max_steps)
    if constraints.file_system_read_paths:
        runtime["file_system_read_paths"] = list(constraints.file_system_read_paths)
    if constraints.file_system_write_paths:
        runtime["file_system_write_paths"] = list(constraints.file_system_write_paths)
    if constraints.file_system_fixed_paths:
        runtime["file_system_fixed_paths"] = list(constraints.file_system_fixed_paths)
    if constraints.file_system_normalize_workspace_prefix is not None:
        runtime["file_system_normalize_workspace_prefix"] = bool(
            constraints.file_system_normalize_workspace_prefix
        )
    # Always mirror capability keys after handoff normalize
    if capability.allowed_tool_keys:
        runtime["allowed_tool_keys"] = list(capability.allowed_tool_keys)
    runtime.update(dict(constraints.extra or {}))
    return runtime


def _record_one_block(data_manager: Any, data_lock: Any, artifact: BlockArtifact) -> Optional[int]:
    if data_manager is None or not artifact.data_type or not artifact.source:
        return None
    if data_lock is not None:
        with data_lock:
            return data_manager.add_data(
                artifact.data,
                data_type=artifact.data_type,
                source=artifact.source,
                metadata=dict(artifact.metadata or {}),
            )
    return data_manager.add_data(
        artifact.data,
        data_type=artifact.data_type,
        source=artifact.source,
        metadata=dict(artifact.metadata or {}),
    )


def record_task_out(
    task_out: TaskOut | Dict[str, Any],
    *,
    data_manager: Any = None,
    data_lock: Any = None,
) -> TaskOut:
    out = ensure_task_out(task_out)
    produced_ids = list(out.lineage.produced_block_ids)
    recorded = False

    if out.artifacts.file_names and not out.next_context.append_file_names:
        out.next_context.append_file_names = normalize_text_list(out.artifacts.file_names)

    for artifact in out.artifacts.block_payloads:
        metadata = dict(artifact.metadata or {})
        if out.lineage.input_block_ids and "input_block_ids" not in metadata:
            metadata["input_block_ids"] = list(out.lineage.input_block_ids)
        if out.lineage.consumed_block_ids and "consumed_block_ids" not in metadata:
            metadata["consumed_block_ids"] = list(out.lineage.consumed_block_ids)
        derived = out.lineage.derived_from_block_ids or out.lineage.input_block_ids
        if derived and "derived_from_block_ids" not in metadata:
            metadata["derived_from_block_ids"] = list(derived)
        if out.meta.get("route") and "route" not in metadata:
            metadata["route"] = out.meta.get("route")
        artifact.metadata = metadata
        block_id = _record_one_block(data_manager, data_lock, artifact)
        if block_id is None:
            continue
        recorded = True
        produced_ids.append(int(block_id))

    out.lineage.produced_block_ids = normalize_int_list(produced_ids)
    if out.lineage.produced_block_ids:
        out.next_context.append_block_ids = normalize_int_list(
            list(out.next_context.append_block_ids) + list(out.lineage.produced_block_ids)
        )
    if recorded:
        out.artifacts.block_payloads = []
    return out


def task_out_to_response(task_out: TaskOut | Dict[str, Any]) -> Dict[str, Any]:
    out = ensure_task_out(task_out)
    block_ids = normalize_int_list(
        out.next_context.append_block_ids or out.lineage.produced_block_ids
    )
    file_names = normalize_text_list(
        out.next_context.append_file_names or out.artifacts.file_names
    )
    result_payload: Dict[str, Any] = dict(out.artifacts.structured_data or {})
    result_payload["task_out"] = out.to_dict()
    result_payload["lineage"] = out.lineage.to_dict()
    result_payload["next_context"] = out.next_context.to_dict()
    if file_names:
        result_payload["file_names"] = file_names
    if block_ids:
        result_payload["data_block_ids"] = block_ids

    response_state = str(out.meta.get("response_state") or "").strip().lower()
    if response_state not in {"completed", "needs_user_input", "failed"}:
        response_state = ""
    if response_state:
        result_payload["response_state"] = response_state

    message = out.output_text or out.summary or ("Task completed." if out.success else "Task failed.")
    response = {
        "success": bool(out.success),
        "message": message,
        "steps": list(out.steps),
        "source": out.source or str(out.meta.get("route") or "").strip(),
        "result": result_payload,
    }
    if response_state:
        response["response_state"] = response_state
    return response


def extract_task_out(response: Any) -> Optional[TaskOut]:
    if isinstance(response, TaskOut):
        return response
    if not isinstance(response, dict):
        return None
    root_task_out = response.get("task_out")
    if isinstance(root_task_out, TaskOut):
        return root_task_out
    if isinstance(root_task_out, dict):
        return TaskOut.from_dict(root_task_out)
    payload = response.get("result") if isinstance(response.get("result"), dict) else {}
    raw_task_out = payload.get("task_out") if isinstance(payload, dict) else None
    if isinstance(raw_task_out, TaskOut):
        return raw_task_out
    if isinstance(raw_task_out, dict):
        return TaskOut.from_dict(raw_task_out)
    return None
