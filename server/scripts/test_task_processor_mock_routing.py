"""Exercise the current supervisor tool pipeline with mocked executors.

This is a deterministic plumbing/regression check, not a model-routing
benchmark: each case supplies the next tool call itself, and the real
TaskProcessor preparation/execution path runs against stubs.  For the actual
model's first-step tool choice, see ``test_supervisor_routing_live.py``.
"""

from __future__ import annotations

import json
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.core.task_processor import TaskProcessor


OUTPUT_ROOT = REPO_ROOT / "server" / "scripts" / "generated" / "task_processor_mock_routing"

KNOWN_TOOLS = (
    "memory_search",
    "memory_timeline",
    "file",
    "meeting",
    "check",
    "delegate_agent",
    "role_builder",
    "schedule",
    "library",
    "final_answer",
)


@dataclass
class CaseSpec:
    case_id: str
    title: str
    task: str
    input_plan: Dict[str, Any] | List[Dict[str, Any]]
    expected_chain: List[str]
    home_conversation: bool = False


@dataclass
class RunState:
    spec: CaseSpec
    call_records: List[Dict[str, Any]] = field(default_factory=list)
    prepared: List[Dict[str, Any]] = field(default_factory=list)
    results: List[Dict[str, Any]] = field(default_factory=list)


CASES = [
    CaseSpec(
        case_id="case_01_memory_search",
        title="历史记忆回顾",
        task="回顾一下我之前提过的晨间写作习惯，总结成 3 条要点。",
        input_plan={"tool": "memory_search", "query": "回顾之前提过的晨间写作习惯"},
        expected_chain=["memory_search", "final_answer"],
    ),
    CaseSpec(
        case_id="case_02_memory_timeline",
        title="按时间回查",
        task="我上周说过哪些关于账号迁移的安排？",
        input_plan={"tool": "memory_timeline", "query": "上周账号迁移有哪些安排", "range": "上周"},
        expected_chain=["memory_timeline", "final_answer"],
    ),
    CaseSpec(
        case_id="case_03_file_read",
        title="读取工作区文件",
        task="读一下 work/notes.md 的内容。",
        input_plan={"tool": "file", "command": "cat work/notes.md"},
        expected_chain=["file", "final_answer"],
    ),
    CaseSpec(
        case_id="case_04_check_blocks",
        title="展开资料块",
        task="展开资料块 1、3 的正文。",
        input_plan={"tool": "check", "query": "展开资料块", "block_ids": [1, 3]},
        expected_chain=["check", "final_answer"],
    ),
    CaseSpec(
        case_id="case_05_delegate_consult",
        title="先咨询再决定",
        task="我还没定方案，先找几个 CLI 讨论一下怎么拆这个项目。",
        input_plan={
            "tool": "delegate_agent",
            "operation": "consult",
            "query": "讨论项目拆分、分工和风险",
        },
        expected_chain=["delegate_agent", "final_answer"],
    ),
    CaseSpec(
        case_id="case_06_delegate_execute",
        title="显式调用 Codex 执行",
        task="调用 codex 帮我 review 一下 src/app.js。",
        input_plan={
            "tool": "delegate_agent",
            "operation": "execute",
            "agent": "codex",
            "query": "审查 src/app.js 并给出修改建议",
            "package": {"title": "src/app.js 代码审查", "deliverables": ["审查报告"]},
        },
        expected_chain=["delegate_agent", "final_answer"],
    ),
    CaseSpec(
        case_id="case_07_schedule",
        title="创建日程提醒",
        task="明天早上 9 点提醒我给客户发周报。",
        input_plan={"tool": "schedule", "kind": "schedule", "query": "明天早上 9 点提醒我给客户发周报"},
        expected_chain=["schedule", "final_answer"],
    ),
    CaseSpec(
        case_id="case_08_role_builder",
        title="开始角色设计",
        task="帮我设计一个新的 Workbench 角色。",
        input_plan={"tool": "role_builder", "operation": "begin"},
        expected_chain=["role_builder", "final_answer"],
    ),
    CaseSpec(
        case_id="case_09_library_plan",
        title="文件库整理方案",
        task="把 library/旧报告.pdf 移到 library/报告/，先给我方案。",
        input_plan={
            "tool": "library",
            "operation": "plan",
            "actions": [{"action": "move", "path": "library/旧报告.pdf", "to_dir": "library/报告"}],
        },
        expected_chain=["library", "final_answer"],
        home_conversation=True,
    ),
    CaseSpec(
        case_id="case_10_meeting_post",
        title="协作频道发言",
        task="在会议频道里发一句：今晚八点对齐接口。",
        input_plan={"tool": "meeting", "operation": "post", "content": "今晚八点对齐接口。"},
        expected_chain=["meeting", "final_answer"],
    ),
    CaseSpec(
        case_id="case_11_file_batch",
        title="批量读查文件",
        task="一次读 work/a.md、work/b.md，并搜索 work 里的 TODO。",
        input_plan={
            "tool": "file",
            "commands": ["cat work/a.md", "cat work/b.md", "grep TODO work"],
            "think": "批量读查",
        },
        expected_chain=["file", "final_answer"],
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


def install_mocks(processor: TaskProcessor, state: RunState) -> None:
    def call(tool_name: str, task_plan: Dict[str, Any], user_input: str, message: str, extra: Dict[str, Any] | None = None) -> Dict[str, Any]:
        params = dict(task_plan.get("params") or {})
        record = {
            "tool": tool_name,
            "query": str(params.get("query") or task_plan.get("query") or ""),
            "operation": str(task_plan.get("operation") or params.get("operation") or ""),
            "agent": str(params.get("agent") or ""),
            "command": str(params.get("command") or ""),
            "commands": len(task_plan.get("commands") or []) if tool_name == "file" else 0,
        }
        state.call_records.append(record)
        result = {"mock": True, **record}
        if extra:
            result.update(extra)
        response = processor._build_agent_response(
            success=True,
            message=message,
            source=tool_name,
            result=result,
        )
        state.results.append(response)
        return response

    def mock_memory_search(task_plan, user_input):
        return call("memory_search", task_plan, user_input, "Mock memory_search returned 2 memory notes.", {"data_block_ids": [1, 2]})

    def mock_memory_timeline(task_plan, user_input):
        return call("memory_timeline", task_plan, user_input, "Mock memory_timeline returned 1 timeline hit.", {"data_block_ids": [3]})

    def mock_file(task_plan, user_input):
        return call("file", task_plan, user_input, "Mock file command succeeded.", {"data_block_ids": [4]})

    def mock_check(task_plan, user_input):
        return call("check", task_plan, user_input, "Mock check expanded requested blocks.", {"data_block_ids": [1, 3]})

    def mock_delegate_agent(task_plan, user_input):
        operation = str(task_plan.get("operation") or "execute")
        package_id = "pkg-mock" if operation in {"execute", "audit"} else ""
        return call(
            "delegate_agent",
            task_plan,
            user_input,
            f"Mock delegate_agent {operation} succeeded.",
            {"package_id": package_id, "data_block_ids": [5]},
        )

    def mock_role_builder(task_plan, user_input):
        operation = str(task_plan.get("operation") or "begin")
        return call("role_builder", task_plan, user_input, f"Mock role_builder {operation} succeeded.")

    def mock_schedule(task_plan, user_input):
        kind = str(task_plan.get("kind") or "reminder")
        return call("schedule", task_plan, user_input, f"Mock schedule {kind} succeeded.")

    def mock_library(task_plan, user_input):
        operation = str(task_plan.get("operation") or "")
        return call("library", task_plan, user_input, f"Mock library {operation} succeeded.")

    def mock_meeting(task_plan, user_input):
        operation = str(task_plan.get("operation") or "")
        return call("meeting", task_plan, user_input, f"Mock meeting {operation} succeeded.")

    def mock_final_answer(task_plan, user_input):
        response = call("final_answer", task_plan, user_input, "Mock final answer generated.")
        response["content"] = str(task_plan.get("content") or "")
        return response

    processor.available_tools = {
        "memory_search": mock_memory_search,
        "memory_timeline": mock_memory_timeline,
        "file": mock_file,
        "meeting": mock_meeting,
        "check": mock_check,
        "delegate_agent": mock_delegate_agent,
        "role_builder": mock_role_builder,
        "schedule": mock_schedule,
        "library": mock_library,
        "final_answer": mock_final_answer,
    }


def run_case(spec: CaseSpec) -> Dict[str, Any]:
    state = RunState(spec=spec)
    processor = TaskProcessor()
    processor.max_iterations = 8
    if spec.home_conversation:
        processor.current_conversation_id = "single_user_main"
    install_mocks(processor, state)

    raw_steps = spec.input_plan if isinstance(spec.input_plan, list) else [spec.input_plan]
    for raw_step in raw_steps:
        prepared = processor._prepare_task_plan_for_execution(dict(raw_step), spec.task)
        state.prepared.append(prepared)
        result = processor._execute_task_plan(prepared, spec.task)
        if isinstance(result, dict):
            processor.think_pool.append(
                {
                    "step": len(processor.think_pool) + 1,
                    "tool": prepared.get("tool"),
                    "operation": prepared.get("operation") or prepared.get("kind", ""),
                    "think": prepared.get("think", ""),
                    "success": bool(result.get("success")),
                }
            )

    if not state.call_records or state.call_records[-1]["tool"] != "final_answer":
        final_plan = processor._prepare_task_plan_for_execution(
            {"tool": "final_answer", "content": "请整理并输出最终结果。"},
            spec.task,
            apply_guardrails=False,
        )
        state.prepared.append(final_plan)
        processor._execute_task_plan(final_plan, spec.task)
        processor.think_pool.append(
            {
                "step": len(processor.think_pool) + 1,
                "tool": "final_answer",
                "operation": "",
                "think": "",
                "success": True,
            }
        )

    actual_chain = [item["tool"] for item in state.call_records if item["tool"] in KNOWN_TOOLS]
    result = {
        "case_id": spec.case_id,
        "title": spec.title,
        "task": spec.task,
        "expected_chain": spec.expected_chain,
        "actual_chain": actual_chain,
        "exact_match": actual_chain == spec.expected_chain,
        "prepared": state.prepared,
        "calls": state.call_records,
        "final_content": state.results[-1].get("content", "") if state.results else "",
    }
    return result


def build_markdown_report(results: List[Dict[str, Any]]) -> str:
    lines = [
        "# Task Processor Mock Pipeline Report",
        "",
        "本报告是工具管线的确定性回归检查：下一步工具由脚本指定，执行器为 mock；它不代表真实模型的路由准确率。真实模型首步选择见 `test_supervisor_routing_live.py`。",
        "",
    ]
    for item in results:
        lines.extend(
            [
                f"## {item['case_id']} | {item['title']}",
                "",
                f"- Task: {item['task']}",
                f"- Expected: {' -> '.join(item['expected_chain'])}",
                f"- Actual: {' -> '.join(item['actual_chain']) or '(empty)'}",
                f"- Exact match: {item['exact_match']}",
                "",
            ]
        )
    summary = {
        "total_cases": len(results),
        "exact_match_cases": sum(1 for item in results if item["exact_match"]),
    }
    lines.extend(["## Summary", "", json.dumps(summary, ensure_ascii=False, indent=2), ""])
    return "\n".join(lines)


def main() -> int:
    results = [run_case(case) for case in CASES]
    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    active_ids = {case.case_id for case in CASES}
    for child in OUTPUT_ROOT.iterdir():
        if child.is_dir() and child.name.startswith("case_") and child.name not in active_ids:
            shutil.rmtree(child)
    for item in results:
        case_dir = OUTPUT_ROOT / item["case_id"]
        write_json(case_dir / "result.json", item)
        write_text(
            case_dir / "summary.md",
            "\n".join(
                [
                    f"# {item['title']}",
                    "",
                    f"- Task: {item['task']}",
                    f"- Expected: {' -> '.join(item['expected_chain'])}",
                    f"- Actual: {' -> '.join(item['actual_chain']) or '(empty)'}",
                    f"- Exact match: {item['exact_match']}",
                    "",
                ]
            ),
        )
    summary = {
        "total_cases": len(results),
        "exact_match_cases": sum(1 for item in results if item["exact_match"]),
    }
    write_json(OUTPUT_ROOT / "report.json", {"ok": summary["exact_match_cases"] == summary["total_cases"], "cases": results, "summary": summary})
    write_text(OUTPUT_ROOT / "report.md", build_markdown_report(results))
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"report_path={repo_rel(OUTPUT_ROOT / 'report.json')}")
    return 0 if summary["exact_match_cases"] == summary["total_cases"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
