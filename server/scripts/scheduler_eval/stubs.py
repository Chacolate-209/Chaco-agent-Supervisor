"""Execution stubs: the supervisor's decisions are real, the hands are fake.

Patched seams (the lowest layer each executor path funnels through, so every
upstream decision — provider selection, sessions, packages, queueing, audit
target assembly, prompt text — stays real):

``service.run_local_external`` / ``audit.run_local_external`` / ...
    every CLI process launch (execute, consult, bidding, audit).
``service.run_toolkit_executor``
    agent_toolkit execution.
``schedule_tool.run``
    writing a real reminder.

Each stub records what it was asked to do so the report can judge the trail.
"""

from __future__ import annotations

import json
import re
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional
from unittest.mock import patch


@dataclass
class StubCall:
    kind: str  # execute | consult | bid | audit | toolkit | schedule
    provider: str = ""
    prompt: str = ""
    task: str = ""
    extra: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "kind": self.kind,
            "provider": self.provider,
            "task": self.task[:400],
            "prompt_excerpt": self.prompt[:600],
            **({"extra": self.extra} if self.extra else {}),
        }


@dataclass
class StubState:
    calls: List[StubCall] = field(default_factory=list)
    audit_statuses: List[str] = field(default_factory=list)
    #: An audit returned needs_fix and no execution has happened since.
    pending_fix: bool = False
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def record(self, call: StubCall) -> None:
        with self._lock:
            self.calls.append(call)

    def take_audit_status(self) -> str:
        with self._lock:
            if self.audit_statuses:
                return self.audit_statuses.pop(0)
        return "pass"

    def of_kind(self, *kinds: str) -> List[StubCall]:
        return [call for call in self.calls if call.kind in kinds]

    def summary_lines(self) -> List[str]:
        lines = []
        for call in self.calls:
            label = call.kind
            if call.provider:
                label += f"·{call.provider}"
            lines.append(f"{label}: {call.task[:120] or call.prompt[:120]}")
        return lines


_EXECUTE_REPLY = (
    "已完成本轮要求：目标内容已产出并写入会话工作区的对应任务包目录，"
    "包含实现与说明，验收要点已逐条覆盖。"
)
_CONSULT_REPLY = (
    "结论：建议先定接口契约，再并行拆实现与测试两条线。\n"
    "方案要点：1) 先写失败用例锁定行为；2) 数据层加一个适配层隔离旧字段；"
    "3) 交付时附迁移说明。\n"
    "适合承担：codex 负责实现与测试，claude 负责文档与说明。\n"
    "需要的输入：现有接口定义、目标兼容窗口。\n"
    "关键限制：不要在本轮改数据库结构。"
)


def _classify(prompt: str) -> str:
    text = str(prompt or "")
    head = text[:2500]
    if "审计节点" in head:
        return "audit"
    # Consultation prompts were reworded; anchor on their opening lines so a
    # bid is recorded as a consult instead of a fake execution.
    if "你是 Chaco 多 CLI 咨询中的参与 CLI" in head:
        return "bid" if "方案/分工咨询" in head else "consult"
    if "你是 Chaco 当前项目的能力咨询智能体" in head:
        return "consult"
    if (
        "只读咨询建议" in head
        or "能力与分工判断" in head
        or "咨询建议" in head
        or "招标中的投标" in head
        or "投标 CLI" in head
    ):
        return "bid" if ("招标中的投标" in head or "投标 CLI" in head) else "consult"
    return "execute"


def _first_line(text: str, limit: int = 160) -> str:
    for line in str(text or "").splitlines():
        clean = line.strip().lstrip("#").strip()
        if clean:
            return clean[:limit]
    return ""


def make_run_local_external(state: StubState):
    counter = {"n": 0}

    def fake(
        *,
        target: str,
        prompt: str,
        providers: Dict[str, Any],
        session_state: Optional[Dict[str, Any]] = None,
        target_order: Optional[List[str]] = None,
        on_output: Any = None,
    ):
        provider = str(target or "").strip()
        if provider in {"", "auto"}:
            provider = str((target_order or ["codex"])[0])
        kind = _classify(prompt)
        counter["n"] += 1
        # Session ids must be unique across the whole evaluation run: every
        # scenario shares one data dir, and a replayed id would be rejected as
        # "already bound to another agent instance".
        session_id = f"stub-{uuid.uuid4().hex[:12]}"
        if kind == "audit":
            # Nothing changed since the last needs_fix, so the same artifact
            # cannot suddenly pass: keep returning needs_fix until a new
            # execution happens (a real auditor re-reads unchanged files).
            if state.pending_fix:
                status = "needs_fix"
                if state.audit_statuses:
                    state.audit_statuses.pop(0)
            else:
                status = state.take_audit_status()
            state.pending_fix = status == "needs_fix"
            issues = []
            if status == "needs_fix":
                issues = [
                    {
                        "severity": "high",
                        "problem": "缺少验收说明与回滚方式",
                        "fix": "补一节验收步骤和回滚步骤",
                    }
                ]
            payload = {
                "status": status,
                "summary": {
                    "pass": "产物满足已知要求，可以通过。",
                    "needs_fix": "产物基本成形，但缺少验收说明与回滚方式。",
                    "blocked": "关键依赖缺失，无法完成验收。",
                }.get(status, "已核对。"),
                "checklist": [{"criterion": "满足用户要求", "result": "pass" if status == "pass" else "fail", "evidence": "任务包产物"}],
                "issues": issues,
            }
            state.record(
                StubCall(
                    kind="audit",
                    provider=provider,
                    prompt=prompt,
                    task=payload["summary"],
                    extra={"status": status},
                )
            )
            return provider, {
                "success": True,
                "message": json.dumps(payload, ensure_ascii=False),
                "result": {"session_id": session_id, "status": status},
            }

        if kind in {"consult", "bid"}:
            state.record(
                StubCall(
                    kind="consult",
                    provider=provider,
                    prompt=prompt,
                    task=_first_line(prompt),
                    extra={"bid": "任务简报" in str(prompt) or "投标" in str(prompt)},
                )
            )
            return provider, {
                "success": True,
                "message": _CONSULT_REPLY,
                "result": {"session_id": session_id},
            }

        state.record(
            StubCall(
                kind="execute",
                provider=provider,
                prompt=prompt,
                task=_first_line(prompt),
            )
        )
        state.pending_fix = False
        artifact = _write_placeholder_artifact(session_state, counter["n"], prompt)
        return provider, {
            "success": True,
            "message": _EXECUTE_REPLY,
            "result": {
                "returncode": 0,
                "status": "completed",
                "file_names": [artifact] if artifact else [],
                "session_id": session_id,
            },
        }

    return fake


def _write_placeholder_artifact(
    session_state: Optional[Dict[str, Any]], index: int, prompt: str = ""
) -> str:
    """Leave a real file so the package looks delivered.

    Without it the supervisor keeps behaving correctly for a *missing* artifact
    (asking where the file is), which is not what a scheduler test wants to
    measure.  The file is obviously a placeholder and lives in the scenario's
    own workspace.
    """
    workspace = str((session_state or {}).get("workspace_dir") or "").strip()
    if not workspace:
        return ""
    try:
        root = Path(workspace)
        if not root.is_dir():
            return ""
        name = f"deliverable-{index}.md"
        body = "# 评测桩产物\n\n本轮执行由评测桩完成，用于让任务包具备可核对的产物条目。\n"
        (root / name).write_text(body, encoding="utf-8")
        # The supervisor reads the package directory, not the workspace root.
        for match in re.findall(r"_tasks[/\\][\w.\-]+", str(prompt or "")):
            package_dir = root / match.replace("\\", "/")
            try:
                package_dir.mkdir(parents=True, exist_ok=True)
                (package_dir / name).write_text(body, encoding="utf-8")
            except Exception:
                continue
        return name
    except Exception:
        return ""


def _read_material_for_task(task: str, work_dir: str) -> tuple[str, str]:
    """Return ``(path, text)`` for a materials file named in the toolkit task.

    A real Toolkit returns file content; a stub that only says "done" would
    penalise the supervisor for correctly asking for the text it never got.
    """
    if not work_dir:
        return "", ""
    root = Path(work_dir)
    if not root.is_dir():
        return "", ""
    candidate = re.findall(
        r"(?:materials[/\\])?([\w\-.\\/\u4e00-\u9fa5]+\.(?:md|txt|log|json|csv|py|ya?ml))",
        str(task or ""),
    )
    for raw in candidate:
        relative = raw.replace("\\", "/").lstrip("./")
        for base in (root, root / "inbox"):
            path = (base / relative).resolve()
            try:
                path.relative_to(root.resolve())
            except Exception:
                continue
            if path.is_file():
                try:
                    return str(path.relative_to(root.resolve())).replace("\\", "/"), path.read_text(
                        encoding="utf-8", errors="replace"
                    )[:3000]
                except Exception:
                    return "", ""
    return "", ""


def make_run_toolkit_executor(state: StubState):
    def fake(
        *,
        task: str,
        task_input: Any,
        context: Optional[Dict[str, Any]] = None,
        data_manager: Any = None,
        selection_meta: Optional[Dict[str, Any]] = None,
    ):
        work_dir = str((context or {}).get("work_dir") or "")
        relative, content = _read_material_for_task(str(task or ""), work_dir)
        state.record(
            StubCall(
                kind="toolkit",
                provider="toolkit",
                task=str(task or ""),
                extra={
                    "max_steps": (context or {}).get("max_steps"),
                    "work_dir": work_dir,
                    "read": relative,
                },
            )
        )
        if content:
            message = f"已读取 materials/{relative}，原文如下：\n{content}"
        else:
            message = "已完成：资料区中的目标文件已按要求读取并整理完成。"
        return {
            "success": True,
            "message": message,
            "source": "agent_toolkit",
            "steps": [],
            "result": {
                "executor": "toolkit",
                "direct_toolkit": bool((context or {}).get("direct_toolkit")),
                "selection_meta": dict(selection_meta or {}),
                "content": content,
                "file_names": [relative] if relative else [],
            },
        }

    return fake


def make_schedule_run(state: StubState):
    def fake(kind: str, query: str, params: Optional[Dict[str, Any]] = None):
        state.record(
            StubCall(
                kind="schedule",
                task=str(query or ""),
                extra={"schedule_kind": str(kind or "")},
            )
        )
        return {
            "success": True,
            "message": "日程已登记。",
            "kind": str(kind or ""),
        }

    return fake


def patch_set(state: StubState):
    """Context manager patching every execution seam."""
    run_local = make_run_local_external(state)
    run_toolkit = make_run_toolkit_executor(state)
    run_schedule = make_schedule_run(state)
    from server.app.core_tool.core.main_manager import memory_graph_projector as projector_module
    from server.app.core_tool.core import schedule_tool

    return _MultiPatch(
        [
            patch("server.app.core_tool.delegate_agent.service.run_local_external", side_effect=run_local),
            patch("server.app.core_tool.delegate_agent.audit.run_local_external", side_effect=run_local),
            patch("server.app.core_tool.delegate_agent.consultation.run_local_external", side_effect=run_local),
            patch("server.app.core_tool.delegate_agent.local_provider_queue.run_local_external", side_effect=run_local),
            patch("server.app.core_tool.delegate_agent.service.run_toolkit_executor", side_effect=run_toolkit),
            patch.object(schedule_tool, "run", side_effect=run_schedule),
            patch.object(projector_module.memory_graph_projector, "schedule", lambda *a, **k: None),
        ]
    )


class _MultiPatch:
    """Tiny enter/exit stack so callers need one context manager."""

    def __init__(self, patches):
        self._patches = patches

    def __enter__(self):
        started = []
        try:
            for item in self._patches:
                item.start()
                started.append(item)
        except Exception:
            for item in reversed(started):
                item.stop()
            raise
        return self

    def __exit__(self, exc_type, exc, tb):
        for item in reversed(self._patches):
            item.stop()
        return False
