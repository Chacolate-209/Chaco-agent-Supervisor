"""Middle-layer executor resolution for ``delegate_agent``.

The supervisor hands over an objective, never an executor choice. The scheduler
may select the bounded local Toolkit for simple file operations; substantive or
professional work is admitted to configured CLIs.
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Sequence, Tuple

from server.app.core_tool.core.task_io import selection_text_from_task_package
from .providers import LOCAL_CLI_PROVIDERS, normalize_provider_id

TOOLKIT_TARGET = "toolkit"
TOOLKIT_ENTRY_ID = "toolkit.local"

_CLI_NAMES = frozenset(LOCAL_CLI_PROVIDERS)


def normalize_requested_target(value: Any) -> str:
    text = str(value or "auto").strip().lower() or "auto"
    return text if text in {"auto", TOOLKIT_TARGET} else normalize_provider_id(text)


def is_toolkit_target(value: Any) -> bool:
    return normalize_requested_target(value) == TOOLKIT_TARGET


def _find_entry_id(brief_items: Optional[Sequence[Dict[str, Any]]], target: str) -> Optional[str]:
    want = str(target or "").strip().lower()
    if not want:
        return None
    for item in brief_items or []:
        if not isinstance(item, dict):
            continue
        ref = item.get("ref") if isinstance(item.get("ref"), dict) else {}
        t = str(ref.get("target") or item.get("target") or "").strip().lower()
        eid = str(item.get("id") or "").strip()
        if t == want or eid.lower() == want:
            return eid or None
        if want == TOOLKIT_TARGET and (
            eid.lower() == TOOLKIT_ENTRY_ID or str(item.get("kind") or "") == "toolkit_runtime"
        ):
            return eid or TOOLKIT_ENTRY_ID
    return TOOLKIT_ENTRY_ID if want == TOOLKIT_TARGET else None


def toolkit_cannot_deliver(package: Optional[Dict[str, Any]]) -> bool:
    """Toolkit is a file utility; Office/creative deliverables belong to a CLI."""
    if not isinstance(package, dict):
        return False
    chunks: List[str] = []
    # Use the package's own deliverable/title boundary, not incidental words in
    # a requirements paragraph such as "用于制作 PPT 的素材盘点".
    for key in ("title", "functional_scope", "deliverables"):
        value = package.get(key)
        if isinstance(value, list):
            chunks.extend(str(item or "") for item in value)
        elif value:
            chunks.append(str(value))
    text = " ".join(chunks).lower()
    office_markers = (
        ".pptx",
        ".docx",
        ".xlsx",
        ".pdf",
        "powerpoint",
        "幻灯片",
        "演示文稿",
        "ppt",
        "演讲稿",
        "逐页讲稿",
    )
    if any(marker in text for marker in office_markers):
        return True
    # A package that explicitly asks for code/implementation is also outside
    # the lightweight file utility, even if no extension is spelled out.
    code_markers = ("写代码", "实现功能", "修改代码", "代码实现", "跑测试")
    return any(marker in text for marker in code_markers)


def toolkit_broad_scan_request(task_text: str) -> bool:
    """Broad inventory/scan is multi-step work, not one lightweight file op."""
    text = str(task_text or "").lower()
    markers = ("盘点", "扫描", "全部文件", "整个工作区", "递归", "资料收集", "材料清单", "文件清单", "遍历")
    return any(marker in text for marker in markers)


def resolve_executor(
    *,
    task_text: str,
    requested_target: str = "auto",
    brief_items: Optional[Sequence[Dict[str, Any]]] = None,
    task_package: Optional[Dict[str, Any]] = None,
) -> Tuple[str, Dict[str, Any]]:
    """Return (executor_kind, selection_meta).

    executor_kind:
      - "toolkit"
      - "cli"
    """
    requested = normalize_requested_target(requested_target)
    brief_list = [item for item in (brief_items or []) if isinstance(item, dict)]
    package = task_package if isinstance(task_package, dict) else None
    rank_text = selection_text_from_task_package(
        package,
        query=task_text or "",
        goal="",
    ) or str(task_text or "").strip()

    if requested == TOOLKIT_TARGET and (
        toolkit_cannot_deliver(package)
        or (not package and toolkit_broad_scan_request(task_text))
    ):
        return "cli", {
            "source": "toolkit_capability_guard",
            "executor": "cli",
            "requested_target": requested_target,
            "resolved_order": [],
            "selected_target": "",
            "selected_capability_id": None,
            "selection_reason": (
                "toolkit 只能做文件盘点/轻量读写；该任务包含 Office/代码交付，"
                "改由 CLI 能力选择器派单"
            ),
            "scores": [],
            "selection_text": rank_text[:240],
        }

    if requested == TOOLKIT_TARGET:
        meta = {
            "source": "explicit_target",
            "executor": "toolkit",
            "requested_target": requested_target,
            "resolved_order": [TOOLKIT_TARGET],
            "selected_target": TOOLKIT_TARGET,
            "selected_capability_id": _find_entry_id(brief_list, TOOLKIT_TARGET) or TOOLKIT_ENTRY_ID,
            "selection_reason": "user or route requested toolkit/local dispatch executor",
            "scores": [],
            "selection_text": rank_text[:240],
        }
        return "toolkit", meta

    if requested != "auto" and requested in _CLI_NAMES:
        meta = {
            "source": "explicit_target",
            "executor": "cli",
            "requested_target": requested,
            "resolved_order": [requested],
            "selected_target": requested,
            "selected_capability_id": _find_entry_id(brief_list, requested),
            "selection_reason": f"user requested target={requested}",
            "scores": [],
            "cli_target_order": [requested],
            "selection_text": rank_text[:240],
        }
        return "cli", meta

    if requested != "auto":
        meta = {
            "source": "unsupported_target_fallback",
            "executor": "cli",
            "requested_target": requested,
            "resolved_order": [],
            "selected_target": "",
            "selected_capability_id": None,
            "selection_reason": f"unsupported executor target={requested}; scheduler will select a CLI",
            "scores": [],
            "selection_text": rank_text[:240],
        }
        return "cli", meta

    meta = {
        "source": "scheduler_auto_cli",
        "executor": "cli",
        "requested_target": "auto",
        "resolved_order": [],
        "selected_target": "",
        "selected_capability_id": None,
        "selection_reason": "auto dispatch enters the CLI capability selector; no keyword route is applied",
        "scores": [],
        "selection_text": rank_text[:240],
        "cli_admission": True,
    }
    return "cli", meta
