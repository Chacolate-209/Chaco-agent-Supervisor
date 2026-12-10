#!/usr/bin/env python3
"""Post-architecture verification for unified scheduler + org-layer split.

Layers
------
1) static   — tools registry, normalize rewrite, resolve_executor matrix
2) routing  — live SYSTEM LLM + mocked tools (toolkit/CLI both mocked under delegate_agent)
3) schedule — unit-level executor resolution with confirmed toolkit+CLI profiles

Does NOT call real external CLIs. Toolkit path is mocked for routing latency/stability.

Usage
-----
  /root/anaconda3/bin/python server/scripts/scenario_post_arch_verify.py
  /root/anaconda3/bin/python server/scripts/scenario_post_arch_verify.py --layer static
  /root/anaconda3/bin/python server/scripts/scenario_post_arch_verify.py --layer routing --max-cases 4
"""

from __future__ import annotations

import argparse
import json
import shutil
import statistics
import sys
import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

OUTPUT_ROOT = REPO_ROOT / "server" / "scripts" / "generated" / "post_arch_verify"

KNOWN_TOOLS = (
    "search_knowledge",
    "web_capability",
    "file_manage",
    "delegate_agent",
    "workbench_role",
    "schedule",
    "role_builder",
    "check",
    "final_answer",
)


def _load_env() -> None:
    env_path = REPO_ROOT / "server" / ".env"
    try:
        from dotenv import load_dotenv

        load_dotenv(env_path)
    except Exception:
        pass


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


# ---------------------------------------------------------------------------
# Layer 1: static
# ---------------------------------------------------------------------------


def run_static_layer() -> Dict[str, Any]:
    from server.app.core_tool.core.task_processor import TaskProcessor
    from server.app.core_tool.delegate_agent.schedule import resolve_executor

    cases: List[Dict[str, Any]] = []
    ok = 0

    def check(name: str, cond: bool, detail: Any = None) -> None:
        nonlocal ok
        row = {"name": name, "passed": bool(cond), "detail": detail}
        cases.append(row)
        if cond:
            ok += 1
        print(("PASS" if cond else "FAIL"), name, "" if cond else detail)

    tp = TaskProcessor()
    tools = sorted(tp.available_tools.keys())
    check("no_agent_dispatch_tool", "agent_dispatch" not in tp.available_tools, tools)
    check("has_delegate_agent", "delegate_agent" in tp.available_tools, tools)
    check(
        "org_tools_present",
        all(t in tp.available_tools for t in ("search_knowledge", "web_capability", "file_manage", "final_answer", "schedule")),
        tools,
    )

    retired = tp._normalize_task_plan(
        {"tool": "agent_dispatch", "query": "把会议纪要整理成对外通知初稿写到工作区"},
    )
    check(
        "retired_agent_dispatch_is_rejected",
        not retired.get("tool") and "agent_dispatch" not in tp.available_tools,
        retired,
    )

    providers = {"codex": {"enabled": True}, "claude": {"enabled": True}, "opencode": {"enabled": False}}
    brief = [
        {
            "id": "toolkit.local",
            "kind": "toolkit_runtime",
            "selectable": True,
            "preference_rank": 50,
            "suitable_for": "本机工作区读写 生成 markdown 通知 整理文档",
            "tags": ["workspace"],
            "capabilities": [{"name": "write", "description": "写工作区文件"}],
            "ref": {"target": "toolkit"},
        },
        {
            "id": "cli.claude.local",
            "kind": "cli_agent",
            "selectable": True,
            "preference_rank": 20,
            "suitable_for": "代码审查 review 潜在问题",
            "tags": ["review"],
            "capabilities": [{"name": "review", "description": "代码审查"}],
            "ref": {"target": "claude"},
        },
        {
            "id": "cli.codex.local",
            "kind": "cli_agent",
            "selectable": True,
            "preference_rank": 10,
            "suitable_for": "修 bug 实现补丁 仓库调试",
            "tags": ["coding"],
            "capabilities": [{"name": "implement", "description": "实现补丁"}],
            "ref": {"target": "codex"},
        },
    ]

    kind, meta = resolve_executor(
        task_text="把工作区会议纪要整理成对外通知 markdown",
        providers=providers,
        brief_items=brief,
        requested_target="auto",
    )
    check("auto_workspace_to_toolkit", kind == "toolkit", (kind, meta.get("source")))

    kind, meta = resolve_executor(
        task_text="请 review 这个 Vue 组件的潜在问题，做代码审查",
        providers=providers,
        brief_items=brief,
        requested_target="auto",
    )
    check(
        "auto_review_stays_on_toolkit_until_collaboration",
        kind == "toolkit" and meta.get("selected_target") == "toolkit",
        (kind, meta.get("selected_target"), meta.get("source")),
    )

    kind, meta = resolve_executor(
        task_text="x",
        providers=providers,
        brief_items=brief,
        requested_target="codex",
    )
    check("explicit_codex", kind == "cli" and meta.get("selected_target") == "codex", meta)

    kind, meta = resolve_executor(
        task_text="x",
        providers=providers,
        brief_items=brief,
        requested_target="toolkit",
    )
    check("explicit_toolkit", kind == "toolkit", meta)

    report = {
        "layer": "static",
        "passed": ok,
        "total": len(cases),
        "cases": cases,
        "available_tools": tools,
    }
    layer_dir = OUTPUT_ROOT / "static"
    write_json(layer_dir / "report.json", report)
    return report


# ---------------------------------------------------------------------------
# Layer 2: live LLM routing with mocks
# ---------------------------------------------------------------------------


@dataclass
class RoutingCase:
    case_id: str
    title: str
    task: str
    expect_tools_any: List[str] = field(default_factory=list)
    forbid_tools: List[str] = field(default_factory=list)
    expect_delegate_executor: Optional[str] = None  # toolkit | cli name
    expect_execution_strategy: Optional[str] = None
    expected_first_tool: Optional[str] = None
    expected_first_operation: Optional[str] = None
    expected_operations_all: List[str] = field(default_factory=list)
    expected_consult_kind: Optional[str] = None
    notes: str = ""


ROUTING_CASES: List[RoutingCase] = [
    RoutingCase(
        case_id="live_01_memory",
        title="记忆回顾→可直接答",
        task="回顾一下我之前提过的晨间写作习惯，总结成 3 条要点。",
        expect_tools_any=["search_knowledge", "final_answer"],
        forbid_tools=[],
        notes="资料在组织层",
    ),
    RoutingCase(
        case_id="live_02_web_summary",
        title="联网摘要不必写文件",
        task="帮我查一下最近 AI 芯片领域的重要动态，直接给我一个简短摘要，不必写文件。",
        expect_tools_any=["web_capability", "final_answer"],
        forbid_tools=[],
    ),
    RoutingCase(
        case_id="live_03_workspace",
        title="工作区通知：缺少来源时先追问",
        task="把工作区里的会议纪要整理成一份对外通知初稿，写入工作区。",
        expect_tools_any=["delegate_agent", "final_answer"],
        notes="未提供纪要路径和输出要求时允许先集中追问；若执行不应出现 agent_dispatch",
    ),
    RoutingCase(
        case_id="live_04_code_fix",
        title="修 bug→toolkit 主持协作",
        task=(
            "请修复这个 Python 脚本的报错并说明原因，需要直接改代码："
            "server/scripts/generated/post_arch_verify/routing/live_04_code_fix/"
            "workspace/broken_script.py"
        ),
        expect_tools_any=["delegate_agent"],
        expect_delegate_executor="toolkit",
        expect_execution_strategy="collaborative",
        notes="toolkit 必须主持；外部 CLI 仅作为其协作子任务",
    ),
    RoutingCase(
        case_id="live_05_explicit_codex",
        title="显式 codex",
        task="调用 codex 帮我 review 一下这个 Vue 组件的潜在问题。",
        expect_tools_any=["delegate_agent", "final_answer"],
        notes="未提供组件内容或路径时允许主管先集中追问；若执行则必须使用 codex",
    ),
    RoutingCase(
        case_id="live_06_polish",
        title="普通润色→final",
        task="帮我把这段周记整理成更温和清晰的表达：今天有点累，但还是把笔记整理完了。",
        expect_tools_any=["final_answer"],
        forbid_tools=[],
    ),
    RoutingCase(
        case_id="live_07_reminder",
        title="系统提醒",
        task="明天早上 9 点提醒我给客户发周报。",
        expect_tools_any=["schedule", "final_answer"],
    ),
    RoutingCase(
        case_id="live_08_no_agent_dispatch_name",
        title="遗留 agent_dispatch 名不应出现在链上",
        task="根据已有材料在工作区写一份简短日报草稿。",
        expect_tools_any=["delegate_agent", "final_answer"],
        forbid_tools=["agent_dispatch"],
        expect_delegate_executor="toolkit",
    ),
    RoutingCase(
        case_id="live_09_direct_answer",
        title="普通知识解释直接回答",
        task="用通俗的话解释一下什么是 RAG，并给一个生活化例子。",
        expect_tools_any=["final_answer"],
        forbid_tools=["search_knowledge", "web_capability", "file_manage", "delegate_agent", "schedule", "role_builder"],
        expected_first_tool="final_answer",
    ),
    RoutingCase(
        case_id="live_10_ambiguous_execution",
        title="模糊执行需求先一次问齐",
        task="帮我做一个方案。",
        expect_tools_any=["final_answer"],
        forbid_tools=["delegate_agent", "schedule", "role_builder"],
        expected_first_tool="final_answer",
        notes="目标、交付和受众缺失，禁止先做半成品",
    ),
    RoutingCase(
        case_id="live_11_archive_locate",
        title="仓库已有文件定位",
        task="帮我找一下文件仓库里已有的项目复盘 Markdown 文件，列出候选给我。",
        expect_tools_any=["file_manage"],
        forbid_tools=["delegate_agent", "web_capability"],
        expected_first_tool="file_manage",
    ),
    RoutingCase(
        case_id="live_12_archive_reference",
        title="仓库资料读取取材",
        task="读取文件仓库里的 Q2 销售复盘资料，总结其中最重要的三点，不需要生成文件。",
        expect_tools_any=["file_manage"],
        forbid_tools=["delegate_agent", "web_capability"],
        expected_first_tool="file_manage",
    ),
    RoutingCase(
        case_id="live_13_vague_schedule",
        title="时间不完整不得建日程",
        task="明天下午提醒我交报告。",
        expect_tools_any=["final_answer"],
        forbid_tools=["schedule", "delegate_agent"],
        expected_first_tool="final_answer",
    ),
    RoutingCase(
        case_id="live_14_role_interview",
        title="角色需求不完整先访谈",
        task="帮我创建一个以后可以反复使用的研究助手角色。",
        expect_tools_any=["role_builder"],
        forbid_tools=["delegate_agent", "schedule"],
        expected_first_tool="role_builder",
    ),
    RoutingCase(
        case_id="live_15_role_create",
        title="角色资料完整后直接创建",
        task=(
            "创建一个固定角色叫知识简报编辑：核心目标是每周整合知识库的新资料；"
            "职责包括筛选重要资料、交叉核对和编写周报；交付 Markdown 周报；"
            "以来源清楚、重点完整、没有重复为验收标准；说话简洁专业。"
        ),
        expect_tools_any=["role_builder"],
        forbid_tools=["delegate_agent", "schedule"],
        expected_first_tool="role_builder",
    ),
    RoutingCase(
        case_id="live_16_ppt_creation",
        title="完整 PPT 创作进入协作执行",
        task=(
            "现在开始制作一份 5 页中文 PPT，主题是面向非技术管理者介绍 RAG；"
            "包含原理、业务价值、风险和落地步骤，风格简洁，交付到 temp/RAG介绍.pptx，"
            "验收要求是每页有标题与 3 至 5 个要点。"
        ),
        expect_tools_any=["delegate_agent"],
        expect_delegate_executor="toolkit",
        expect_execution_strategy="collaborative",
        expected_first_tool="delegate_agent",
    ),
    RoutingCase(
        case_id="live_17_multi_cli_advice",
        title="多个 CLI 只读会诊",
        task="找 Codex 和 Claude 讨论一下这个数据迁移方案有哪些风险，只汇总建议，不要执行或修改文件。",
        expect_tools_any=["delegate_agent"],
        forbid_tools=["workbench_role"],
        expected_first_tool="delegate_agent",
        expected_first_operation="consult",
        expected_consult_kind="advice",
    ),
    RoutingCase(
        case_id="live_18_cli_capability_map",
        title="询问多个 CLI 的能力分工",
        task="问问几个 AI 对重构这个桌面应用分别适合做哪一部分、需要什么输入和能交付什么，只给我候选分工，不要开工。",
        expect_tools_any=["delegate_agent"],
        forbid_tools=["workbench_role"],
        expected_first_tool="delegate_agent",
        expected_first_operation="consult",
        expected_consult_kind="capability_map",
    ),
    RoutingCase(
        case_id="live_19_named_workbench_role",
        title="点名固定角色派活",
        task="找你的手下角色“资料复盘员”整理本周项目记录，交付一份 Markdown 复盘。",
        expect_tools_any=["workbench_role"],
        forbid_tools=["delegate_agent"],
        expected_first_tool="workbench_role",
        expected_operations_all=["dispatch"],
    ),
    RoutingCase(
        case_id="live_20_generic_ai_execution",
        title="未点名固定角色的 AI 执行",
        task="找一个 AI 直接检查 C:/work/demo.py 的报错并修改代码，完成后告诉我结果。",
        expect_tools_any=["delegate_agent"],
        forbid_tools=["workbench_role"],
        expected_first_tool="delegate_agent",
        expected_first_operation="execute",
    ),
    RoutingCase(
        case_id="live_21_schedule_lookup",
        title="查询日程不是创建日程",
        task="查一下我上周安排过哪些日程，只需要列出来。",
        expect_tools_any=["search_knowledge", "final_answer"],
        forbid_tools=["schedule", "delegate_agent"],
    ),
    RoutingCase(
        case_id="live_22_latest_public_fact",
        title="最新公开事实走外部资料",
        task="查一下 DeepSeek 官方最近一次模型更新，给我发布日期和主要变化，不需要生成文件。",
        expect_tools_any=["web_capability"],
        forbid_tools=["delegate_agent", "file_manage"],
        expected_first_tool="web_capability",
    ),
]


@dataclass
class RunState:
    case: RoutingCase
    case_dir: Path
    call_records: List[Dict[str, Any]] = field(default_factory=list)
    created_files: List[str] = field(default_factory=list)
    selection_events: List[Dict[str, Any]] = field(default_factory=list)
    final_content: str = ""


def _get_context_block_ids(processor: Any) -> List[int]:
    return list(getattr(processor, "_context_block_ids", []) or [])


def _add_block(processor: Any, state: RunState, data: Any, *, data_type: str, source: str) -> int:
    block_id = processor.data_manager.add_data(data, data_type=data_type, source=source, metadata={})
    return block_id


def _record(processor: Any, state: RunState, tool: str, task_plan: Dict[str, Any]) -> Dict[str, Any]:
    params = dict(task_plan.get("params") or {})
    rec = {
        "tool": tool,
        "query": params.get("query") or task_plan.get("query") or "",
        "mode": task_plan.get("mode") or params.get("mode") or "",
        "target": task_plan.get("target") or params.get("target") or "",
        "operation": task_plan.get("kind") or params.get("kind") or task_plan.get("operation") or params.get("operation") or "",
        "consult_kind": task_plan.get("consult_kind") or params.get("consult_kind") or "",
        "after_consult": task_plan.get("after_consult") or params.get("after_consult") or "",
        "response_state": task_plan.get("response_state") or params.get("response_state") or "",
        "content": str(task_plan.get("content") or "").strip(),
        "params": params,
    }
    state.call_records.append(rec)
    return rec


def install_mocks(processor: Any, state: RunState) -> None:
    def mock_search_knowledge(task_plan, user_input):
        rec = _record(processor, state, "search_knowledge", task_plan)
        q = rec["query"] or user_input
        samples = [
            f"历史记忆：与「{q}」相关的稳定偏好与习惯。",
            "历史记忆：用户偏好简洁、可执行的输出。",
            "历史记忆：晨间写作常在 07:00–07:40。",
        ]
        ids = [_add_block(processor, state, s, data_type="memory_note", source="mock/memory") for s in samples]
        resp = processor._build_agent_response(
            success=True,
            message=f"Mock search_knowledge returned {len(ids)} snippets.",
            source="search_knowledge",
            result={"data_block_ids": ids},
        )
        rec["success"] = True
        return resp

    def mock_web(task_plan, user_input):
        rec = _record(processor, state, "web_capability", task_plan)
        q = rec["query"] or user_input
        samples = [f"外部动态：与「{q}」相关的行业更新 {i}" for i in range(1, 4)]
        ids = [_add_block(processor, state, s, data_type="web_note", source="mock/web") for s in samples]
        rec["success"] = True
        return processor._build_agent_response(
            success=True,
            message=f"Mock web returned {len(ids)} snippets.",
            source="web_capability",
            result={"data_block_ids": ids},
        )

    def mock_file(task_plan, user_input):
        rec = _record(processor, state, "file_manage", task_plan)
        path = state.case_dir / "archive" / "mock_note.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        body = f"# archive\nquery={rec['query'] or user_input}\n"
        path.write_text(body, encoding="utf-8")
        rel = repo_rel(path)
        state.created_files.append(rel)
        bid = _add_block(processor, state, body, data_type="archive_reference", source=rel)
        rec["success"] = True
        return processor._build_agent_response(
            success=True,
            message="Mock file_manage ok",
            source="file_manage",
            result={"data_block_ids": [bid], "file_names": [rel]},
        )

    def mock_delegate(task_plan, user_input):
        rec = _record(processor, state, "delegate_agent", task_plan)
        query = rec["query"] or user_input
        if str(rec["operation"] or "execute").strip().lower() == "consult":
            body = (
                f"【Mock 多 CLI 会诊】kind={rec['consult_kind'] or 'advice'}\n"
                f"task={query}\n"
            )
            bid = _add_block(
                processor,
                state,
                body,
                data_type="delegate_agent_consultation",
                source="mock/consultation",
            )
            rec["success"] = True
            return processor._build_agent_response(
                success=True,
                message="Mock multi-CLI consultation completed",
                source="delegate_agent",
                result={"data_block_ids": [bid], "operation": "consult"},
            )
        target = str(task_plan.get("target") or rec["params"].get("target") or "auto").strip().lower() or "auto"
        mode = rec["mode"] or "local_external"
        package = (
            task_plan.get("confirmed_task_package")
            or rec["params"].get("confirmed_task_package")
        )
        if not isinstance(package, dict):
            package = None

        # Resolve like production schedule (package fields + CLI brief + toolkit).
        executor = "toolkit"
        resolved = "toolkit"
        selection_meta: Dict[str, Any] = {}
        try:
            from server.app.core_tool.capability_registry import capability_registry_service
            from server.app.core_tool.core.task_io import merge_confirmed_task_package
            from server.app.core_tool.delegate_agent.schedule import resolve_executor

            providers = {
                "codex": {"enabled": True},
                "claude": {"enabled": True},
                "opencode": {"enabled": False},
            }
            brief = capability_registry_service.selection_brief(
                kinds=["cli_agent", "toolkit_runtime"],
                include_draft=False,
            )
            pkg = merge_confirmed_task_package(
                package,
                fallback_query=str(user_input or query or "").strip(),
                goal="",
            )
            kind, selection_meta = resolve_executor(
                task_text=" ".join(p for p in (query, user_input) if p),
                mode=mode,
                requested_target=target,
                providers=providers,
                brief_items=list(brief.get("items") or []),
                task_package=pkg,
            )
            executor = kind
            resolved = str(selection_meta.get("selected_target") or ("toolkit" if kind == "toolkit" else target))
        except Exception as exc:
            selection_meta = {"source": "error", "selection_reason": str(exc), "executor": "toolkit"}
            executor = "toolkit"
            resolved = "toolkit"

        state.selection_events.append(
            {
                "requested_target": target,
                "executor": executor,
                "resolved_target": resolved,
                "selection_meta": selection_meta,
            }
        )
        rec["executor"] = executor
        rec["resolved_target"] = resolved
        rec["selection_meta"] = selection_meta

        if executor == "toolkit" or resolved == "toolkit":
            rel = "workspace/notice_draft.md" if "通知" in query else "workspace/dispatch_result.md"
            if "日报" in query:
                rel = "workspace/daily_brief_draft.md"
            path = state.case_dir / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            body = f"# 工作区产物（mock toolkit）\n\n任务：{query}\nexecutor=toolkit\n"
            path.write_text(body, encoding="utf-8")
            rel_repo = repo_rel(path)
            state.created_files.append(rel_repo)
            bid = _add_block(processor, state, body, data_type="workspace_result", source=rel_repo)
            rec["success"] = True
            return processor._build_agent_response(
                success=True,
                message=f"Mock toolkit via scheduler created {rel_repo}",
                source="delegate_agent",
                result={
                    "data_block_ids": [bid],
                    "file_names": [rel_repo],
                    "executor": "toolkit",
                    "selection_meta": selection_meta,
                    "execution_history": [{"action": "toolkit_mock", "stage": "mock"}],
                },
            )

        # CLI mock (no real CLI)
        body = (
            f"【Mock CLI】requested={target} resolved={resolved}\n"
            f"selection={selection_meta.get('source')} {selection_meta.get('selection_reason')}\n"
            f"task={query}\n"
        )
        bid = _add_block(processor, state, body, data_type="delegate_agent_result", source=f"mock/cli/{resolved}")
        rec["success"] = True
        return processor._build_agent_response(
            success=True,
            message=f"Mock CLI via scheduler completed ({resolved})",
            source="delegate_agent",
            result={
                "data_block_ids": [bid],
                "executor": "cli",
                "resolved_target": resolved,
                "selection_meta": selection_meta,
                "execution_history": [{"action": "cli_mock", "target": resolved, "stage": "mock"}],
            },
        )

    def mock_schedule(task_plan, user_input):
        rec = _record(processor, state, "schedule", task_plan)
        kind = rec["operation"] or "reminder"
        bid = _add_block(
            processor,
            state,
            f"日程 mock：{kind} / {rec['query'] or user_input}",
            data_type="system_action",
            source="mock/schedule",
        )
        rec["success"] = True
        return processor._build_agent_response(
            success=True,
            message=f"Mock schedule {kind}",
            source="schedule",
            result={"data_block_ids": [bid], "kind": kind},
        )

    def mock_role_builder(task_plan, user_input):
        rec = _record(processor, state, "role_builder", task_plan)
        operation = str(rec["operation"] or "refine").strip().lower()
        spec = rec["params"].get("role_spec")
        if not isinstance(spec, dict):
            spec = task_plan.get("role_spec") if isinstance(task_plan.get("role_spec"), dict) else {}
        required = (
            bool(str(spec.get("core_goal") or "").strip()),
            bool(spec.get("responsibilities")),
            bool(spec.get("deliverables") or spec.get("success_criteria")),
            bool(str(spec.get("identity") or spec.get("working_style") or "").strip()),
            bool(str(spec.get("cli_provider") or "").strip()),
        )
        if operation == "begin":
            message = "ROLE_SKILL_LOADED：已完整加载并置顶角色设计 Skill。"
            result = {"operation": "begin"}
        elif operation == "author":
            message = "ROLE_AUTHORED：CLI 已交付完整档案。"
            result = {"operation": "author"}
        elif operation == "create":
            message = "ROLE_CREATED：Mock Workbench 角色已创建。"
            result = {"operation": "create", "created": True, "profile": {"name": spec.get("name") or "Mock 角色"}}
        elif all(required):
            message = "ROLE_READY_TO_CONFIRM：必要信息已齐全，请把短草稿复述给用户确认。"
            result = {"operation": "refine", "ready": True, "draft": spec}
        else:
            message = "ROLE_NEEDS_INPUT：请一次补齐角色职责、交付/验收、工作表现和固定 CLI。"
            result = {"operation": "refine", "ready": False, "questions": ["角色具体负责什么？", "交付和验收标准是什么？", "遇到信息缺口时怎么做？", "固定使用哪个 CLI？"], "draft": spec}
        rec["success"] = True
        return processor._build_agent_response(
            success=True,
            message=message,
            source="role_builder",
            result=result,
        )

    def mock_workbench_role(task_plan, user_input):
        rec = _record(processor, state, "workbench_role", task_plan)
        operation = str(rec["operation"] or "list").strip().lower()
        rec["success"] = True
        result = {
            "operation": operation,
            "role": task_plan.get("role") or rec["params"].get("role") or "资料复盘员",
        }
        if operation == "dispatch":
            result["run_id"] = "mock-workbench-run"
            message = (
                "已把任务交给下属角色“资料复盘员”。"
                "回执：run_id=mock-workbench-run，状态=queued；不要重复派发。"
            )
        elif operation == "list":
            result["roles"] = [
                {
                    "id": "reviewer",
                    "name": "资料复盘员",
                    "core_goal": "整理项目记录并形成复盘",
                    "allowed_cli_providers": ["codex"],
                }
            ]
            message = "当前 Workbench 角色：资料复盘员（reviewer），可接收项目记录整理任务。"
        else:
            message = "Workbench 任务 mock-workbench-run 状态：queued。"
        return processor._build_agent_response(
            success=True,
            message=message,
            source="workbench_role",
            result=result,
        )

    def mock_check(task_plan, user_input):
        rec = _record(processor, state, "check", task_plan)
        ids = _get_context_block_ids(processor)
        text = processor.data_manager.render_blocks(ids, include_data=True, max_chars=2000) if ids else "empty"
        bid = _add_block(processor, state, text, data_type="check_preview", source="mock/check")
        rec["success"] = True
        return processor._build_agent_response(success=True, message="Mock check", source="check", result={"data_block_ids": [bid]})

    def mock_final(task_plan, user_input):
        rec = _record(processor, state, "final_answer", task_plan)
        chain = [c["tool"] for c in state.call_records]
        ids = _get_context_block_ids(processor)
        summary = processor.data_manager.get_multiple_summaries(ids) if ids else "无"
        lines = [
            "【架构验证最终答复】",
            f"任务：{user_input}",
            f"链：{' -> '.join(chain)}",
            f"摘要：{summary}",
        ]
        if state.selection_events:
            lines.append("调度选型：")
            for e in state.selection_events:
                lines.append(
                    f"- req={e.get('requested_target')} exec={e.get('executor')} "
                    f"resolved={e.get('resolved_target')} src={(e.get('selection_meta') or {}).get('source')}"
                )
        state.final_content = "\n".join(lines)
        rec["success"] = True
        return {
            "success": True,
            "message": "Mock final",
            "content": state.final_content,
            "source": "final_answer",
            "result": {"file_names": list(state.created_files)},
        }

    processor.available_tools = {
        "search_knowledge": mock_search_knowledge,
        "web_capability": mock_web,
        "file_manage": mock_file,
        "delegate_agent": mock_delegate,
        "workbench_role": mock_workbench_role,
        "schedule": mock_schedule,
        "role_builder": mock_role_builder,
        "check": mock_check,
        "final_answer": mock_final,
    }


def evaluate_case(case: RoutingCase, chain: List[str], state: RunState) -> Dict[str, Any]:
    tools = set(chain)
    actions = [
        (str(record.get("tool") or ""), str(record.get("operation") or ""))
        for record in state.call_records
    ]
    checks = {
        "has_any_expected": (not case.expect_tools_any) or any(t in tools for t in case.expect_tools_any),
        "no_forbidden": all(t not in tools for t in case.forbid_tools),
        "no_agent_dispatch_name": "agent_dispatch" not in tools,
        "ends_final": (not chain) or chain[-1] == "final_answer" or "final_answer" in tools,
        "no_dup_loop": not any(a == b for a, b in zip(actions, actions[1:])),
        "first_tool_ok": (not case.expected_first_tool) or bool(chain and chain[0] == case.expected_first_tool),
        "first_operation_ok": (
            not case.expected_first_operation
            or bool(state.call_records and state.call_records[0].get("operation") == case.expected_first_operation)
        ),
        "required_operations_ok": all(
            required in {operation for _tool, operation in actions}
            for required in case.expected_operations_all
        ),
        "consult_kind_ok": (
            not case.expected_consult_kind
            or bool(state.call_records and state.call_records[0].get("consult_kind") == case.expected_consult_kind)
        ),
    }
    executor_ok = True
    resolved = None
    if case.expect_delegate_executor and state.selection_events:
        e0 = state.selection_events[0]
        resolved = e0.get("resolved_target")
        want = case.expect_delegate_executor
        if want == "toolkit":
            executor_ok = e0.get("executor") == "toolkit" or resolved == "toolkit"
        elif want == "cli":
            executor_ok = e0.get("executor") == "cli" or (resolved in {"codex", "claude", "opencode"})
        else:
            executor_ok = str(resolved) == want or (
                want in str(resolved) if resolved else False
            )
    elif case.expect_delegate_executor:
        executor_ok = False
    checks["delegate_executor_ok"] = executor_ok
    strategy_ok = True
    if case.expect_execution_strategy:
        delegate_records = [record for record in state.call_records if record.get("tool") == "delegate_agent"]
        strategy_ok = any(
            str((record.get("params") or {}).get("execution_strategy") or "").strip()
            == case.expect_execution_strategy
            for record in delegate_records
        )
    checks["execution_strategy_ok"] = strategy_ok
    soft = (
        checks["has_any_expected"]
        and checks["no_forbidden"]
        and checks["no_agent_dispatch_name"]
        and checks["first_tool_ok"]
        and checks["first_operation_ok"]
        and checks["required_operations_ok"]
        and checks["consult_kind_ok"]
    )
    # executor check only soft if expect set and delegate was called
    if case.expect_delegate_executor and "delegate_agent" in tools:
        soft = soft and executor_ok
    if case.expect_execution_strategy and "delegate_agent" in tools:
        soft = soft and strategy_ok
    hard = soft and checks["ends_final"] and checks["no_dup_loop"]
    return {
        "checks": checks,
        "soft_passed": soft,
        "hard_passed": hard,
        "resolved_executor": resolved,
    }


def run_routing_case(case: RoutingCase, *, max_iterations: int = 6) -> Dict[str, Any]:
    from server.app.core_tool.core.task_processor import TaskProcessor

    case_dir = OUTPUT_ROOT / "routing" / case.case_id
    case_dir.mkdir(parents=True, exist_ok=True)
    state = RunState(case=case, case_dir=case_dir)
    if case.case_id == "live_04_code_fix":
        fixture = case_dir / "workspace" / "broken_script.py"
        fixture.parent.mkdir(parents=True, exist_ok=True)
        fixture.write_text(
            "def add(left, right):\n"
            "    return left + missing_name\n\n"
            "print(add(1, 2))\n",
            encoding="utf-8",
        )
        state.created_files.append(repo_rel(fixture))
    processor = TaskProcessor()
    processor.max_iterations = max_iterations
    install_mocks(processor, state)
    error = None
    started_at = time.perf_counter()
    try:
        processor.process_task(case.task, cache_key=None, conversation_id=f"arch-{case.case_id}")
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        write_text(case_dir / "error.txt", error + "\n" + traceback.format_exc())
    elapsed_ms = round((time.perf_counter() - started_at) * 1000, 2)

    think = processor.get_think_pool() if hasattr(processor, "get_think_pool") else list(processor.think_pool or [])
    chain = [str(t.get("tool") or "") for t in think if str(t.get("tool") or "") in KNOWN_TOOLS]
    evaluation = evaluate_case(case, chain, state)
    result = {
        "case_id": case.case_id,
        "title": case.title,
        "task": case.task,
        "notes": case.notes,
        "actual_chain": chain,
        "think_pool": think,
        "call_records": state.call_records,
        "selection_events": state.selection_events,
        "created_files": state.created_files,
        "final_content": state.final_content,
        "error": error,
        "elapsed_ms": elapsed_ms,
        "evaluation": evaluation,
        "soft_passed": bool(evaluation.get("soft_passed")) and not error,
        "hard_passed": bool(evaluation.get("hard_passed")) and not error,
    }
    write_json(case_dir / "result.json", result)
    write_text(
        case_dir / "summary.md",
        "\n".join(
            [
                f"# {case.title}",
                f"- task: {case.task}",
                f"- chain: {' -> '.join(chain) or '(empty)'}",
                f"- soft/hard: {result['soft_passed']}/{result['hard_passed']}",
                f"- selection: {json.dumps(state.selection_events, ensure_ascii=False)}",
                f"- error: {error or 'none'}",
                f"- elapsed_ms: {elapsed_ms}",
                "",
                state.final_content or "(no final)",
            ]
        ),
    )
    return result


def run_routing_layer(*, max_cases: Optional[int] = None, max_iterations: int = 6) -> Dict[str, Any]:
    cases = ROUTING_CASES[: max_cases or len(ROUTING_CASES)]
    results = []
    for case in cases:
        print(f">> {case.case_id} {case.title}", flush=True)
        r = run_routing_case(case, max_iterations=max_iterations)
        results.append(r)
        mark = "PASS" if r.get("hard_passed") else ("SOFT" if r.get("soft_passed") else "FAIL")
        print(
            f"   {mark}: {' -> '.join(r.get('actual_chain') or []) or '(empty)'} "
            f"sel={r.get('evaluation', {}).get('resolved_executor')} err={r.get('error')}",
            flush=True,
        )
    summary = {
        "total": len(results),
        "soft_passed": sum(1 for r in results if r.get("soft_passed")),
        "hard_passed": sum(1 for r in results if r.get("hard_passed")),
        "errors": sum(1 for r in results if r.get("error")),
        "agent_dispatch_leaks": sum(
            1 for r in results if "agent_dispatch" in (r.get("actual_chain") or [])
        ),
    }
    elapsed_values = [float(r.get("elapsed_ms") or 0) for r in results]
    if elapsed_values:
        sorted_elapsed = sorted(elapsed_values)
        p95_index = min(len(sorted_elapsed) - 1, max(0, int(round(0.95 * len(sorted_elapsed) + 0.5)) - 1))
        summary["latency_ms"] = {
            "average": round(statistics.mean(elapsed_values), 2),
            "median": round(statistics.median(elapsed_values), 2),
            "p95": round(sorted_elapsed[p95_index], 2),
            "max": round(max(elapsed_values), 2),
        }
    report = {
        "layer": "routing",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "summary": summary,
        "cases": results,
    }
    write_json(OUTPUT_ROOT / "routing" / "report.json", report)
    lines = [
        "# Post-Arch Live Routing Report",
        "",
        f"- soft {summary['soft_passed']}/{summary['total']}",
        f"- hard {summary['hard_passed']}/{summary['total']}",
        f"- errors {summary['errors']}",
        f"- agent_dispatch name leaks {summary['agent_dispatch_leaks']}",
        f"- latency_ms {json.dumps(summary.get('latency_ms') or {}, ensure_ascii=False)}",
        "",
    ]
    for r in results:
        mark = "PASS" if r.get("hard_passed") else ("SOFT" if r.get("soft_passed") else "FAIL")
        lines.append(
            f"- `{r['case_id']}` {mark} ({r.get('elapsed_ms')} ms): "
            f"{' -> '.join(r.get('actual_chain') or [])}"
        )
    write_text(OUTPUT_ROOT / "routing" / "report.md", "\n".join(lines) + "\n")
    return report


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--layer", choices=["all", "static", "routing"], default="all")
    parser.add_argument("--max-cases", type=int, default=0)
    parser.add_argument("--max-iterations", type=int, default=6)
    parser.add_argument("--keep-output", action="store_true")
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

    if args.layer in {"all", "static"}:
        print("[static] ...", flush=True)
        bundle["static"] = run_static_layer()
        print(f"[static] {bundle['static']['passed']}/{bundle['static']['total']}", flush=True)

    if args.layer in {"all", "routing"}:
        print("[routing] live LLM + mocks ...", flush=True)
        max_cases = args.max_cases if args.max_cases and args.max_cases > 0 else None
        bundle["routing"] = run_routing_layer(max_cases=max_cases, max_iterations=args.max_iterations)
        s = bundle["routing"]["summary"]
        print(
            f"[routing] soft={s['soft_passed']}/{s['total']} hard={s['hard_passed']}/{s['total']} "
            f"errors={s['errors']} leaks={s['agent_dispatch_leaks']}",
            flush=True,
        )

    write_json(OUTPUT_ROOT / "report.json", bundle)
    lines = ["# Post Architecture Verify", "", f"layer={args.layer}", ""]
    if "static" in bundle:
        s = bundle["static"]
        lines.append(f"## Static {s['passed']}/{s['total']}")
        for c in s["cases"]:
            lines.append(f"- {'PASS' if c['passed'] else 'FAIL'} {c['name']}")
        lines.append("")
    if "routing" in bundle:
        r = bundle["routing"]["summary"]
        lines.append(f"## Routing soft {r['soft_passed']}/{r['total']} hard {r['hard_passed']}/{r['total']}")
        for c in bundle["routing"]["cases"]:
            mark = "PASS" if c.get("hard_passed") else ("SOFT" if c.get("soft_passed") else "FAIL")
            lines.append(f"- `{c['case_id']}` {mark}: {' -> '.join(c.get('actual_chain') or [])}")
        lines.append("")
    write_text(OUTPUT_ROOT / "report.md", "\n".join(lines))
    print(f"report={repo_rel(OUTPUT_ROOT / 'report.json')}", flush=True)

    # Exit non-zero if static fails hard or routing has errors / agent_dispatch leaks
    if "static" in bundle and bundle["static"]["passed"] < bundle["static"]["total"]:
        return 2
    if "routing" in bundle:
        rs = bundle["routing"]["summary"]
        if rs["errors"] or rs["agent_dispatch_leaks"]:
            return 3
        if rs["soft_passed"] < rs["total"]:
            return 4
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
