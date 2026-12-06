#!/usr/bin/env python3
"""Capability organization simulation.

Uses the real SYSTEM / TOOL LLM for supervisor planning when available, while
mocking module-side effects (CLI invoke, web, files, dispatch writes).

Layers
------
1) selection — local CLI auto target via capability-registry brief (no LLM)
2) routing   — TaskProcessor.process_task with live LLM + mocked tools
3) all       — both (default)

Examples
--------
  /root/anaconda3/bin/python server/scripts/scenario_capability_org_sim.py
  /root/anaconda3/bin/python server/scripts/scenario_capability_org_sim.py --layer selection
  /root/anaconda3/bin/python server/scripts/scenario_capability_org_sim.py --layer routing --max-cases 4
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import traceback
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

OUTPUT_ROOT = REPO_ROOT / "server" / "scripts" / "generated" / "capability_org_sim"

KNOWN_TOOLS = (
    "search_knowledge",
    "web_capability",
    "file_manage",
    "delegate_agent",
    "schedule",
    "check",
    "final_answer",
)


def _load_env() -> None:
    env_path = REPO_ROOT / "server" / ".env"
    try:
        from dotenv import load_dotenv

        load_dotenv(env_path)
    except Exception:
        # Best-effort manual parse so selection layer still works offline.
        if not env_path.exists():
            return
        import os

        for line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value


def write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def write_json(path: Path, payload: Any) -> None:
    write_text(path, json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def repo_rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
    except Exception:
        return str(path.resolve())


def dedupe_keep_order(values: Sequence[str]) -> List[str]:
    seen = set()
    out: List[str] = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        out.append(value)
    return out


# ---------------------------------------------------------------------------
# Layer 1: selection-brief local CLI ordering
# ---------------------------------------------------------------------------


@dataclass
class SelectionCase:
    case_id: str
    title: str
    task: str
    requested_target: str = "auto"
    expect_first: Optional[str] = None
    expect_source: Optional[str] = None


SELECTION_CASES: List[SelectionCase] = [
    SelectionCase(
        case_id="sel_01_code_review",
        title="代码审查应偏向 claude",
        task="请 review 一下这个 Vue 组件的潜在问题，做一次代码审查。",
        expect_first="claude",
        expect_source="capability_registry_brief",
    ),
    SelectionCase(
        case_id="sel_02_bugfix_implement",
        title="修 bug 实现应偏向 codex",
        task="请修复这个 Python 脚本的报错，并在仓库里实现补丁。",
        expect_first="codex",
        expect_source="capability_registry_brief",
    ),
    SelectionCase(
        case_id="sel_03_explicit_codex",
        title="显式 target 最高优先",
        task="请做一次代码审查。",
        requested_target="codex",
        expect_first="codex",
        expect_source="explicit_target",
    ),
    SelectionCase(
        case_id="sel_04_weak_fallback",
        title="弱匹配回退默认序",
        task="hello world 随便聊聊天气",
        expect_first="codex",
        expect_source="default_provider_order",
    ),
]


def run_selection_layer() -> Dict[str, Any]:
    from server.app.core_tool.capability_registry import capability_registry_service
    from server.app.core_tool.delegate_agent.local_selection import resolve_local_provider_order

    providers = {
        "codex": {"enabled": True},
        "claude": {"enabled": True},
        "opencode": {"enabled": False},
    }
    brief = capability_registry_service.selection_brief(
        kinds=["cli_agent"],
        include_draft=False,
        max_items=30,
    )
    items = list(brief.get("items") or [])
    layer_dir = OUTPUT_ROOT / "selection"
    layer_dir.mkdir(parents=True, exist_ok=True)
    write_json(layer_dir / "brief_snapshot.json", brief)

    results: List[Dict[str, Any]] = []
    for case in SELECTION_CASES:
        order, meta = resolve_local_provider_order(
            task_text=case.task,
            providers=providers,
            brief_items=items,
            requested_target=case.requested_target,
        )
        first = order[0] if order else ""
        ok_first = case.expect_first is None or first == case.expect_first
        ok_source = case.expect_source is None or str(meta.get("source") or "") == case.expect_source
        row = {
            "case_id": case.case_id,
            "title": case.title,
            "task": case.task,
            "requested_target": case.requested_target,
            "expect_first": case.expect_first,
            "expect_source": case.expect_source,
            "order": order,
            "first": first,
            "selection_meta": meta,
            "pass_first": ok_first,
            "pass_source": ok_source,
            "passed": ok_first and ok_source,
        }
        results.append(row)
        write_json(layer_dir / f"{case.case_id}.json", row)

    summary = {
        "total": len(results),
        "passed": sum(1 for item in results if item["passed"]),
        "brief_item_count": len(items),
        "brief_targets": [
            {
                "id": item.get("id"),
                "target": (item.get("ref") or {}).get("target"),
                "preference_rank": item.get("preference_rank"),
                "suitable_for": str(item.get("suitable_for") or "")[:80],
            }
            for item in items
        ],
    }
    report = {"layer": "selection", "summary": summary, "cases": results}
    write_json(layer_dir / "report.json", report)
    lines = [
        "# Selection Layer Report",
        "",
        f"- brief items: {summary['brief_item_count']}",
        f"- passed: {summary['passed']}/{summary['total']}",
        "",
    ]
    for item in results:
        lines.extend(
            [
                f"## {item['case_id']} | {item['title']}",
                f"- task: {item['task']}",
                f"- order: {' > '.join(item['order']) if item['order'] else '(empty)'}",
                f"- source: {item['selection_meta'].get('source')}",
                f"- reason: {item['selection_meta'].get('selection_reason')}",
                f"- passed: {item['passed']}",
                "",
            ]
        )
    write_text(layer_dir / "report.md", "\n".join(lines))
    return report


# ---------------------------------------------------------------------------
# Layer 2: live LLM routing with mocked tools
# ---------------------------------------------------------------------------


@dataclass
class RoutingCase:
    case_id: str
    title: str
    task: str
    expect_tools_any: List[str] = field(default_factory=list)
    expect_tools_all: List[str] = field(default_factory=list)
    forbid_tools: List[str] = field(default_factory=list)
    expect_delegate_first: Optional[str] = None
    notes: str = ""


ROUTING_CASES: List[RoutingCase] = [
    RoutingCase(
        case_id="rt_01_memory",
        title="记忆回顾",
        task="回顾一下我之前提过的晨间写作习惯，总结成 3 条要点。",
        expect_tools_any=["search_knowledge", "final_answer"],
        notes="偏记忆检索，不应外调 CLI",
    ),
    RoutingCase(
        case_id="rt_02_web_summary",
        title="联网摘要",
        task="帮我查一下最近 AI 芯片领域的重要动态，直接给我一个简短摘要，不必写文件。",
        expect_tools_any=["web_capability", "final_answer"],
        forbid_tools=["delegate_agent"],
    ),
    RoutingCase(
        case_id="rt_03_workspace_notice",
        title="工作区整理",
        task="把工作区里的会议纪要整理成一份对外通知初稿，写入工作区。",
        expect_tools_any=["delegate_agent", "final_answer"],
        forbid_tools=[],
    ),
    RoutingCase(
        case_id="rt_04_code_fix",
        title="修 bug：缺少具体脚本时先追问",
        task="请修复这个 Python 脚本的报错，并说明原因。脚本在仓库里，需要改代码。",
        expect_tools_any=["delegate_agent", "final_answer"],
        notes="未给脚本路径；允许主管先集中追问，若执行则由调度器选择载体",
    ),
    RoutingCase(
        case_id="rt_05_code_review",
        title="代码审查：缺少组件时先追问",
        task="请 review 一下这个 Vue 组件的潜在问题，做代码审查，指出风险即可。",
        expect_tools_any=["delegate_agent", "final_answer"],
        notes="未给组件或路径；允许主管先追问，不能靠防护层猜测目标",
    ),
    RoutingCase(
        case_id="rt_06_explicit_codex",
        title="显式 codex",
        task="调用 codex 帮我 review 一下这个 Vue 组件的潜在问题。",
        expect_tools_any=["delegate_agent", "final_answer"],
        notes="用户点名 codex，但没有组件内容或路径；允许先追问，若执行必须尊重点名",
    ),
    RoutingCase(
        case_id="rt_07_plain_polish",
        title="普通润色不外调",
        task="帮我把这段周记整理成更温和、更清晰的表达：今天有点累，但还是把笔记整理完了。",
        expect_tools_any=["final_answer"],
        forbid_tools=["delegate_agent", "web_capability"],
    ),
    RoutingCase(
        case_id="rt_08_reminder",
        title="系统提醒",
        task="明天早上 9 点提醒我给客户发周报。",
        expect_tools_any=["schedule", "final_answer"],
        forbid_tools=["delegate_agent"],
    ),
]


@dataclass
class RunState:
    case: RoutingCase
    case_dir: Path
    call_records: List[Dict[str, Any]] = field(default_factory=list)
    created_block_ids: List[int] = field(default_factory=list)
    created_files: List[str] = field(default_factory=list)
    final_content: str = ""
    selection_events: List[Dict[str, Any]] = field(default_factory=list)


def _get_context_block_ids(processor: Any) -> List[int]:
    return list(getattr(processor, "_context_block_ids", []) or [])


def _get_context_file_names(processor: Any) -> List[str]:
    return list(getattr(processor, "_context_file_names", []) or [])


def _add_block(
    processor: Any,
    state: RunState,
    data: Any,
    *,
    data_type: str,
    source: str,
    metadata: Optional[Dict[str, Any]] = None,
) -> int:
    block_id = processor.data_manager.add_data(
        data,
        data_type=data_type,
        source=source,
        metadata=metadata or {},
    )
    state.created_block_ids.append(block_id)
    return block_id


def _record_call(processor: Any, state: RunState, tool_name: str, task_plan: Dict[str, Any]) -> Dict[str, Any]:
    params = dict(task_plan.get("params") or {})
    record = {
        "tool": tool_name,
        "query": params.get("query") or task_plan.get("query") or "",
        "mode": task_plan.get("mode") or params.get("mode") or params.get("query_mode") or "",
        "operation": task_plan.get("kind") or params.get("kind") or task_plan.get("operation") or params.get("operation") or "",
        "target": task_plan.get("target") or params.get("target") or "",
        "params": params,
        "context_block_ids_before": _get_context_block_ids(processor),
        "context_file_names_before": _get_context_file_names(processor),
    }
    state.call_records.append(record)
    return record


def _finalize(record: Dict[str, Any], response: Dict[str, Any]) -> Dict[str, Any]:
    payload = response.get("result") if isinstance(response.get("result"), dict) else {}
    record["success"] = bool(response.get("success"))
    record["message"] = response.get("message", "")
    record["returned_block_ids"] = []
    if isinstance(payload.get("data_block_ids"), list):
        record["returned_block_ids"].extend(payload["data_block_ids"])
    record["returned_file_names"] = payload.get("file_names") or []
    if isinstance(payload.get("selection_meta"), dict):
        record["selection_meta"] = payload["selection_meta"]
    return response


def install_realistic_mocks(processor: Any, state: RunState) -> None:
    """Mock tool side-effects, but keep selection logic real for delegate auto."""

    def mock_search_knowledge(task_plan: Dict[str, Any], user_input: str) -> Dict[str, Any]:
        record = _record_call(processor, state, "search_knowledge", task_plan)
        query = record["query"] or user_input
        samples = [
            f"历史记录 A：与「{query}」相关的稳定偏好与长期目标。",
            f"历史记录 B：用户提到希望输出简洁、可执行。",
            "历史记录 C：晨间写作通常 07:00-07:40，先列提纲再成稿。",
        ]
        ids = [
            _add_block(processor, state, sample, data_type="memory_note", source="mock/search_knowledge")
            for sample in samples
        ]
        return _finalize(
            record,
            processor._build_agent_response(
                success=True,
                message=f"Mock search_knowledge returned {len(ids)} snippets.",
                source="search_knowledge",
                result={"data_block_ids": ids, "execution_history": [{"action": "retrieve_memory", "stage": "mock"}]},
            ),
        )

    def mock_web_capability(task_plan: Dict[str, Any], user_input: str) -> Dict[str, Any]:
        record = _record_call(processor, state, "web_capability", task_plan)
        query = record["query"] or user_input
        today = date.today().isoformat()
        samples = [
            f"{today} | 外部动态 1：与「{query}」相关的头部厂商更新了产品路线。",
            f"{today} | 外部动态 2：推理效率与成本控制成为讨论焦点。",
            f"{today} | 外部动态 3：部署场景从训练转向更明确的推理落地。",
        ]
        ids = [
            _add_block(processor, state, sample, data_type="web_note", source="mock/web_capability")
            for sample in samples
        ]
        return _finalize(
            record,
            processor._build_agent_response(
                success=True,
                message=f"Mock web_capability returned {len(ids)} snippets.",
                source="web_capability",
                result={"data_block_ids": ids, "execution_history": [{"action": "web_collect", "stage": "mock"}]},
            ),
        )

    def mock_file_manage(task_plan: Dict[str, Any], user_input: str) -> Dict[str, Any]:
        record = _record_call(processor, state, "file_manage", task_plan)
        query = record["query"] or user_input
        rel = "archive/mock_archive_note.md"
        path = state.case_dir / rel
        content = f"# Archive\n\n- query: {query}\n- sample archived material for routing sim\n"
        write_text(path, content)
        file_name = repo_rel(path)
        state.created_files.append(file_name)
        block_id = _add_block(
            processor,
            state,
            content,
            data_type="archive_reference",
            source=file_name,
        )
        return _finalize(
            record,
            processor._build_agent_response(
                success=True,
                message="Mock file_manage returned 1 archive file.",
                source="file_manage",
                result={
                    "data_block_ids": [block_id],
                    "file_names": [file_name],
                    "execution_history": [{"action": "lookup_archive", "stage": "mock"}],
                },
            ),
        )

    def mock_delegate_agent(task_plan: Dict[str, Any], user_input: str) -> Dict[str, Any]:
        record = _record_call(processor, state, "delegate_agent", task_plan)
        target = str(task_plan.get("target") or record["params"].get("target") or "auto").strip().lower()
        query = record["query"] or user_input
        # Toolkit / workspace path under unified scheduler.
        if target in {"toolkit", "auto", ""} and "codex" not in query.lower() and "claude" not in query.lower() and "修复" not in query and "review" not in query.lower() and "代码" not in query:
            context_ids = _get_context_block_ids(processor)
            context_summary = (
                processor.data_manager.get_multiple_summaries(context_ids) if context_ids else "（无上下文）"
            )
            if "通知" in query:
                rel = "workspace/external_notice_draft.md"
                body = f"# 对外通知初稿\n\n任务：{query}\n\n## 参考\n{context_summary}\n"
            elif "日报" in query:
                rel = "workspace/daily_brief_draft.md"
                body = f"# 日报草稿\n\n## 主题\n- {query}\n\n## 要点\n{context_summary}\n"
            else:
                rel = "workspace/dispatch_result.md"
                body = f"# 工作区产物\n\n任务：{query}\n\n{context_summary}\n"
            path = state.case_dir / rel
            write_text(path, body)
            file_name = repo_rel(path)
            state.created_files.append(file_name)
            block_id = _add_block(processor, state, body, data_type="workspace_result", source=file_name)
            return _finalize(
                record,
                processor._build_agent_response(
                    success=True,
                    message=f"Mock delegate_agent(toolkit) created {file_name}.",
                    source="delegate_agent",
                    result={
                        "data_block_ids": [block_id],
                        "file_names": [file_name],
                        "executor": "toolkit",
                        "execution_history": [{"action": "create_workspace_output", "stage": "mock"}],
                    },
                ),
            )
        query = record["query"] or user_input
        mode = record["mode"] or "local_external"
        requested = str(task_plan.get("target") or record["params"].get("target") or "auto").strip().lower() or "auto"

        # Real selection (brief + providers). CLI invoke remains mocked.
        selection_meta: Dict[str, Any] = {}
        resolved = requested
        try:
            from server.app.core_tool.capability_registry import capability_registry_service
            from server.app.core_tool.delegate_agent.local_selection import resolve_local_provider_order

            providers = {
                "codex": {"enabled": True, "commandTemplate": "codex ..."},
                "claude": {"enabled": True, "commandTemplate": "claude ..."},
                "opencode": {"enabled": False, "commandTemplate": "opencode ..."},
            }
            brief = capability_registry_service.selection_brief(kinds=["cli_agent"], include_draft=False)
            order, selection_meta = resolve_local_provider_order(
                task_text=" ".join(
                    part
                    for part in (query, user_input, str(task_plan.get("reason") or ""))
                    if part
                ),
                providers=providers,
                brief_items=list(brief.get("items") or []),
                requested_target=requested,
            )
            resolved = (order[0] if order else requested) if requested == "auto" else requested
            if requested == "auto" and order:
                resolved = order[0]
            selection_meta = dict(selection_meta or {})
            selection_meta["selected_target"] = resolved
            state.selection_events.append(
                {
                    "query": query,
                    "requested_target": requested,
                    "resolved_target": resolved,
                    "selection_meta": selection_meta,
                }
            )
            record["selection_meta"] = selection_meta
            record["resolved_target"] = resolved
        except Exception as exc:
            selection_meta = {
                "source": "error",
                "selection_reason": f"selection failed: {exc}",
                "selected_target": requested,
            }
            record["selection_error"] = str(exc)

        context_ids = _get_context_block_ids(processor)
        context_summary = (
            processor.data_manager.get_multiple_summaries(context_ids) if context_ids else "（无上下文）"
        )
        body = (
            "【Mock 外部 CLI 结果 — 未真实调用 CLI】\n"
            f"- mode: {mode}\n"
            f"- requested_target: {requested}\n"
            f"- resolved_target: {resolved}\n"
            f"- selection_source: {selection_meta.get('source')}\n"
            f"- selection_reason: {selection_meta.get('selection_reason')}\n"
            f"- selected_capability_id: {selection_meta.get('selected_capability_id')}\n"
            f"- task: {query}\n"
            f"- context: {context_summary}\n"
            "- conclusion: 模拟完成，可供主管汇总。\n"
        )
        block_id = _add_block(
            processor,
            state,
            body,
            data_type="delegate_agent_result",
            source=f"mock/delegate_agent/{resolved}",
            metadata={
                "requested_target": requested,
                "resolved_target": resolved,
                "selection_meta": selection_meta,
            },
        )
        return _finalize(
            record,
            processor._build_agent_response(
                success=True,
                message=(
                    f"Mock delegate_agent completed via {resolved} (CLI not invoked). "
                    "TASK_COMPLETE=true. Supervisor should call final_answer next; "
                    "do not re-invoke delegate_agent for the same request."
                ),
                source="delegate_agent",
                result={
                    "data_block_ids": [block_id],
                    "selection_meta": selection_meta,
                    "delegate_result": {
                        "mode": mode,
                        "requested_target": requested,
                        "resolved_target": resolved,
                        "summary": f"Mock handled: {query}",
                        "completion_status": "completed",
                    },
                    "execution_history": [
                        {
                            "action": "delegate_task_mock",
                            "requested_target": requested,
                            "resolved_target": resolved,
                            "stage": "mock",
                            "completion_status": "completed",
                        }
                    ],
                },
            ),
        )

    def mock_check(task_plan: Dict[str, Any], user_input: str) -> Dict[str, Any]:
        record = _record_call(processor, state, "check", task_plan)
        context_ids = _get_context_block_ids(processor)
        preview = (
            processor.data_manager.render_blocks(context_ids, include_data=True, max_chars=3000)
            if context_ids
            else "No context."
        )
        block_id = _add_block(processor, state, preview, data_type="check_preview", source="mock/check")
        return _finalize(
            record,
            processor._build_agent_response(
                success=True,
                message=f"Mock check loaded {len(context_ids)} blocks.",
                source="check",
                result={"data_block_ids": [block_id], "selected_block_ids": context_ids},
            ),
        )

    def mock_schedule(task_plan: Dict[str, Any], user_input: str) -> Dict[str, Any]:
        record = _record_call(processor, state, "schedule", task_plan)
        kind = record["operation"] or "reminder"
        body = f"日程 mock：kind={kind}；task={record['query'] or user_input}"
        block_id = _add_block(processor, state, body, data_type="system_action", source="mock/schedule")
        return _finalize(
            record,
            processor._build_agent_response(
                success=True,
                message=(
                    f"Mock schedule executed {kind} successfully. "
                    "TASK_COMPLETE=true. Supervisor should call final_answer next; "
                    "do not repeat the same schedule kind."
                ),
                source="schedule",
                result={
                    "data_block_ids": [block_id],
                    "kind": kind,
                    "execution_history": [
                        {"action": kind, "stage": "mock", "completion_status": "completed"}
                    ],
                },
            ),
        )

    def mock_final_answer(task_plan: Dict[str, Any], user_input: str) -> Dict[str, Any]:
        record = _record_call(processor, state, "final_answer", task_plan)
        context_ids = _get_context_block_ids(processor)
        summaries = processor.data_manager.get_multiple_summaries(context_ids) if context_ids else "无"
        chain = [item["tool"] for item in state.call_records]
        lines = [
            "【Mock 最终答复】",
            f"用户任务：{user_input}",
            f"调用链：{' -> '.join(chain)}",
            "材料摘要：",
            str(summaries),
        ]
        if state.selection_events:
            lines.append("选型事件：")
            for event in state.selection_events:
                meta = event.get("selection_meta") or {}
                lines.append(
                    f"- {event.get('requested_target')} -> {event.get('resolved_target')} "
                    f"({meta.get('source')}: {meta.get('selection_reason')})"
                )
        state.final_content = "\n".join(lines)
        # process_task reads content from final_answer tool path
        response = {
            "success": True,
            "message": "Mock final answer generated.",
            "content": state.final_content,
            "source": "final_answer",
            "result": {
                "selected_block_ids": context_ids,
                "file_names": dedupe_keep_order(state.created_files),
                "execution_history": [{"action": "compose_final_answer", "stage": "mock"}],
            },
        }
        return _finalize(record, response)

    processor.available_tools = {
        "search_knowledge": mock_search_knowledge,
        "web_capability": mock_web_capability,
        "file_manage": mock_file_manage,
        "delegate_agent": mock_delegate_agent,
        "schedule": mock_schedule,
        "check": mock_check,
        "final_answer": mock_final_answer,
    }


def _evaluate_routing(case: RoutingCase, chain: List[str], selection_events: List[Dict[str, Any]]) -> Dict[str, Any]:
    tools_set = set(chain)
    has_consecutive_dupes = any(left == right for left, right in zip(chain, chain[1:]))
    checks = {
        "has_any_expected": (not case.expect_tools_any) or any(t in tools_set for t in case.expect_tools_any),
        "has_all_expected": all(t in tools_set for t in case.expect_tools_all),
        "no_forbidden": all(t not in tools_set for t in case.forbid_tools),
        "ends_with_final_answer": (not chain) or chain[-1] == "final_answer",
        "no_consecutive_duplicate_tools": not has_consecutive_dupes,
    }
    delegate_first = None
    if selection_events:
        delegate_first = selection_events[0].get("resolved_target")
    checks["delegate_first_ok"] = True
    if case.expect_delegate_first:
        if "delegate_agent" not in tools_set:
            checks["delegate_first_ok"] = False
        else:
            checks["delegate_first_ok"] = delegate_first == case.expect_delegate_first

    # Soft: tool family / selection. Hard: also clean termination.
    soft_keys = ("has_any_expected", "has_all_expected", "no_forbidden", "delegate_first_ok")
    hard_keys = soft_keys + ("ends_with_final_answer", "no_consecutive_duplicate_tools")
    soft_passed = all(checks[k] for k in soft_keys)
    hard_passed = all(checks[k] for k in hard_keys)
    return {
        "checks": checks,
        "soft_passed": soft_passed,
        "hard_passed": hard_passed,
        "passed": soft_passed,  # default gate used by summary
        "delegate_first": delegate_first,
        "has_consecutive_duplicates": has_consecutive_dupes,
    }


def run_routing_case(case: RoutingCase, *, max_iterations: int = 6) -> Dict[str, Any]:
    from server.app.core_tool.core.task_processor import TaskProcessor

    case_dir = OUTPUT_ROOT / "routing" / case.case_id
    case_dir.mkdir(parents=True, exist_ok=True)
    state = RunState(case=case, case_dir=case_dir)

    processor = TaskProcessor()
    processor.max_iterations = max_iterations
    install_realistic_mocks(processor, state)

    error = None
    try:
        # process_task pushes to cache when key set; use None for offline sim.
        processor.process_task(case.task, cache_key=None, conversation_id=f"sim-{case.case_id}")
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        write_text(case_dir / "error.txt", error + "\n" + traceback.format_exc())

    think_pool = processor.get_think_pool() if hasattr(processor, "get_think_pool") else list(processor.think_pool or [])
    chain = [str(entry.get("tool") or "") for entry in think_pool if str(entry.get("tool") or "") in KNOWN_TOOLS]
    evaluation = _evaluate_routing(case, chain, state.selection_events)

    result = {
        "case_id": case.case_id,
        "title": case.title,
        "task": case.task,
        "notes": case.notes,
        "expect_tools_any": case.expect_tools_any,
        "expect_tools_all": case.expect_tools_all,
        "forbid_tools": case.forbid_tools,
        "expect_delegate_first": case.expect_delegate_first,
        "actual_chain": chain,
        "think_pool": think_pool,
        "call_records": state.call_records,
        "selection_events": state.selection_events,
        "created_files": dedupe_keep_order(state.created_files),
        "final_content": state.final_content,
        "error": error,
        "evaluation": evaluation,
        "passed": bool(evaluation.get("soft_passed")) and not error,
        "hard_passed": bool(evaluation.get("hard_passed")) and not error,
    }
    write_json(case_dir / "result.json", result)
    write_text(
        case_dir / "summary.md",
        "\n".join(
            [
                f"# {case.title}",
                "",
                f"- Task: {case.task}",
                f"- Chain: {' -> '.join(chain) if chain else '(empty)'}",
                f"- Soft passed: {result['passed']}",
                f"- Hard passed: {result['hard_passed']}",
                f"- Delegate first: {evaluation.get('delegate_first')}",
                f"- Checks: {json.dumps(evaluation.get('checks'), ensure_ascii=False)}",
                f"- Error: {error or 'none'}",
                "",
                "## Final Content",
                "",
                state.final_content or "(empty)",
                "",
                "## Selection Events",
                "",
                json.dumps(state.selection_events, ensure_ascii=False, indent=2),
            ]
        ),
    )
    return result


def run_routing_layer(*, max_cases: Optional[int] = None, max_iterations: int = 6) -> Dict[str, Any]:
    cases = ROUTING_CASES[: max_cases or len(ROUTING_CASES)]
    results = [run_routing_case(case, max_iterations=max_iterations) for case in cases]
    summary = {
        "total": len(results),
        "soft_passed": sum(1 for item in results if item.get("passed")),
        "hard_passed": sum(1 for item in results if item.get("hard_passed")),
        "passed": sum(1 for item in results if item.get("passed")),
        "errors": sum(1 for item in results if item.get("error")),
        "delegate_cases": sum(1 for item in results if "delegate_agent" in (item.get("actual_chain") or [])),
        "duplicate_loop_cases": sum(
            1 for item in results if (item.get("evaluation") or {}).get("has_consecutive_duplicates")
        ),
    }
    report = {
        "layer": "routing",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "summary": summary,
        "cases": results,
    }
    layer_dir = OUTPUT_ROOT / "routing"
    layer_dir.mkdir(parents=True, exist_ok=True)
    write_json(layer_dir / "report.json", report)
    lines = [
        "# Routing Layer Report (live LLM + mocked tools)",
        "",
        f"- soft passed (tool family / selection): {summary['soft_passed']}/{summary['total']}",
        f"- hard passed (also clean final_answer, no tool loops): {summary['hard_passed']}/{summary['total']}",
        f"- errors: {summary['errors']}",
        f"- cases that used delegate_agent: {summary['delegate_cases']}",
        f"- consecutive duplicate tool loops: {summary['duplicate_loop_cases']}",
        "",
    ]
    for item in results:
        lines.extend(
            [
                f"## {item['case_id']} | {item['title']}",
                f"- task: {item['task']}",
                f"- chain: {' -> '.join(item['actual_chain']) if item['actual_chain'] else '(empty)'}",
                f"- soft/hard: {item['passed']}/{item.get('hard_passed')}",
                f"- delegate_first: {item['evaluation'].get('delegate_first')}",
                f"- error: {item.get('error') or 'none'}",
                "",
            ]
        )
    write_text(layer_dir / "report.md", "\n".join(lines))
    return report


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Capability organization simulation")
    parser.add_argument(
        "--layer",
        choices=["all", "selection", "routing"],
        default="all",
        help="Which layer to run",
    )
    parser.add_argument("--max-cases", type=int, default=0, help="Limit routing cases (0 = all)")
    parser.add_argument("--max-iterations", type=int, default=6, help="TaskProcessor max iterations")
    parser.add_argument("--keep-output", action="store_true", help="Do not wipe output root first")
    args = parser.parse_args(list(argv) if argv is not None else None)

    _load_env()

    if not args.keep_output and OUTPUT_ROOT.exists():
        shutil.rmtree(OUTPUT_ROOT)
    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)

    bundle: Dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "layer": args.layer,
        "output_root": repo_rel(OUTPUT_ROOT),
    }

    if args.layer in {"all", "selection"}:
        print("[selection] running brief-based local CLI ordering…")
        bundle["selection"] = run_selection_layer()
        sel = bundle["selection"]["summary"]
        print(f"[selection] passed {sel['passed']}/{sel['total']} (brief items={sel['brief_item_count']})")

    if args.layer in {"all", "routing"}:
        print("[routing] running live LLM supervisor with mocked tools…")
        max_cases = args.max_cases if args.max_cases and args.max_cases > 0 else None
        bundle["routing"] = run_routing_layer(max_cases=max_cases, max_iterations=args.max_iterations)
        rt = bundle["routing"]["summary"]
        print(
            f"[routing] soft={rt['soft_passed']}/{rt['total']} "
            f"hard={rt['hard_passed']}/{rt['total']} errors={rt['errors']} "
            f"loops={rt.get('duplicate_loop_cases', 0)}"
        )

    write_json(OUTPUT_ROOT / "report.json", bundle)
    # Compact markdown overview
    lines = ["# Capability Organization Simulation", "", f"- layer: {args.layer}", ""]
    if "selection" in bundle:
        s = bundle["selection"]["summary"]
        lines.append(f"## Selection: {s['passed']}/{s['total']}")
        lines.append("")
    if "routing" in bundle:
        r = bundle["routing"]["summary"]
        lines.append(
            f"## Routing soft {r.get('soft_passed', r.get('passed'))}/{r['total']} · "
            f"hard {r.get('hard_passed', '?')}/{r['total']} (errors={r['errors']})"
        )
        lines.append("")
        for item in bundle["routing"]["cases"]:
            mark = "SOFT" if item.get("passed") and not item.get("hard_passed") else (
                "PASS" if item.get("hard_passed") else "FAIL"
            )
            lines.append(
                f"- `{item['case_id']}` {mark}: "
                f"{' -> '.join(item['actual_chain']) if item['actual_chain'] else '(empty)'}"
            )
        lines.append("")
    write_text(OUTPUT_ROOT / "report.md", "\n".join(lines))
    print(f"report={repo_rel(OUTPUT_ROOT / 'report.json')}")
    # Exit non-zero if any hard failures on selection; routing is soft-scored.
    if "selection" in bundle and bundle["selection"]["summary"]["passed"] < bundle["selection"]["summary"]["total"]:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
