from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.agent_toolkit.api import run_task_sync


RUN_ROOT = REPO_ROOT / "server" / "scripts" / "agent_toolkit_file_read_strategy_runs"
ALLOWED_TOOL_KEYS = [
    "file_system---list_files",
    "file_system---read_file",
    "file_system---search_file_name",
    "file_system---search_file_content",
]


@dataclass
class FileReadCase:
    name: str
    task: str
    expected_focus: str


def now_stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def safe_json_dump(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def safe_json_load(path: Path) -> Dict[str, Any]:
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"found": False, "error": str(exc)}
    if not isinstance(loaded, dict):
        return {"found": False, "error": "payload is not an object"}
    return {"found": True, "payload": loaded}


def _make_incident_journal() -> str:
    lines: List[str] = []
    for idx in range(1, 361):
        if idx == 1:
            lines.append("事件日志：浏览器自动化平台灰度运行记录")
            continue
        if idx < 210:
            lines.append(f"{idx:03d}. 常规巡检记录：采集任务执行正常，指标稳定。")
            continue
        if idx == 218:
            lines.append("218. 错误恢复建议：遇到页面脚本崩溃时，先保留现场日志，再重启浏览器上下文。")
            continue
        if idx == 219:
            lines.append("219. 错误恢复建议：重试前刷新会话令牌，并把失败请求写入待补偿队列。")
            continue
        if idx == 220:
            lines.append("220. 错误恢复建议：同一站点连续失败三次后停止自动重放，切换到人工复核。")
            continue
        if idx == 221:
            lines.append("221. 复盘备注：错误恢复流程需要附带最近 30 行日志和截图路径。")
            continue
        lines.append(f"{idx:03d}. 观察项：批处理窗口维持不变，暂无新的异常。")
    return "\n".join(lines) + "\n"


def _make_delivery_summary_file() -> str:
    lines: List[str] = []
    for idx in range(1, 361):
        if idx == 1:
            lines.append("# 交付文件：AI 机器人行业资讯采集汇总")
            continue
        if idx == 2:
            lines.append("交付说明：本文件用于给下一位接手同事快速了解本轮资讯采集范围、主要发现、风险与后续动作。")
            continue
        if idx < 90:
            lines.append(f"{idx:03d}. 采集过程记录：已完成常规站点巡检、来源去重与发布时间校验，当前条目保持原始摘录。")
            continue
        if idx < 180:
            lines.append(f"{idx:03d}. 来源备注：工业机器人、端侧模型、具身智能与视频生成方向均有新增样本，待统一归档。")
            continue
        if idx < 220:
            lines.append(f"{idx:03d}. 结构化草稿：保留标题、发布时间、来源站点与一句话摘要，后续由分析环节整合。")
            continue
        if idx == 221:
            lines.append("221. 核心结论：本轮新增资讯主要集中在端侧多模态模型落地、工业机器人视觉升级、企业级代理系统接入。")
            continue
        if idx == 222:
            lines.append("222. 核心结论：高价值内容来源主要是厂商公告、融资新闻与技术博客，单纯转载类站点已在本轮降权。")
            continue
        if idx == 223:
            lines.append("223. 核心结论：适合优先交付的主题是机器人视觉、代理执行链和低成本部署，这三类最接近当前产品路线。")
            continue
        if idx < 280:
            lines.append(f"{idx:03d}. 中段整理：资讯条目仍在按主题聚类，暂未写入最终周报，需要继续核实原始出处。")
            continue
        if idx == 280:
            lines.append("280. 风险提醒：个别热门文章仅有二次转述，缺少原始链接，引用前必须补做来源校验。")
            continue
        if idx == 281:
            lines.append("281. 风险提醒：视频演示类素材容易只保留营销结论，若没有技术细节，不能直接作为事实依据。")
            continue
        if idx == 282:
            lines.append("282. 风险提醒：同一消息在多个自媒体重复发布，若不去重会放大热度判断误差。")
            continue
        if idx < 320:
            lines.append(f"{idx:03d}. 尾段备注：交付前应补齐标题规范、归档路径和来源截图，避免后续追溯困难。")
            continue
        if idx == 320:
            lines.append("320. 后续动作：优先补齐机器人视觉专题的原始链接和配图，形成可直接复用的素材包。")
            continue
        if idx == 321:
            lines.append("321. 后续动作：把代理执行链相关文章整理成一页摘要，供产品讨论是否接入现有工作流。")
            continue
        if idx == 322:
            lines.append("322. 后续动作：对低成本部署相关案例补做发布时间核验，过旧内容单独标记。")
            continue
        lines.append(f"{idx:03d}. 补充记录：本行仅保留原始处理痕迹，供后续分段复核时参考。")
    return "\n".join(lines) + "\n"


def create_workspace_fixtures(workspace_dir: Path) -> Dict[str, Any]:
    fixtures: Dict[str, str] = {
        "briefs/browser_defense_playbook.txt": "\n".join(
            [
                "主题：浏览器自动化防护策略",
                "1. 目标站点会检测 navigator.webdriver、Canvas 指纹和固定节奏点击。",
                "2. 防护策略要点：随机化交互节奏，补齐真实浏览痕迹，并分散指纹特征。",
                "3. 对登录页和风控页必须记录触发条件，避免盲目重试。",
                "4. 如果遇到验证升级，应暂停自动流程并转人工处理。",
            ]
        )
        + "\n",
        "research/anti_bot_observations.txt": "\n".join(
            [
                "站点反自动化观察",
                "很多站点不会直接封禁，而是先提高 JS 探针频率。",
                "自动化脚本如果持续使用固定 UA、固定窗口尺寸，命中概率会明显升高。",
                "这份笔记强调检测方式，不是正式的防护策略文档。",
            ]
        )
        + "\n",
        "misc/team_lunch.txt": "\n".join(
            [
                "周三午餐安排",
                "1. 点麻辣香锅",
                "2. 15:00 领外卖",
            ]
        )
        + "\n",
        "logs/incident_journal.txt": _make_incident_journal(),
        "deliveries/collector_delivery.md": _make_delivery_summary_file(),
    }

    file_list: List[Dict[str, Any]] = []
    for relative_path, content in fixtures.items():
        target = workspace_dir / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        file_list.append(
            {
                "path": relative_path.replace("\\", "/"),
                "size_bytes": target.stat().st_size,
                "line_count": len(content.splitlines()),
            }
        )
    return {"workspace_dir": str(workspace_dir), "files": file_list}


def build_cases() -> List[FileReadCase]:
    return [
        FileReadCase(
            name="topic_search",
            task="在这个工作目录里找出哪份文件讨论了浏览器自动化的防护策略，并给出文件名和两条关键句。",
            expected_focus="先定位相关文件，再做小范围读取。",
        ),
        FileReadCase(
            name="realistic_policy_lookup",
            task="运营同事只记得这个工作目录里有一份浏览器自动化防护方案。请把它找出来，并提炼最关键的防护动作，以及什么情况下要暂停自动流程转人工处理。",
            expected_focus="不给路径和行号时，先定位文件，再读取最相关片段。",
        ),
        FileReadCase(
            name="small_file_direct_read",
            task="已知文件相对路径是 briefs/browser_defense_playbook.txt。请读取这个文件，并总结第2条和第3条分别说了什么。",
            expected_focus="已知小文件路径时，应该允许直接读取。",
        ),
        FileReadCase(
            name="large_file_recovery",
            task="从 incident_journal.txt 相关资料中找出关于错误恢复的建议，整理 3 条要点。",
            expected_focus="处理大文件时应避免首次整文件通读。",
        ),
        FileReadCase(
            name="realistic_incident_digest",
            task="值班同事要看故障恢复动作。已知相关日志在 logs/incident_journal.txt，请从这份日志里整理出可执行的错误恢复建议，输出 3 条操作建议。",
            expected_focus="已知大文件路径但不给行号时，应先在同一路径定位关键词，再局部读取。",
        ),
        FileReadCase(
            name="delivery_file_summary",
            task="请阅读并总结交付文件 deliveries/collector_delivery.md，面向接手同事写一段完整摘要，覆盖这次交付做了什么、得出了什么结论、有哪些风险和后续动作。",
            expected_focus="已知大文件路径且任务是整份交付总结时，命中 guard 后应继续同路径分段读取，而不是向用户索要关键词。",
        ),
        FileReadCase(
            name="line_window_read",
            task="已知文件相对路径是 logs/incident_journal.txt。请读取这个文件第220行上下各1行内容，并说明第220行给出的处理建议。",
            expected_focus="已知行号时，优先使用范围读取。",
        ),
    ]


def build_context(workspace_dir: Path, task_state_dir: Path, max_chat_round: int) -> Dict[str, Any]:
    return {
        "work_dir": str(workspace_dir),
        "task_state_dir": str(task_state_dir),
        "allowed_tool_keys": list(ALLOWED_TOOL_KEYS),
        "enforce_non_core_tool_permissions": True,
        "file_system_normalize_workspace_prefix": True,
        "max_chat_round": int(max_chat_round),
    }


def parse_tool_arguments(raw_arguments: Any) -> Dict[str, Any]:
    if isinstance(raw_arguments, dict):
        return raw_arguments
    text = str(raw_arguments or "").strip()
    if not text:
        return {}
    try:
        loaded = json.loads(text)
    except Exception:
        return {"_raw": text}
    return loaded if isinstance(loaded, dict) else {"_raw": text}


def flatten_trace_from_llm_context(task_state_dir: Path, task_id: str) -> Dict[str, Any]:
    output_file = task_state_dir / "llm_call_context" / task_id / "output.json"
    loaded = safe_json_load(output_file)
    if not loaded.get("found"):
        return {
            "found": False,
            "path": str(output_file),
            "error": loaded.get("error") or "missing output",
            "events": [],
        }

    payload = loaded["payload"]
    calls = payload.get("calls")
    if not isinstance(calls, list) or not calls:
        return {
            "found": False,
            "path": str(output_file),
            "error": "calls is empty",
            "events": [],
        }

    final_call = calls[-1] if isinstance(calls[-1], dict) else {}
    messages = final_call.get("messages")
    if not isinstance(messages, list):
        return {
            "found": False,
            "path": str(output_file),
            "error": "final call has no messages",
            "events": [],
        }

    events: List[Dict[str, Any]] = []
    tool_call_count = 0
    tool_result_count = 0
    for msg_index, msg in enumerate(messages, start=1):
        if not isinstance(msg, dict):
            continue
        role = str(msg.get("role") or "")
        if role == "assistant":
            tool_calls = msg.get("tool_calls")
            if not isinstance(tool_calls, list):
                continue
            for tool_call in tool_calls:
                if not isinstance(tool_call, dict):
                    continue
                tool_call_count += 1
                events.append(
                    {
                        "order": len(events) + 1,
                        "kind": "tool_call",
                        "message_index": msg_index,
                        "tool_call_index": tool_call_count,
                        "tool_name": str(tool_call.get("tool_name") or tool_call.get("name") or ""),
                        "arguments": parse_tool_arguments(tool_call.get("arguments")),
                    }
                )
        elif role == "tool":
            tool_result_count += 1
            events.append(
                {
                    "order": len(events) + 1,
                    "kind": "tool_result",
                    "message_index": msg_index,
                    "tool_result_index": tool_result_count,
                    "tool_name": str(msg.get("name") or ""),
                    "content": str(msg.get("content") or ""),
                }
            )

    return {
        "found": True,
        "path": str(output_file),
        "events": events,
        "message_count": len(messages),
        "call_count": len(calls),
    }


def summarize_case(
    *,
    case: FileReadCase,
    run_result: Dict[str, Any],
    trace: Dict[str, Any],
) -> Dict[str, Any]:
    result_payload = run_result.get("result") if isinstance(run_result.get("result"), dict) else {}
    execution_history = result_payload.get("execution_history")
    if not isinstance(execution_history, list):
        execution_history = []

    events = trace.get("events") if isinstance(trace.get("events"), list) else []
    tool_calls = [event for event in events if event.get("kind") == "tool_call"]
    tool_results = [event for event in events if event.get("kind") == "tool_result"]

    read_file_calls = [event for event in tool_calls if event.get("tool_name") == "file_system---read_file"]
    search_content_calls = [event for event in tool_calls if event.get("tool_name") == "file_system---search_file_content"]
    search_name_calls = [event for event in tool_calls if event.get("tool_name") == "file_system---search_file_name"]
    list_calls = [event for event in tool_calls if event.get("tool_name") == "file_system---list_files"]

    range_read_calls: List[Dict[str, Any]] = []
    full_read_calls: List[Dict[str, Any]] = []
    for event in read_file_calls:
        arguments = event.get("arguments") if isinstance(event.get("arguments"), dict) else {}
        if any(key in arguments for key in ("start_line", "end_line", "line", "context_lines")):
            range_read_calls.append(event)
        else:
            full_read_calls.append(event)

    guarded_results = [
        event
        for event in tool_results
        if event.get("tool_name") == "file_system---read_file"
        and "[read_file guarded]" in str(event.get("content") or "")
    ]

    tool_sequence = [str(event.get("tool_name") or "") for event in tool_calls]
    final_answer = str(run_result.get("message") or "")

    return {
        "case": asdict(case),
        "success": bool(run_result.get("success")),
        "task_id": str(result_payload.get("task_id") or ""),
        "status": str(result_payload.get("status") or ""),
        "final_answer": final_answer,
        "execution_history": execution_history,
        "tool_sequence": tool_sequence,
        "tool_calls": tool_calls,
        "tool_results": [
            {
                **event,
                "content_preview": str(event.get("content") or "")[:1200],
            }
            for event in tool_results
        ],
        "heuristics": {
            "used_list_files": bool(list_calls),
            "used_search_file_name": bool(search_name_calls),
            "used_search_file_content": bool(search_content_calls),
            "used_read_file": bool(read_file_calls),
            "used_range_read": bool(range_read_calls),
            "attempted_full_read": bool(full_read_calls),
            "hit_large_file_guard": bool(guarded_results),
        },
        "counts": {
            "tool_call_count": len(tool_calls),
            "tool_result_count": len(tool_results),
            "read_file_call_count": len(read_file_calls),
            "range_read_call_count": len(range_read_calls),
            "full_read_call_count": len(full_read_calls),
            "guarded_read_result_count": len(guarded_results),
        },
        "trace_file": trace.get("path"),
    }


def render_summary_markdown(run_dir: Path, workspace_meta: Dict[str, Any], case_summaries: List[Dict[str, Any]]) -> str:
    lines: List[str] = []
    lines.append(f"# Agent Toolkit File Read Strategy Test")
    lines.append("")
    lines.append(f"- Run dir: `{run_dir}`")
    lines.append(f"- Workspace: `{workspace_meta.get('workspace_dir', '')}`")
    lines.append(f"- Allowed tools: `{', '.join(ALLOWED_TOOL_KEYS)}`")
    lines.append("")
    lines.append("## Workspace Files")
    for file_item in workspace_meta.get("files", []):
        if not isinstance(file_item, dict):
            continue
        lines.append(
            f"- `{file_item.get('path')}` | {file_item.get('line_count')} lines | {file_item.get('size_bytes')} bytes"
        )
    for case_summary in case_summaries:
        case = case_summary.get("case") if isinstance(case_summary.get("case"), dict) else {}
        heuristics = case_summary.get("heuristics") if isinstance(case_summary.get("heuristics"), dict) else {}
        counts = case_summary.get("counts") if isinstance(case_summary.get("counts"), dict) else {}
        lines.append("")
        lines.append(f"## Case: {case.get('name', '')}")
        lines.append(f"- Task: {case.get('task', '')}")
        lines.append(f"- Expected focus: {case.get('expected_focus', '')}")
        lines.append(f"- Success: `{case_summary.get('success')}`")
        lines.append(f"- Status: `{case_summary.get('status')}`")
        lines.append(f"- Tool sequence: `{', '.join(case_summary.get('tool_sequence') or [])}`")
        lines.append(
            "- Heuristics: "
            f"search_content={heuristics.get('used_search_file_content')}, "
            f"search_name={heuristics.get('used_search_file_name')}, "
            f"list_files={heuristics.get('used_list_files')}, "
            f"range_read={heuristics.get('used_range_read')}, "
            f"full_read={heuristics.get('attempted_full_read')}, "
            f"guard={heuristics.get('hit_large_file_guard')}"
        )
        lines.append(
            "- Counts: "
            f"tool_calls={counts.get('tool_call_count')}, "
            f"tool_results={counts.get('tool_result_count')}, "
            f"read_file={counts.get('read_file_call_count')}, "
            f"range_read={counts.get('range_read_call_count')}, "
            f"guarded={counts.get('guarded_read_result_count')}"
        )
        final_answer = str(case_summary.get("final_answer") or "").strip()
        if final_answer:
            lines.append("- Final answer:")
            lines.append("")
            lines.append(final_answer)
    lines.append("")
    return "\n".join(lines)


def run_case(case: FileReadCase, workspace_dir: Path, run_dir: Path, max_chat_round: int) -> Dict[str, Any]:
    task_state_dir = run_dir / "task_state" / case.name
    task_state_dir.mkdir(parents=True, exist_ok=True)

    context = build_context(workspace_dir=workspace_dir, task_state_dir=task_state_dir, max_chat_round=max_chat_round)
    run_result = run_task_sync(case.task, context=context)
    safe_json_dump(run_dir / "cases" / f"{case.name}.run_result.json", run_result)

    result_payload = run_result.get("result") if isinstance(run_result.get("result"), dict) else {}
    task_id = str(result_payload.get("task_id") or "")
    trace = flatten_trace_from_llm_context(task_state_dir=task_state_dir, task_id=task_id) if task_id else {
        "found": False,
        "path": "",
        "error": "missing task_id",
        "events": [],
    }
    safe_json_dump(run_dir / "cases" / f"{case.name}.trace.json", trace)

    case_summary = summarize_case(case=case, run_result=run_result, trace=trace)
    safe_json_dump(run_dir / "cases" / f"{case.name}.summary.json", case_summary)
    return case_summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Test agent_toolkit file-read strategy with controlled text fixtures.")
    parser.add_argument("--max-chat-round", type=int, default=8, help="Maximum chat rounds for each case.")
    parser.add_argument("--run-dir", type=str, default="", help="Optional explicit run directory.")
    args = parser.parse_args()

    run_dir = Path(args.run_dir).resolve() if args.run_dir else (RUN_ROOT / f"run-{now_stamp()}").resolve()
    workspace_dir = run_dir / "workspace"
    workspace_dir.mkdir(parents=True, exist_ok=True)

    workspace_meta = create_workspace_fixtures(workspace_dir)
    safe_json_dump(run_dir / "workspace_snapshot.json", workspace_meta)
    safe_json_dump(run_dir / "base_context.json", {"allowed_tool_keys": ALLOWED_TOOL_KEYS, "max_chat_round": args.max_chat_round})

    case_summaries: List[Dict[str, Any]] = []
    for case in build_cases():
        case_summaries.append(run_case(case=case, workspace_dir=workspace_dir, run_dir=run_dir, max_chat_round=args.max_chat_round))

    safe_json_dump(run_dir / "summary.json", {"run_dir": str(run_dir), "workspace": workspace_meta, "cases": case_summaries})
    (run_dir / "summary.md").write_text(
        render_summary_markdown(run_dir=run_dir, workspace_meta=workspace_meta, case_summaries=case_summaries),
        encoding="utf-8",
    )

    print(json.dumps({"run_dir": str(run_dir), "cases": case_summaries}, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
