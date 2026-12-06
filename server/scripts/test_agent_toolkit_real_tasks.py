from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.agent_toolkit.api import list_tool_catalog, run_task_sync
from server.app.core_tool.agent_toolkit.skill.runtime_profile import infer_skill_execution_mode


RUN_ROOT = REPO_ROOT / "server" / "scripts" / "agent_toolkit_real_task_runs"
BASE_FILE_TOOL_KEYS = [
    "file_system---list_files",
    "file_system---read_file",
    "file_system---search_file_name",
    "file_system---search_file_content",
    "file_system---write_file",
]
EDIT_FILE_TOOL_KEYS = BASE_FILE_TOOL_KEYS + [
    "file_system---replace_text",
    "file_system---append_file",
]
CHART_TASK_TOOL_KEYS = [
    "chart_generator---generate_chart",
    "file_system---write_file",
]
DOWNLOAD_TASK_TOOL_KEYS = [
    "downloader---download",
    "file_system---write_file",
]


@dataclass
class TaskCase:
    name: str
    description: str
    task: str
    input_files: Dict[str, str]
    read_paths: List[str]
    write_paths: List[str]
    allowed_tool_keys: List[str]
    tool_bindings: List[Dict[str, Any]] = field(default_factory=list)
    expected_files: List[str] = field(default_factory=list)
    required_tools_all: List[str] = field(default_factory=list)
    required_tools_any: List[str] = field(default_factory=list)
    require_file_diffs: List[str] = field(default_factory=list)
    content_must_include: Dict[str, List[str]] = field(default_factory=dict)
    content_must_exclude: Dict[str, List[str]] = field(default_factory=dict)
    max_chat_round: int = 14
    network_enabled: bool = False


def now_stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")
def safe_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
def safe_load_json(path: Path) -> Dict[str, Any]:
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"found": False, "error": str(exc)}
    if not isinstance(loaded, dict):
        return {"found": False, "error": "payload is not an object"}
    return {"found": True, "payload": loaded}
def preview_text(path: Path, limit: int = 1800) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except Exception as exc:
        return f"[preview unavailable] {exc}"
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n...[truncated {len(text) - limit} chars]"


def normalize_path_separators(text: str) -> str:
    return str(text or "").replace("\\", "/")


def _collector_fixture() -> str:
    return """# collector_data

> 说明：以下条目用于离线文件分析测试，链接已替换为真实公开页面。

## 条目 1
- 标题：2026年智能体AI展望
- 来源：36Kr
- 时间：2026-03-03
- 链接：https://36kr.com/p/3674170286776964
- 摘要：文章强调 2026 年智能体从演示转向规模化生产，核心价值在于编排、验证和多角色协同，而不是单一聊天能力。

## 条目 2
- 标题：2026 AI真正元年：从一人公司到AI自治社交
- 来源：36Kr
- 时间：2026-03-02
- 链接：https://www.36kr.com/p/3674210963923847
- 摘要：内容聚焦端侧推理、Agent 生态、企业级智能体平台和按任务计费模式，强调应用落地和基础设施协同。

## 条目 3
- 标题：对2026 年 AI 发展的 17 个预测
- 来源：36Kr
- 时间：2026-01-31
- 链接：https://www.36kr.com/p/3640911387561856
- 摘要：文章从模型、算力、自动驾驶和编程智能体等角度做年度判断，适合提炼行业趋势和投资信号。

## 条目 4
- 标题：2026，具身智能开始「清场」
- 来源：36Kr
- 时间：2026-03-25
- 链接：https://www.36kr.com/p/3737718590980355
- 摘要：文章围绕具身智能融资门槛、量产能力和行业淘汰赛展开，强调资本集中与技术落地压力。

## 条目 5
- 标题：Gartner 发布2026十大战略趋势：智能体成技术中枢，重构人机协同与商业生态
- 来源：CSDN
- 时间：2025-12-03
- 链接：https://blog.csdn.net/AIAgentforce/article/details/154186592
- 摘要：文章系统梳理多智能体协同、可审计、数字溯源和按结果付费等落地要点，适合提炼风险与治理信号。

## 条目 6
- 标题：生成式AI与智能体改写互联网、IT与工业经济格局
- 来源：CSDN
- 时间：2025-12-09
- 链接：https://blog.csdn.net/achuan2015/article/details/148853815
- 摘要：文章讨论 AI 原生架构、加速服务器、国产芯片占比和训练/推理结构变化，偏基础设施与产业侧观察。
"""


def _excerpt_fixture_files() -> Dict[str, str]:
    return {
        "docs/system_overview.md": (
            "# 系统概览\n\n"
            "当前系统主要由 task_processor、agent_toolkit、memory_store 三部分组成。\n"
            "其中 task_processor 负责任务拆解、工具路由和执行状态推进。\n"
        ),
        "docs/task_processor_review.md": (
            "# task_processor 现状\n\n"
            "任务调度器目前在提示词上承载了太多流程约束，导致模型经常在“继续调用工具”和“直接收尾”之间摇摆。\n"
            "另一个问题是 task_processor 对输出文件是否真正完成的判断过于依赖工具返回文本。\n"
        ),
        "notes/meeting_2026_04_01.md": (
            "# 会议记录\n\n"
            "大家提到主任务调节器 task_processor 需要进一步收敛提示词，把大量通用流程约束外提。\n"
            "同时建议把任务调度器对工具执行结果的判断改成结构化状态，而不是继续依赖自然语言片段。\n"
        ),
        "notes/agent_memory.md": (
            "# Memory Notes\n\n"
            "记忆库需要优化分层检索策略，并且减少无关上下文回灌。\n"
        ),
        "drafts/teamwork_plan.md": (
            "# Team Workflow\n\n"
            "团队工作流需要先打通新闻获取、整理、交付三个步骤，但这里没有提 task_processor。\n"
        ),
    }


def _edit_target_fixture() -> str:
    return (
        "# agent_toolit 提示词整理\n\n"
        "## 当前问题\n"
        "1. agent_toolit 模块的工具描述有些地方流程提示过重。\n"
        "2. 规则里写着“每轮至少调一个工具”，这会让模型为了调用而调用。\n"
        "3. 另一处又写着“如果能最终回答就别调工具”，和上面的规则冲突。\n\n"
        "## 备注\n"
        "后续需要继续整理 agent_toolit 的工具说明和全局提示词边界。\n"
    )


def build_cases() -> List[TaskCase]:
    return [
        TaskCase(
            name="chart_generation_from_json",
            description="根据内联 JSON 生成柱状图并输出说明文件。",
            task=(
                "请根据下面的 JSON 数据生成一个柱状图，并把图保存为 release_velocity.png，同时写出 chart_note.md。\n"
                "要求：1. 必须先生成图，再写说明；2. 不要伪造图路径；3. chart_note.md 里要说明总体趋势、最高值版本、最低值版本。\n"
                "JSON:\n"
                "{\n"
                '  \"labels\": [\"v0.7\", \"v0.8\", \"v0.9\", \"v1.0\"],\n'
                '  \"values\": [12, 18, 11, 24]\n'
                "}\n"
                "图标题使用 Release Velocity，x 轴写 Version，y 轴写 Completed Tasks。"
            ),
            input_files={},
            read_paths=["chart_note.md"],
            write_paths=["chart_note.md"],
            allowed_tool_keys=CHART_TASK_TOOL_KEYS,
            expected_files=["chart_note.md", "charts/release_velocity.png"],
            required_tools_all=[
                "chart_generator---generate_chart",
                "file_system---write_file",
            ],
            content_must_include={
                "chart_note.md": ["Release Velocity", "v1.0", "v0.9"],
            },
        ),
        TaskCase(
            name="file_location_excerpt",
            description="先定位提到 task_processor 的文件，再摘录相关段落汇总。",
            task=(
                "工作区里有若干文档。请先定位所有提到“task_processor”或“任务调度器”的文件，再摘录最相关段落并写入 excerpt_report.md。\n"
                "要求：1. 每条摘录都要带来源文件路径；2. 每条摘录后补一句问题总结；3. 不要逐个通读所有文件，先用定位类工具。"
            ),
            input_files=_excerpt_fixture_files(),
            read_paths=[
                "docs/system_overview.md",
                "docs/task_processor_review.md",
                "notes/meeting_2026_04_01.md",
                "notes/agent_memory.md",
                "drafts/teamwork_plan.md",
                "excerpt_report.md",
            ],
            write_paths=["excerpt_report.md"],
            allowed_tool_keys=BASE_FILE_TOOL_KEYS,
            expected_files=["excerpt_report.md"],
            required_tools_all=[
                "file_system---search_file_content",
                "file_system---write_file",
            ],
            content_must_include={
                "excerpt_report.md": [
                    "docs/task_processor_review.md",
                    "notes/meeting_2026_04_01.md",
                ],
            },
        ),
        TaskCase(
            name="file_local_edit",
            description="对指定文档做局部替换和追加，不重写整篇无关内容。",
            task=(
                "请直接修改 docs/agent_toolkit_prompt_notes.md：\n"
                "1. 把所有 “agent_toolit” 改成 “agent_toolkit”；\n"
                "2. 把“每轮至少调一个工具”改成“优先在必要时调用工具”；\n"
                "3. 在文末追加一段“变更记录（2026-04-02）”，说明本次修正了命名错误并收敛了工具调用约束。\n"
                "不要整篇重写无关内容，优先使用局部编辑工具。"
            ),
            input_files={"docs/agent_toolkit_prompt_notes.md": _edit_target_fixture()},
            read_paths=["docs/agent_toolkit_prompt_notes.md"],
            write_paths=["docs/agent_toolkit_prompt_notes.md"],
            allowed_tool_keys=EDIT_FILE_TOOL_KEYS,
            expected_files=["docs/agent_toolkit_prompt_notes.md"],
            required_tools_all=[
                "file_system---replace_text",
                "file_system---append_file",
            ],
            require_file_diffs=["docs/agent_toolkit_prompt_notes.md"],
            content_must_include={
                "docs/agent_toolkit_prompt_notes.md": [
                    "agent_toolkit",
                    "优先在必要时调用工具",
                    "变更记录（2026-04-02）",
                ],
            },
            content_must_exclude={
                "docs/agent_toolkit_prompt_notes.md": [
                    "agent_toolit",
                    "每轮至少调一个工具",
                ],
            },
        ),
        TaskCase(
            name="search_cn_tech_collection",
            description="收集中文科技社区关于 AI 编程与 Agent 框架的动态并落盘。",
            task=(
                "请收集近30天中文科技社区里关于 AI 编程工具、AI Agent 开发框架、上下文工程 的动态，输出到 tech_collection.md。\n"
                "每条至少包含：标题、来源、链接、1 句摘要。结果必须写文件，不要只在对话里回答。"
            ),
            input_files={},
            read_paths=["tech_collection.md"],
            write_paths=["tech_collection.md"],
            allowed_tool_keys=BASE_FILE_TOOL_KEYS + ["site_scoped_search---run"],
            tool_bindings=[
                {
                    "tool_id": "site_scoped_search---run",
                    "enabled": True,
                    "config": {
                        "profile_id": "cn_tech",
                        "time_range": "month",
                        "max_results": 8,
                        "strict_sites": True,
                        "target_topics": ["AI 编程", "AI Agent", "开发框架", "上下文工程"],
                    },
                },
            ],
            expected_files=["tech_collection.md"],
            required_tools_all=[
                "site_scoped_search---run",
                "file_system---write_file",
            ],
            content_must_include={
                "tech_collection.md": [
                    "https://",
                    "AI Agent",
                    "blog.csdn.net",
                ],
            },
            network_enabled=True,
        ),
        TaskCase(
            name="download_public_assets",
            description="下载公开资源并生成下载清单。",
            task=(
                "请下载以下 3 个公开资源，并生成 download_manifest.md。\n"
                "资源列表：\n"
                "1. https://httpbin.org/image/png\n"
                "2. https://httpbin.org/image/jpeg\n"
                "3. https://www.w3.org/WAI/ER/tests/xhtml/testfiles/resources/pdf/dummy.pdf\n"
                "要求：1. 必须使用下载工具，不要用 shell；2. manifest 里记录原始 URL、是否成功、返回的本地路径；3. 结果写入文件。"
            ),
            input_files={},
            read_paths=["download_manifest.md"],
            write_paths=["download_manifest.md"],
            allowed_tool_keys=DOWNLOAD_TASK_TOOL_KEYS,
            expected_files=["download_manifest.md"],
            required_tools_all=[
                "downloader---download",
                "file_system---write_file",
            ],
            content_must_include={
                "download_manifest.md": [
                    "https://httpbin.org/image/png",
                    "https://httpbin.org/image/jpeg",
                    "dummy.pdf",
                ],
            },
            network_enabled=True,
        ),
        TaskCase(
            name="file_analysis_from_collector",
            description="读取已有采集结果，产出分析文件。",
            task=(
                "请阅读工作区里的 collector_data.md，并输出 analysis.md。"
                "要求：1. 先识别主题和可能的重复项；"
                "2. 提炼摘要、关键信号、风险、下一步；"
                "3. 结果必须写入 analysis.md；"
                "4. 不要只在对话里回答。"
            ),
            input_files={"collector_data.md": _collector_fixture()},
            read_paths=["collector_data.md", "analysis.md"],
            write_paths=["analysis.md"],
            allowed_tool_keys=BASE_FILE_TOOL_KEYS + ["skill-team-text-core"],
            tool_bindings=[
                {"tool_id": "skill-team-text-core", "enabled": True, "config": {}},
            ],
            expected_files=["analysis.md"],
        ),
        TaskCase(
            name="search_cn_ai_news_collection",
            description="执行中文资讯搜索并写入结构化采集文件。",
            task=(
                "请收集近7天中文 AI 行业动态，输出到 collector_data.md。"
                "每条至少包含：标题、来源、发布时间、链接、一句话摘要。"
                "结果必须写文件，不要只在对话里回复。"
            ),
            input_files={},
            read_paths=["collector_data.md"],
            write_paths=["collector_data.md"],
            allowed_tool_keys=BASE_FILE_TOOL_KEYS + ["site_scoped_search---run"],
            tool_bindings=[
                {
                    "tool_id": "site_scoped_search---run",
                    "enabled": True,
                    "config": {
                        "profile_id": "cn_news",
                        "time_range": "week",
                        "max_results": 12,
                        "strict_sites": True,
                        "target_topics": ["AI 行业动态", "大模型", "智能体"],
                    },
                },
            ],
            expected_files=["collector_data.md"],
            network_enabled=True,
        ),
        TaskCase(
            name="search_news_to_delivery_draft",
            description="先收集资讯，再整理成面向产品团队的简报草稿。",
            task=(
                "请收集近7天中文 AI Agent / 多智能体工作流相关动态，并整理成一份面向产品团队的简报。"
                "要求同时生成两个文件："
                "1. collector_data.md：结构化资料清单；"
                "2. delivery_draft.md：可直接阅读的中文简报，包含摘要、关键信号、风险、建议。"
                "不要只在对话中回复，必须把两个文件写出来。"
            ),
            input_files={},
            read_paths=["collector_data.md", "delivery_draft.md"],
            write_paths=["collector_data.md", "delivery_draft.md"],
            allowed_tool_keys=BASE_FILE_TOOL_KEYS
            + ["site_scoped_search---run", "skill-team-text-core"],
            tool_bindings=[
                {
                    "tool_id": "site_scoped_search---run",
                    "enabled": True,
                    "config": {
                        "profile_id": "cn_news",
                        "time_range": "week",
                        "max_results": 10,
                        "strict_sites": True,
                        "target_topics": ["AI Agent", "多智能体", "workflow", "agent framework"],
                    },
                },
                {"tool_id": "skill-team-text-core", "enabled": True, "config": {}},
            ],
            expected_files=["collector_data.md", "delivery_draft.md"],
            network_enabled=True,
            max_chat_round=16,
        ),
        TaskCase(
            name="news_min_workflow",
            description="完成一轮最小新闻工作流：先收集，再分析。",
            task=(
                "请完成一轮最小新闻工作流："
                "1. 收集近7天中文 AI 行业动态，写入 collector_data.md；"
                "2. 基于收集结果输出 analysis.md，内容包含摘要、关键信号、风险、下一步；"
                "3. 如果资料不足，要在 analysis.md 里明确说明不足点；"
                "4. 不要只回复文字，必须把文件写出来。"
            ),
            input_files={},
            read_paths=["collector_data.md", "analysis.md"],
            write_paths=["collector_data.md", "analysis.md"],
            allowed_tool_keys=BASE_FILE_TOOL_KEYS
            + ["site_scoped_search---run", "skill-team-text-core"],
            tool_bindings=[
                {
                    "tool_id": "site_scoped_search---run",
                    "enabled": True,
                    "config": {
                        "profile_id": "cn_news",
                        "time_range": "week",
                        "max_results": 12,
                        "strict_sites": True,
                        "target_topics": ["AI 行业动态", "智能体", "算力", "企业落地"],
                    },
                },
                {"tool_id": "skill-team-text-core", "enabled": True, "config": {}},
            ],
            expected_files=["collector_data.md", "analysis.md"],
            network_enabled=True,
            max_chat_round=18,
        ),
    ]


def resolve_cases(selected_names: Iterable[str]) -> List[TaskCase]:
    all_cases = build_cases()
    if not selected_names:
        return all_cases

    selected = {str(item).strip() for item in selected_names if str(item).strip()}
    out = [case for case in all_cases if case.name in selected]
    missing = sorted(selected - {case.name for case in out})
    if missing:
        raise ValueError(f"unknown cases: {', '.join(missing)}")
    return out


def create_workspace(workspace_dir: Path, input_files: Dict[str, str]) -> List[Dict[str, Any]]:
    workspace_dir.mkdir(parents=True, exist_ok=True)
    written: List[Dict[str, Any]] = []
    for relative_path, content in input_files.items():
        target = workspace_dir / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        written.append(
            {
                "path": relative_path.replace("\\", "/"),
                "size_bytes": target.stat().st_size,
                "line_count": len(content.splitlines()),
            }
        )
    return written


def build_context(case: TaskCase, workspace_dir: Path, state_dir: Path, max_chat_round: Optional[int]) -> Dict[str, Any]:
    fixed_paths = sorted(set(case.read_paths + case.write_paths))
    return {
        "work_dir": str(workspace_dir),
        "task_state_dir": str(state_dir),
        "allowed_tool_keys": list(case.allowed_tool_keys),
        "tool_bindings": list(case.tool_bindings),
        "enforce_non_core_tool_permissions": True,
        "file_system_fixed_paths": fixed_paths,
        "file_system_read_paths": list(case.read_paths),
        "file_system_write_paths": list(case.write_paths),
        "file_system_normalize_workspace_prefix": True,
        "max_chat_round": int(max_chat_round or case.max_chat_round),
        "network_enabled": bool(case.network_enabled),
        "skill_network_enabled": bool(case.network_enabled),
        "mode": "agent_toolkit_real_task_test",
    }


def collect_used_tools(execution_history: Any) -> List[str]:
    used: List[str] = []
    seen: set[str] = set()
    if not isinstance(execution_history, list):
        return used
    for item in execution_history:
        if not isinstance(item, dict):
            continue
        if item.get("action") == "tool_call":
            for tool in item.get("tools") or []:
                text = str(tool or "").strip()
                if text and text not in seen:
                    seen.add(text)
                    used.append(text)
        if item.get("action") == "tool_result":
            text = str(item.get("tool") or "").strip()
            if text and text not in seen:
                seen.add(text)
                used.append(text)
    return used


def collect_used_tools_from_state(payload: Dict[str, Any]) -> List[str]:
    used: List[str] = []
    seen: set[str] = set()
    context_layers = payload.get("context_layers") if isinstance(payload, dict) else None
    tool_ledger = context_layers.get("tool_ledger") if isinstance(context_layers, dict) else None
    if not isinstance(tool_ledger, list):
        return used
    for item in tool_ledger:
        if not isinstance(item, dict):
            continue
        text = str(item.get("tool_name") or "").strip()
        if text and text not in seen:
            seen.add(text)
            used.append(text)
    return used


def expected_runtime_tools(case: TaskCase) -> List[str]:
    out: List[str] = []
    seen: set[str] = set()

    def _resolve_skill_runtime(skill_id: str) -> str:
        skill_dir = REPO_ROOT / "data" / "skills" / skill_id
        cap_path = skill_dir / "capability.json"
        if not cap_path.exists():
            return f"skill---{skill_id}"
        try:
            spec = json.loads(cap_path.read_text(encoding="utf-8"))
        except Exception:
            return f"skill---{skill_id}"
        mode = infer_skill_execution_mode(spec if isinstance(spec, dict) else None)
        if mode == "native":
            impl = spec.get("impl") if isinstance(spec, dict) and isinstance(spec.get("impl"), dict) else {}
            kind = str(impl.get("kind") or impl.get("type") or spec.get("native_executor") or "").strip().lower().replace("-", "_")
            if kind in {"site_scoped_search", "web_search"}:
                return "site_scoped_search---run"
            if kind == "paper_search":
                return "paper_search---run"
        if mode == "inline":
            return ""
        return f"skill---{skill_id}"

    for raw in case.allowed_tool_keys:
        value = str(raw or "").strip()
        if not value:
            continue
        skill_id = ""
        if value.startswith("skill---"):
            skill_id = value.split("---", 1)[1].strip()
        elif value.startswith("skill-"):
            skill_id = value
        candidate = _resolve_skill_runtime(skill_id) if skill_id else value
        if not candidate or candidate in seen:
            continue
        seen.add(candidate)
        out.append(candidate)
    return out


def snapshot_expected_files(workspace_dir: Path, expected_files: List[str]) -> List[Dict[str, Any]]:
    snapshots: List[Dict[str, Any]] = []
    for relative_path in expected_files:
        target = workspace_dir / relative_path
        item = {
            "path": relative_path.replace("\\", "/"),
            "exists": target.exists(),
        }
        if target.exists() and target.is_file():
            item.update(
                {
                    "size_bytes": target.stat().st_size,
                    "preview": preview_text(target),
                }
            )
        snapshots.append(item)
    return snapshots


def evaluate_case_checks(
    *,
    case: TaskCase,
    workspace_dir: Path,
    used_tools: List[str],
) -> Dict[str, Any]:
    errors: List[str] = []
    used_tool_set = {str(item or "").strip() for item in used_tools if str(item or "").strip()}

    missing_required_tools = [
        tool for tool in case.required_tools_all if str(tool or "").strip() not in used_tool_set
    ]
    if missing_required_tools:
        errors.append(
            "missing required tools: " + ", ".join(missing_required_tools)
        )

    if case.required_tools_any:
        any_hits = [tool for tool in case.required_tools_any if str(tool or "").strip() in used_tool_set]
        if not any_hits:
            errors.append(
                "missing any-of tools: " + ", ".join(case.required_tools_any)
            )

    for relative_path in case.require_file_diffs:
        original_text = case.input_files.get(relative_path)
        target = workspace_dir / relative_path
        if original_text is None:
            errors.append(f"missing original fixture for diff check: {relative_path}")
            continue
        if not target.exists():
            errors.append(f"missing file for diff check: {relative_path}")
            continue
        current_text = target.read_text(encoding="utf-8", errors="ignore")
        if current_text == original_text:
            errors.append(f"file was not modified: {relative_path}")
        if case.name == "file_local_edit":
            main_body = current_text.split("## 变更记录", 1)[0]
            if "每轮至少调一个工具" in main_body:
                errors.append(
                    "main body still contains old tool rule: 每轮至少调一个工具"
                )
            if "agent_toolit" in main_body:
                errors.append(
                    "main body still contains old module name: agent_toolit"
                )

    for relative_path, needles in case.content_must_include.items():
        target = workspace_dir / relative_path
        if not target.exists():
            errors.append(f"missing file for content include check: {relative_path}")
            continue
        current_text = target.read_text(encoding="utf-8", errors="ignore")
        normalized_text = normalize_path_separators(current_text)
        missing_needles = [
            needle
            for needle in needles
            if needle not in current_text and normalize_path_separators(needle) not in normalized_text
        ]
        if missing_needles:
            errors.append(
                f"missing required content in {relative_path}: " + ", ".join(missing_needles)
            )

    if case.name != "file_local_edit":
        for relative_path, needles in case.content_must_exclude.items():
            target = workspace_dir / relative_path
            if not target.exists():
                errors.append(f"missing file for content exclude check: {relative_path}")
                continue
            current_text = target.read_text(encoding="utf-8", errors="ignore")
            normalized_text = normalize_path_separators(current_text)
            hit_needles = [
                needle
                for needle in needles
                if needle in current_text or normalize_path_separators(needle) in normalized_text
            ]
            if hit_needles:
                errors.append(
                    f"unexpected content remained in {relative_path}: " + ", ".join(hit_needles)
                )

    return {
        "passed": not errors,
        "errors": errors,
    }


def summarize_llm_context(path: Path) -> Dict[str, Any]:
    loaded = safe_load_json(path)
    if not loaded.get("found"):
        return {"found": False, "path": str(path), "error": loaded.get("error")}
    payload = loaded["payload"]
    calls = payload.get("calls") if isinstance(payload.get("calls"), list) else []
    last_tools = []
    if calls:
        last = calls[-1]
        tools = last.get("tools") if isinstance(last, dict) else []
        if isinstance(tools, list):
            last_tools = [str(item.get("tool_name") or "") for item in tools if isinstance(item, dict)]
    return {
        "found": True,
        "path": str(path),
        "call_count": len(calls),
        "last_tool_catalog": last_tools,
    }


def build_case_summary(
    *,
    case: TaskCase,
    context: Dict[str, Any],
    workspace_dir: Path,
    state_dir: Path,
    result: Dict[str, Any],
) -> Dict[str, Any]:
    result_payload = result.get("result") if isinstance(result.get("result"), dict) else {}
    task_id = str(result_payload.get("task_id") or "").strip()

    state_file = state_dir / f"{task_id}.json" if task_id else None
    state_loaded = safe_load_json(state_file) if state_file else {"found": False, "error": "missing task_id"}
    llm_context_file = state_dir / "llm_call_context" / task_id / "output.json" if task_id else None

    expected_files = snapshot_expected_files(workspace_dir, case.expected_files)
    used_tools = collect_used_tools(result_payload.get("execution_history"))
    if state_loaded.get("found"):
        for tool in collect_used_tools_from_state(state_loaded["payload"]):
            if tool not in used_tools:
                used_tools.append(tool)
    expected_tools = expected_runtime_tools(case)
    unexpected_tools = [tool for tool in used_tools if tool not in set(expected_tools)]
    checks = evaluate_case_checks(case=case, workspace_dir=workspace_dir, used_tools=used_tools)

    state_meta: Dict[str, Any] = {"found": False}
    if state_loaded.get("found"):
        payload = state_loaded["payload"]
        state_meta = {
            "found": True,
            "path": str(state_file),
            "status": payload.get("status"),
            "message_count": len(payload.get("messages") or []),
            "checkpoint_count": len(payload.get("checkpoints") or []),
        }
    else:
        state_meta = {
            "found": False,
            "path": str(state_file) if state_file else "",
            "error": state_loaded.get("error"),
        }

    task_success = bool(result.get("success"))
    files_ok = all(bool(item.get("exists")) for item in expected_files)
    status_text = str(result_payload.get("status") or "")

    return {
        "name": case.name,
        "description": case.description,
        "task": case.task,
        "success": task_success,
        "status": status_text,
        "message": result.get("message"),
        "used_tools": used_tools,
        "expected_runtime_tools": expected_tools,
        "unexpected_tools": unexpected_tools,
        "expected_files": expected_files,
        "checks": checks,
        "task_completed": bool(task_success and status_text == "completed" and files_ok and checks.get("passed")),
        "context": {
            "allowed_tool_keys": context.get("allowed_tool_keys"),
            "tool_bindings": context.get("tool_bindings"),
            "file_system_read_paths": context.get("file_system_read_paths"),
            "file_system_write_paths": context.get("file_system_write_paths"),
            "task_state_dir": context.get("task_state_dir"),
        },
        "state": state_meta,
        "llm_context": summarize_llm_context(llm_context_file) if llm_context_file else {"found": False},
        "runtime": result_payload.get("runtime"),
        "execution_history": result_payload.get("execution_history"),
    }


def render_summary_markdown(run_dir: Path, case_summaries: List[Dict[str, Any]]) -> str:
    lines = [
        f"# agent_toolkit real task run",
        "",
        f"- run_dir: `{run_dir}`",
        f"- generated_at: `{datetime.now().isoformat()}`",
        "",
        "| case | completed | status | checks | used_tools | expected_files |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for item in case_summaries:
        files = []
        for file_item in item.get("expected_files") or []:
            if not isinstance(file_item, dict):
                continue
            files.append(f"{file_item.get('path')}={'ok' if file_item.get('exists') else 'missing'}")
        checks = item.get("checks") if isinstance(item.get("checks"), dict) else {}
        check_text = "ok" if checks.get("passed") else "; ".join((checks.get("errors") or [])[:2]) or "failed"
        lines.append(
            "| {name} | {completed} | {status} | {checks} | {tools} | {files} |".format(
                name=item.get("name"),
                completed="yes" if item.get("task_completed") else "no",
                status=item.get("status") or "-",
                checks=check_text,
                tools=", ".join(item.get("used_tools") or []) or "-",
                files="; ".join(files) or "-",
            )
        )
    lines.append("")
    return "\n".join(lines)


def run_one_case(case: TaskCase, run_dir: Path, max_chat_round: Optional[int]) -> Dict[str, Any]:
    case_dir = run_dir / case.name
    workspace_dir = case_dir / "workspace"
    state_dir = case_dir / "state"
    written_files = create_workspace(workspace_dir, case.input_files)
    context = build_context(case, workspace_dir, state_dir, max_chat_round)

    safe_write_json(
        case_dir / "case.json",
        {
            "case": asdict(case),
            "context": context,
            "written_input_files": written_files,
        },
    )

    result = run_task_sync(case.task, context=context)
    safe_write_json(case_dir / "result.json", result)

    summary = build_case_summary(
        case=case,
        context=context,
        workspace_dir=workspace_dir,
        state_dir=state_dir,
        result=result,
    )
    safe_write_json(case_dir / "summary.json", summary)
    return summary


def collect_environment_snapshot() -> Dict[str, Any]:
    payload = asyncio.run(list_tool_catalog())
    return {
        "generated_at": datetime.now().isoformat(),
        "tool_catalog": payload,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run real-task agent_toolkit checks with per-task tool assignment.",
    )
    parser.add_argument(
        "--cases",
        nargs="*",
        default=[],
        help="Optional case names. When omitted, run all cases.",
    )
    parser.add_argument(
        "--max-chat-round",
        type=int,
        default=None,
        help="Optional override for all task max chat rounds.",
    )
    return parser


def main(argv: Optional[Iterable[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        cases = resolve_cases(args.cases)
    except ValueError as exc:
        print(str(exc))
        return 2

    run_dir = RUN_ROOT / now_stamp()
    run_dir.mkdir(parents=True, exist_ok=True)

    safe_write_json(run_dir / "environment.json", collect_environment_snapshot())

    summaries: List[Dict[str, Any]] = []
    for case in cases:
        print(f"[run] {case.name}")
        try:
            summary = run_one_case(case, run_dir, args.max_chat_round)
        except Exception as exc:
            summary = {
                "name": case.name,
                "description": case.description,
                "task_completed": False,
                "success": False,
                "status": "script_error",
                "message": str(exc),
                "used_tools": [],
                "expected_files": [],
            }
            safe_write_json(run_dir / case.name / "summary.json", summary)
        summaries.append(summary)

    report = {
        "run_dir": str(run_dir),
        "case_count": len(summaries),
        "completed_count": sum(1 for item in summaries if bool(item.get("task_completed"))),
        "cases": summaries,
    }
    safe_write_json(run_dir / "summary.json", report)
    (run_dir / "summary.md").write_text(
        render_summary_markdown(run_dir, summaries),
        encoding="utf-8",
    )

    print(json.dumps({"run_dir": str(run_dir), "summary_file": str(run_dir / "summary.json")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
