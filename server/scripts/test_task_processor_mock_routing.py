from __future__ import annotations

import json
import shutil
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Dict, List


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.core.task_processor import TaskProcessor


OUTPUT_ROOT = REPO_ROOT / "server" / "scripts" / "generated" / "task_processor_mock_routing"

KNOWN_TOOLS = (
    "search_knowledge",
    "web_capability",
    "file_manage",
    "delegate_agent",
    "schedule",
    "check",
    "final_answer",
)


@dataclass
class CaseSpec:
    case_id: str
    title: str
    task: str
    input_plan: Dict[str, Any] | List[Dict[str, Any]]
    expected_chain: List[str]


@dataclass
class RunState:
    spec: CaseSpec
    case_dir: Path
    call_records: List[Dict[str, Any]] = field(default_factory=list)
    created_block_ids: List[int] = field(default_factory=list)
    created_files: List[str] = field(default_factory=list)
    final_content: str = ""
    first_prepared_step: Any = None


CASES = [
    CaseSpec(
        case_id="case_01_memory_recall",
        title="历史记忆回顾",
        task="回顾一下我之前提过的晨间写作习惯，总结成 3 条要点。",
        input_plan={"tool": "search_knowledge", "query": "回顾晨间写作习惯"},
        expected_chain=["search_knowledge", "final_answer"],
    ),
    CaseSpec(
        case_id="case_02_web_summary",
        title="外部信息摘要",
        task="帮我查一下最近 AI 芯片领域的重要动态，直接给我一个简短摘要。",
        input_plan={"tool": "web_capability", "mode": "collect", "query": "最近 AI 芯片领域的重要动态"},
        expected_chain=["web_capability", "final_answer"],
    ),
    CaseSpec(
        case_id="case_03_archive_to_workspace",
        title="归档资料转工作区产物",
        task="根据归档资料库里的 Q2 销售复盘材料，生成一份工作区里的执行摘要草稿。",
        input_plan=[
            {"tool": "delegate_agent", "target": "toolkit", "query": "根据归档资料库里的 Q2 销售复盘材料，生成一份工作区里的执行摘要草稿。"},
            {"tool": "final_answer", "query": "根据刚收集的归档资料，在工作区生成一份执行摘要草稿。"},
        ],
        expected_chain=["file_manage", "delegate_agent", "final_answer"],
    ),
    CaseSpec(
        case_id="case_04_web_to_workspace",
        title="联网调研后生成日报",
        task="调研最近的 AI 芯片新闻，并在工作区生成一份日报 markdown 草稿。",
        input_plan=[
            {"tool": "web_capability", "mode": "collect", "query": "调研最近的 AI 芯片新闻，并在工作区生成一份日报 markdown 草稿。"},
            {"tool": "final_answer", "query": "基于刚收集的外部信息，在工作区生成一份日报 markdown 草稿。"},
        ],
        expected_chain=["web_capability", "delegate_agent", "final_answer"],
    ),
    CaseSpec(
        case_id="case_05_workspace_only",
        title="工作区内整理产物",
        task="把工作区里的会议纪要整理成对外通知初稿。",
        input_plan={"tool": "delegate_agent", "target": "toolkit", "query": "把工作区里的会议纪要整理成对外通知初稿。"},
        expected_chain=["delegate_agent", "final_answer"],
    ),
    CaseSpec(
        case_id="case_06_code_task_delegate",
        title="代码任务默认外调",
        task="请修复这个 Python 脚本的报错，并说明原因。",
        input_plan={"tool": "final_answer", "content": "先假设可以直接答复。"},
        expected_chain=["delegate_agent", "final_answer"],
    ),
    CaseSpec(
        case_id="case_07_explicit_codex_delegate",
        title="显式调用 Codex",
        task="调用 codex 帮我 review 一下这个 Vue 组件的潜在问题。",
        input_plan={"tool": "delegate_agent", "target": "codex", "query": "调用 codex 帮我 review 一下这个 Vue 组件的潜在问题。"},
        expected_chain=["delegate_agent", "final_answer"],
    ),
    CaseSpec(
        case_id="case_08_plain_text_stays_local",
        title="普通文本任务不外调",
        task="帮我把这段周记整理成更温和、更清晰的表达。",
        input_plan={"tool": "final_answer", "query": "帮我把这段周记整理成更温和、更清晰的表达。", "content": "这是润色后的表达。"},
        expected_chain=["final_answer"],
    ),
    CaseSpec(
        case_id="case_09_schedule_reminder",
        title="预定日程边界",
        task="明天早上 9 点提醒我给客户发周报。",
        input_plan={"tool": "final_answer", "content": "先假设可以直接答复。"},
        expected_chain=["schedule", "final_answer"],
    ),
    CaseSpec(
        case_id="case_10_personalized_breakfast",
        title="个性化生成前先调记忆",
        task="帮我安排明早早餐，按我的习惯来。",
        input_plan=[
            {"tool": "search_knowledge", "query": "帮我安排明早早餐，按我的习惯来。"},
            {"tool": "delegate_agent", "target": "toolkit", "query": "帮我安排明早早餐，按我的习惯来。"},
            {"tool": "final_answer", "query": "结合刚才查到的记忆，给出明早早餐安排。"},
        ],
        expected_chain=["search_knowledge", "delegate_agent", "final_answer"],
    ),
]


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


def dedupe_keep_order(values: List[str]) -> List[str]:
    seen = set()
    result: List[str] = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result


def get_context_block_ids(processor: TaskProcessor) -> List[int]:
    return list(getattr(processor, "_context_block_ids", []) or [])


def get_context_file_names(processor: TaskProcessor) -> List[str]:
    return list(getattr(processor, "_context_file_names", []) or [])


def build_memory_samples(query: str) -> List[str]:
    if "晨间写作" in query or "写作" in query:
        return [
            "历史记录 A：用户之前提过晨间写作通常安排在 07:00 到 07:40，先列提纲，再快速成稿。",
            "历史记录 B：用户偏好把晨间写作控制在短时稳定节奏，重点沉淀可复用观点和素材卡片。",
            "历史记录 C：用户说过晨间写作最怕流程过长，所以希望输出结构简单、容易连续坚持。",
        ]
    return [
        f"历史记录 A：过去对话里围绕“{query}”提到过稳定偏好与长期目标。",
        f"历史记录 B：与“{query}”相关的历史材料显示，用户更偏好简洁、可执行的整理方式。",
    ]


def build_web_samples(query: str) -> List[str]:
    today = date.today().isoformat()
    return [
        f"{today} | 外部动态 1：与“{query}”相关的头部厂商更新了产品路线，重点强调推理效率与成本控制。",
        f"{today} | 外部动态 2：行业报道提到，与“{query}”相关的部署场景正在从训练转向更明确的推理落地。",
        f"{today} | 外部动态 3：分析文章认为，近期市场讨论集中在供应链稳定性、能效和落地速度。",
    ]


def build_archive_samples(query: str) -> List[tuple[str, str]]:
    lowered = query.lower()
    if "q2" in lowered or "销售" in query:
        return [
            (
                "archive/q2_sales_review.md",
                "# Q2 Sales Review\n\n- Revenue grew in two core regions.\n- The main drag came from delayed enterprise deals.\n- Next-quarter focus is conversion and channel follow-up.\n",
            ),
            (
                "archive/channel_followup_notes.txt",
                "Channel notes:\n1. Strengthen follow-up rhythm.\n2. Shorten proposal cycle.\n3. Add a weekly risk review.\n",
            ),
        ]
    return [
        (
            "archive/general_archive_note.md",
            "# Archive Note\n\n- Sample archived material.\n- Used only for mock routing tests.\n",
        )
    ]


def build_dispatch_output_name(query: str) -> str:
    if "日报" in query or "markdown" in query.lower():
        return "workspace/daily_brief_draft.md"
    if "通知" in query:
        return "workspace/external_notice_draft.md"
    if "执行摘要" in query or "摘要" in query:
        return "workspace/executive_summary_draft.md"
    return "workspace/dispatch_result.md"


def build_dispatch_output(query: str, context_summary: str) -> str:
    if "日报" in query or "markdown" in query.lower():
        return (
            "# 日报草稿\n\n"
            "## 今日主题\n"
            f"- {query}\n\n"
            "## 已整理要点\n"
            f"{context_summary or '- 暂无上下文摘要'}\n"
        )
    if "通知" in query:
        return (
            "# 对外通知初稿\n\n"
            "各位好，\n\n"
            f"根据现有会议纪要，现将本次事项整理如下：\n{context_summary or '- 暂无上下文摘要'}\n\n"
            "请相关同事务必按节点推进。\n"
        )
    return (
        "# 工作区产物草稿\n\n"
        f"任务：{query}\n\n"
        "## 参考摘要\n"
        f"{context_summary or '- 暂无上下文摘要'}\n"
    )


def build_delegate_output(query: str, context_summary: str, mode: str, target: str) -> str:
    return (
        "外部智能体处理结果\n"
        f"- mode: {mode or 'local_external'}\n"
        f"- target: {target or 'auto'}\n"
        f"- task: {query}\n"
        f"- context: {context_summary or '暂无上下文摘要'}\n"
        "- conclusion: 已给出可供主管直接汇总的处理结果。\n"
    )


def add_block(
    processor: TaskProcessor,
    state: RunState,
    data: Any,
    *,
    data_type: str,
    source: str,
    metadata: Dict[str, Any] | None = None,
) -> int:
    block_id = processor.data_manager.add_data(
        data,
        data_type=data_type,
        source=source,
        metadata=metadata or {},
    )
    state.created_block_ids.append(block_id)
    return block_id


def record_call(
    processor: TaskProcessor,
    state: RunState,
    tool_name: str,
    task_plan: Dict[str, Any],
) -> Dict[str, Any]:
    params = dict(task_plan.get("params") or {})
    record = {
        "tool": tool_name,
        "query": params.get("query") or task_plan.get("query") or "",
        "mode": task_plan.get("mode") or params.get("mode") or params.get("query_mode") or "",
        "operation": task_plan.get("kind") or params.get("kind") or task_plan.get("operation") or params.get("operation") or "",
        "params": params,
        "context_block_ids_before": get_context_block_ids(processor),
        "context_file_names_before": get_context_file_names(processor),
    }
    state.call_records.append(record)
    return record


def finalize_call(
    record: Dict[str, Any],
    response: Dict[str, Any],
) -> Dict[str, Any]:
    payload = response.get("result") if isinstance(response.get("result"), dict) else {}
    record["success"] = bool(response.get("success"))
    record["message"] = response.get("message", "")
    record["returned_block_ids"] = []
    if isinstance(payload.get("data_block_ids"), list):
        record["returned_block_ids"].extend(payload["data_block_ids"])
    record["returned_file_names"] = payload.get("file_names") or []
    return response


def install_mocks(processor: TaskProcessor, state: RunState) -> None:
    def mock_search_knowledge(task_plan: Dict[str, Any], user_input: str) -> Dict[str, Any]:
        record = record_call(processor, state, "search_knowledge", task_plan)
        query = record["query"] or user_input
        ids = [
            add_block(
                processor,
                state,
                sample,
                data_type="memory_note",
                source="mock/search_knowledge",
                metadata={"query": query},
            )
            for sample in build_memory_samples(query)
        ]
        response = processor._build_agent_response(
            success=True,
            message=f"Mock search_knowledge returned {len(ids)} memory snippets.",
            source="search_knowledge",
            result={
                "data_block_ids": ids,
                "execution_history": [
                    {"action": "retrieve_memory", "query": query, "stage": "mock"}
                ],
            },
        )
        return finalize_call(record, response)

    def mock_web_capability(task_plan: Dict[str, Any], user_input: str) -> Dict[str, Any]:
        record = record_call(processor, state, "web_capability", task_plan)
        query = record["query"] or user_input
        mode = "collect"
        ids: List[int] = [
            add_block(
                processor,
                state,
                sample,
                data_type="web_note",
                source="mock/web_capability",
                metadata={"query": query, "mode": mode},
            )
            for sample in build_web_samples(query)
        ]
        response = processor._build_agent_response(
            success=True,
            message=f"Mock web_capability ({mode}) returned {len(ids)} web snippets.",
            source="web_capability",
            result={
                "data_block_ids": ids,
                "execution_history": [
                    {"action": "web_collect", "query": query, "stage": "mock"}
                ],
            },
        )
        return finalize_call(record, response)

    def mock_file_manage(task_plan: Dict[str, Any], user_input: str) -> Dict[str, Any]:
        record = record_call(processor, state, "file_manage", task_plan)
        query = record["query"] or user_input
        query_mode = record["mode"] or "reference"
        ids: List[int] = []
        file_names: List[str] = []
        for relative_name, content in build_archive_samples(query):
            file_path = state.case_dir / relative_name
            write_text(file_path, content)
            file_name = repo_rel(file_path)
            file_names.append(file_name)
            state.created_files.append(file_name)
            ids.append(
                add_block(
                    processor,
                    state,
                    f"归档资料摘录：{file_path.name}\n\n{content}",
                    data_type="archive_reference" if query_mode == "reference" else "archive_file",
                    source=file_name,
                    metadata={"query": query, "query_mode": query_mode},
                )
            )
        response = processor._build_agent_response(
            success=True,
            message=f"Mock file_manage returned {len(file_names)} archived files.",
            source="file_manage",
            result={
                "data_block_ids": ids,
                "file_names": file_names,
                "execution_history": [
                    {"action": "lookup_archive", "query": query, "query_mode": query_mode, "stage": "mock"}
                ],
            },
        )
        return finalize_call(record, response)

    def mock_delegate_agent(task_plan: Dict[str, Any], user_input: str) -> Dict[str, Any]:
        # Unified scheduler mock: toolkit (workspace) vs CLI path by target.
        record = record_call(processor, state, "delegate_agent", task_plan)
        query = record["query"] or user_input
        mode = record["mode"] or "local_external"
        target = str(task_plan.get("target") or record["params"].get("target") or "auto").strip().lower()
        context_ids = get_context_block_ids(processor)
        context_summary = processor.data_manager.get_multiple_summaries(context_ids) if context_ids else ""
        toolkitish = target in {"toolkit", "auto", "dispatch", ""} or (
            "工作区" in query or "workspace" in query.lower() or "通知" in query or "摘要" in query or "日报" in query
        )
        if toolkitish and target not in {"codex", "claude", "opencode"}:
            relative_name = build_dispatch_output_name(query)
            output_path = state.case_dir / relative_name
            output_text = build_dispatch_output(query, context_summary)
            write_text(output_path, output_text)
            file_name = repo_rel(output_path)
            state.created_files.append(file_name)
            block_id = add_block(
                processor,
                state,
                output_text,
                data_type="workspace_result",
                source=file_name,
                metadata={"query": query, "executor": "toolkit"},
            )
            response = processor._build_agent_response(
                success=True,
                message=f"Mock delegate_agent(toolkit) created {file_name}.",
                source="delegate_agent",
                result={
                    "data_block_ids": [block_id],
                    "file_names": [file_name],
                    "executor": "toolkit",
                    "execution_history": [
                        {"action": "create_workspace_output", "query": query, "stage": "mock"}
                    ],
                },
            )
            return finalize_call(record, response)

        block_id = add_block(
            processor,
            state,
            build_delegate_output(query, context_summary, mode, target),
            data_type="delegate_agent_result",
            source=f"mock/delegate_agent/{target}",
            metadata={
                "query": query,
                "mode": mode,
                "target": target,
                "reason": record["params"].get("reason") or "",
            },
        )
        response = processor._build_agent_response(
            success=True,
            message=f"Mock delegate_agent completed via {target}.",
            source="delegate_agent",
            result={
                "data_block_ids": [block_id],
                "delegate_result": {
                    "mode": mode,
                    "target": target,
                    "summary": f"Handled delegated task: {query}",
                },
                "execution_history": [
                    {"action": "delegate_task", "query": query, "target": target, "stage": "mock"}
                ],
            },
        )
        return finalize_call(record, response)

    def mock_check(task_plan: Dict[str, Any], user_input: str) -> Dict[str, Any]:
        record = record_call(processor, state, "check", task_plan)
        context_ids = get_context_block_ids(processor)
        preview = (
            processor.data_manager.render_blocks(context_ids, include_data=True, max_chars=3000)
            if context_ids
            else "No context blocks available."
        )
        block_id = add_block(
            processor,
            state,
            preview,
            data_type="check_preview",
            source="mock/check",
            metadata={"source_block_ids": context_ids},
        )
        response = processor._build_agent_response(
            success=True,
            message=f"Mock check loaded detailed preview for {len(context_ids)} blocks.",
            source="check",
            result={
                "data_block_ids": [block_id],
                "selected_block_ids": context_ids,
                "execution_history": [
                    {"action": "load_context_preview", "source_block_ids": context_ids, "stage": "mock"}
                ],
            },
        )
        return finalize_call(record, response)

    def mock_schedule(task_plan: Dict[str, Any], user_input: str) -> Dict[str, Any]:
        record = record_call(processor, state, "schedule", task_plan)
        query = record["query"] or user_input
        kind = record["operation"] or "reminder"
        block_id = add_block(
            processor,
            state,
            f"日程示例：已 mock 执行 {kind}。任务：{query}",
            data_type="system_action",
            source="mock/schedule",
            metadata={"kind": kind, "query": query},
        )
        response = processor._build_agent_response(
            success=True,
            message=f"Mock schedule executed {kind}.",
            source="schedule",
            result={
                "data_block_ids": [block_id],
                "kind": kind,
                "execution_history": [
                    {"action": kind, "query": query, "stage": "mock"}
                ],
            },
        )
        return finalize_call(record, response)

    def mock_final_answer(task_plan: Dict[str, Any], user_input: str) -> Dict[str, Any]:
        record = record_call(processor, state, "final_answer", task_plan)
        context_ids = get_context_block_ids(processor)
        summaries = processor.data_manager.get_multiple_summaries(context_ids) if context_ids else "无"
        file_names = dedupe_keep_order(state.created_files + get_context_file_names(processor))
        tool_chain = [item["tool"] for item in state.call_records]
        lines = [
            "这是 mock 路由测试下的最终答复。",
            f"用户任务：{user_input}",
            f"主管实际调用链：{' -> '.join(tool_chain)}",
            "当前示例材料摘要：",
            summaries,
        ]
        if file_names:
            lines.append(f"关联文件：{', '.join(file_names)}")
        state.final_content = "\n".join(lines)
        response = {
            "success": True,
            "message": "Mock final answer generated.",
            "content": state.final_content,
            "source": "final_answer",
            "result": {
                "selected_block_ids": context_ids,
                "file_names": file_names,
                "execution_history": [
                    {"action": "compose_final_answer", "stage": "mock"}
                ],
            },
        }
        return finalize_call(record, response)

    processor.available_tools = {
        "search_knowledge": mock_search_knowledge,
        "web_capability": mock_web_capability,
        "file_manage": mock_file_manage,
        "delegate_agent": mock_delegate_agent,
        "schedule": mock_schedule,
        "check": mock_check,
        "final_answer": mock_final_answer,
    }


def run_case(spec: CaseSpec) -> Dict[str, Any]:
    case_dir = OUTPUT_ROOT / spec.case_id
    case_dir.mkdir(parents=True, exist_ok=True)

    processor = TaskProcessor()
    processor.max_iterations = 8
    state = RunState(spec=spec, case_dir=case_dir)
    install_mocks(processor, state)

    raw_steps = spec.input_plan if isinstance(spec.input_plan, list) else [spec.input_plan]
    normalized_steps: List[Dict[str, Any]] = []
    for index, raw_step in enumerate(raw_steps, start=1):
        normalized_step = processor._prepare_task_plan_for_execution(
            dict(raw_step),
            spec.task,
        )
        if index == 1:
            state.first_prepared_step = normalized_step
        normalized_steps.append(normalized_step)
        step_result = processor._execute_task_plan(normalized_step, spec.task)
        if isinstance(step_result, dict):
            processor._append_result_blocks_to_context(step_result)
        processor.think_pool.append(
            {
                "step": index,
                "tool": normalized_step.get("tool"),
                "operation": normalized_step.get("kind") or normalized_step.get("operation", ""),
                "think": normalized_step.get("think", ""),
                "success": bool(step_result.get("success")) if isinstance(step_result, dict) else True,
            }
        )

    if not normalized_steps or str(normalized_steps[-1].get("tool") or "") != "final_answer":
        final_plan = processor._prepare_task_plan_for_execution(
            {"tool": "final_answer", "content": "请整理并输出最终结果。"},
            spec.task,
            apply_guardrails=False,
        )
        final_result = processor._execute_task_plan(final_plan, spec.task)
        processor.think_pool.append(
            {
                "step": len(normalized_steps) + 1,
                "tool": final_plan.get("tool"),
                "operation": final_plan.get("operation", ""),
                "think": final_plan.get("think", ""),
                "success": bool(final_result.get("success")) if isinstance(final_result, dict) else True,
            }
        )

    think_pool = processor.get_think_pool()
    actual_chain = [entry.get("tool") for entry in think_pool if entry.get("tool") in KNOWN_TOOLS]
    actual_without_check = [tool for tool in actual_chain if tool != "check"]
    expected_without_check = [tool for tool in spec.expected_chain if tool != "check"]
    selectable_ids = processor.data_manager.get_selectable_ids()

    result = {
        "case_id": spec.case_id,
        "title": spec.title,
        "task": spec.task,
        "expected_chain": spec.expected_chain,
        "actual_chain": actual_chain,
        "actual_chain_without_check": actual_without_check,
        "exact_match": actual_chain == spec.expected_chain,
        "match_without_check": actual_without_check == expected_without_check,
        "has_consecutive_duplicate_calls": any(
            left == right for left, right in zip(actual_chain, actual_chain[1:])
        ),
        "first_prepared_step": state.first_prepared_step,
        "call_records": state.call_records,
        "think_pool": think_pool,
        "created_block_ids": state.created_block_ids,
        "selectable_block_ids": selectable_ids,
        "data_summaries": processor.data_manager.get_multiple_summaries(selectable_ids),
        "created_files": dedupe_keep_order(state.created_files),
        "final_content": state.final_content,
    }

    write_json(case_dir / "result.json", result)
    write_text(
        case_dir / "summary.md",
        "\n".join(
            [
                f"# {spec.title}",
                "",
                f"- Task: {spec.task}",
                f"- Expected chain: {' -> '.join(spec.expected_chain)}",
                f"- Actual chain: {' -> '.join(actual_chain) if actual_chain else '(empty)'}",
                f"- Exact match: {result['exact_match']}",
                f"- Match without check: {result['match_without_check']}",
                f"- Consecutive duplicate calls: {result['has_consecutive_duplicate_calls']}",
                "",
                "## Final Content",
                "",
                state.final_content or "(empty)",
                "",
                "## Created Files",
                "",
                *(f"- {file_name}" for file_name in dedupe_keep_order(state.created_files)),
            ]
        ),
    )
    return result


def build_markdown_report(results: List[Dict[str, Any]]) -> str:
    lines = [
        "# Task Processor Mock Routing Report",
        "",
        "该报告只测试主管路由、模块选择与 query；所有模块内部执行均为 mock。",
        "",
    ]
    for item in results:
        lines.extend(
            [
                f"## {item['case_id']} | {item['title']}",
                "",
                f"- Task: {item['task']}",
                f"- Expected: {' -> '.join(item['expected_chain'])}",
                f"- Actual: {' -> '.join(item['actual_chain']) if item['actual_chain'] else '(empty)'}",
                f"- Exact match: {item['exact_match']}",
                f"- Match without check: {item['match_without_check']}",
                f"- Consecutive duplicate calls: {item['has_consecutive_duplicate_calls']}",
                "",
            ]
        )
    return "\n".join(lines)


def main() -> int:
    if OUTPUT_ROOT.exists():
        shutil.rmtree(OUTPUT_ROOT)
    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)

    results = [run_case(spec) for spec in CASES]

    report = {
        "ok": True,
        "output_root": repo_rel(OUTPUT_ROOT),
        "cases": results,
        "summary": {
            "total_cases": len(results),
            "exact_match_cases": sum(1 for item in results if item["exact_match"]),
            "match_without_check_cases": sum(1 for item in results if item["match_without_check"]),
            "cases_with_consecutive_duplicate_calls": sum(
                1 for item in results if item["has_consecutive_duplicate_calls"]
            ),
        },
    }
    write_json(OUTPUT_ROOT / "report.json", report)
    write_text(OUTPUT_ROOT / "report.md", build_markdown_report(results))
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
    print(f"report_path={repo_rel(OUTPUT_ROOT / 'report.json')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
