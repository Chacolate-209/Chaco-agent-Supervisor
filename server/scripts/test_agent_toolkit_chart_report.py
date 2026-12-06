from __future__ import annotations

import json
import os
import re
import shutil
import sys
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.agent_toolkit.api import run_task_sync


SCENARIO_SOURCE = REPO_ROOT / "current" / "mc" / "agent_toolkit图表测试场景.md"


def now_stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def safe_json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2, default=str)


def extract_json_object(text: Any) -> Optional[Dict[str, Any]]:
    raw = str(text or "").strip()
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def parse_markdown_table(content: str) -> List[Tuple[str, float]]:
    rows: List[Tuple[str, float]] = []
    for line in str(content or "").splitlines():
        stripped = line.strip()
        if not stripped.startswith("|") or stripped.count("|") < 3:
            continue
        if re.fullmatch(r"\|\s*[-: ]+\|\s*[-: ]+\|", stripped):
            continue
        cells = [part.strip() for part in stripped.strip("|").split("|")]
        if len(cells) != 2:
            continue
        left, right = cells
        if left == "模块" and right == "数值":
            continue
        try:
            value = float(right)
        except Exception:
            continue
        rows.append((left, value))
    return rows


def message_to_dict(message: Any) -> Dict[str, Any]:
    if isinstance(message, dict):
        return dict(message)
    return {
        "role": str(getattr(message, "role", "") or ""),
        "name": str(getattr(message, "name", "") or ""),
        "content": str(getattr(message, "content", "") or ""),
        "tool_calls": getattr(message, "tool_calls", None),
    }


def extract_read_file_content(messages: Sequence[Dict[str, Any]]) -> str:
    for raw_msg in reversed(list(messages or [])):
        msg = message_to_dict(raw_msg)
        if str(msg.get("role") or "") != "tool":
            continue
        if str(msg.get("name") or "") != "file_system---read_file":
            continue
        content = str(msg.get("content") or "")
        if not content.startswith("[file] "):
            continue
        if "File unchanged since last read." in content or "Skipped repeated tool call:" in content:
            continue
        parts = content.split("\n", 1)
        if len(parts) != 2:
            continue
        return str(parts[1] or "")
    return ""


def extract_chart_output_path(messages: Sequence[Dict[str, Any]]) -> str:
    for raw_msg in reversed(list(messages or [])):
        msg = message_to_dict(raw_msg)
        if str(msg.get("role") or "") != "tool":
            continue
        if str(msg.get("name") or "") != "chart_generator---generate_chart":
            continue
        content = str(msg.get("content") or "").strip()
        payload = extract_json_object(content)
        if not isinstance(payload, dict):
            lines = [line.strip() for line in content.splitlines() if line.strip()]
            for line in reversed(lines):
                lowered = line.lower()
                if lowered.endswith((".png", ".svg", ".pdf")):
                    return line
            continue
        return str(payload.get("output_path") or "").strip()
    return ""


def build_report_markdown(
    *,
    rows: Sequence[Tuple[str, float]],
    chart_path: str,
    report_path: Path,
) -> str:
    chart_abs = Path(chart_path).resolve()
    try:
        chart_rel = os.path.relpath(chart_abs, report_path.parent.resolve()).replace("\\", "/")
    except Exception:
        chart_rel = chart_abs.as_posix()

    table_lines = [
        "| 模块 | 数值 |",
        "| --- | ---: |",
    ]
    for label, value in rows:
        display = int(value) if float(value).is_integer() else value
        table_lines.append(f"| {label} | {display} |")

    return "\n".join(
        [
            "# 展示模块图表测试结果",
            "",
            "本文件由 `agent_toolkit` 测试链路自动写出，用于验证 Markdown 场景输入、图表生成和文件保存是否正常。",
            "",
            "## 原始数据表",
            "",
            *table_lines,
            "",
            "## 图表信息",
            "",
            f"- 相对路径: `{chart_rel}`",
            f"- 绝对路径: `{chart_abs.as_posix()}`",
            "",
            "## 说明",
            "",
            "当前测试采用柱状图，用于展示桌面端演示数据中各模块的数量级分布。",
            "",
            f"![展示模块概览]({chart_rel})",
            "",
        ]
    )


class ChartReadWriteLLM:
    def __init__(
        self,
        *,
        input_path: str,
        report_path: str,
        report_abs_path: str,
        chart_name: str,
    ) -> None:
        self.input_path = str(input_path)
        self.report_path = str(report_path)
        self.report_abs_path = str(report_abs_path)
        self.chart_name = str(chart_name)

    def generate(
        self,
        messages: Any,
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        tool_list = list(tools or [])
        message_list = [message_to_dict(item) for item in list(messages or [])]

        if not tool_list:
            return {
                "role": "assistant",
                "content": '{"estimated_steps": 3, "reason": "read markdown, generate chart, write report"}',
                "tool_calls": [],
            }

        used_tools = {
            str(msg.get("name") or "").strip()
            for msg in message_list
            if str(msg.get("role") or "") == "tool"
        }

        if "file_system---read_file" not in used_tools:
            return {
                "role": "assistant",
                "content": "先读取场景 markdown。",
                "tool_calls": [
                    {
                        "id": "chart_read_1",
                        "type": "function",
                        "function": {
                            "name": "file_system---read_file",
                            "arguments": json.dumps({"path": self.input_path}, ensure_ascii=False),
                        },
                    }
                ],
            }

        table_content = extract_read_file_content(message_list)
        rows = parse_markdown_table(table_content)
        if not rows:
            return {
                "role": "assistant",
                "content": "场景文件里的表格没有解析出来，测试失败。",
                "tool_calls": [],
            }

        if "chart_generator---generate_chart" not in used_tools:
            labels = [item[0] for item in rows]
            values = [item[1] for item in rows]
            return {
                "role": "assistant",
                "content": "根据表格数据生成柱状图。",
                "tool_calls": [
                    {
                        "id": "chart_gen_1",
                        "type": "function",
                        "function": {
                            "name": "chart_generator---generate_chart",
                            "arguments": json.dumps(
                                {
                                    "chart_type": "bar",
                                    "data": {
                                        "labels": labels,
                                        "values": values,
                                        "series_name": "展示数据",
                                    },
                                    "title": "项目展示模块数据概览",
                                    "x_label": "模块",
                                    "y_label": "数量",
                                    "output_name": self.chart_name,
                                },
                                ensure_ascii=False,
                            ),
                        },
                    }
                ],
            }

        if "file_system---write_file" not in used_tools:
            chart_path = extract_chart_output_path(message_list)
            report_content = build_report_markdown(
                rows=rows,
                chart_path=chart_path,
                report_path=Path(self.report_abs_path),
            )
            return {
                "role": "assistant",
                "content": "写出图表说明文件。",
                "tool_calls": [
                    {
                        "id": "chart_write_1",
                        "type": "function",
                        "function": {
                            "name": "file_system---write_file",
                            "arguments": json.dumps(
                                {
                                    "path": self.report_path,
                                    "content": report_content,
                                },
                                ensure_ascii=False,
                            ),
                        },
                    }
                ],
            }

        return {
            "role": "assistant",
            "content": "图表测试链路已完成：已读取场景文件、生成柱状图并写出 Markdown 报告。",
            "tool_calls": [],
        }


def main() -> int:
    run_root = REPO_ROOT / "server" / "scripts" / "generated" / "agent_toolkit_chart_test_runs" / now_stamp()
    workspace_dir = run_root / "workspace"
    inputs_dir = workspace_dir / "inputs"
    reports_dir = workspace_dir / "reports"
    task_state_dir = run_root / "task_state"

    inputs_dir.mkdir(parents=True, exist_ok=True)
    reports_dir.mkdir(parents=True, exist_ok=True)
    task_state_dir.mkdir(parents=True, exist_ok=True)

    scenario_target = inputs_dir / "showcase_chart_request.md"
    shutil.copy2(SCENARIO_SOURCE, scenario_target)

    chart_name = "showcase_module_overview.png"
    report_rel_path = "reports/showcase_module_overview.md"
    report_abs_path = workspace_dir / report_rel_path

    llm = ChartReadWriteLLM(
        input_path="inputs/showcase_chart_request.md",
        report_path=report_rel_path,
        report_abs_path=str(report_abs_path),
        chart_name=chart_name,
    )

    context = {
        "work_dir": str(workspace_dir),
        "task_state_dir": str(task_state_dir),
        "allowed_tool_keys": [
            "file_system---read_file",
            "file_system---write_file",
            "chart_generator---generate_chart",
        ],
        "enforce_non_core_tool_permissions": True,
        "file_system_read_paths": ["inputs/showcase_chart_request.md"],
        "file_system_write_paths": [report_rel_path],
        "max_chat_round": 6,
    }

    run_result: Dict[str, Any]
    error_text = ""
    try:
        run_result = run_task_sync(
            task=(
                "请读取输入 markdown 中的展示数据，生成一张柱状图，并写出一份带原始表格和图表路径的 markdown 报告。"
            ),
            context=context,
            llm=llm,
        )
    except Exception:
        run_result = {
            "success": False,
            "message": "run_task_sync exception",
            "source": "agent_toolkit",
            "result": {},
        }
        error_text = traceback.format_exc()

    chart_path = workspace_dir / "charts" / chart_name
    report_exists = report_abs_path.exists()
    chart_exists = chart_path.exists()

    summary = {
        "ok": bool(run_result.get("success")) and report_exists and chart_exists,
        "scenario_source": str(SCENARIO_SOURCE),
        "scenario_target": str(scenario_target),
        "workspace_dir": str(workspace_dir),
        "task_state_dir": str(task_state_dir),
        "report_path": str(report_abs_path),
        "chart_path": str(chart_path),
        "report_exists": report_exists,
        "chart_exists": chart_exists,
        "chart_size_bytes": chart_path.stat().st_size if chart_exists else 0,
        "report_size_bytes": report_abs_path.stat().st_size if report_exists else 0,
        "run_result": run_result,
        "exception_traceback": error_text,
    }

    (run_root / "summary.json").write_text(safe_json_dumps(summary), encoding="utf-8")
    print(str(run_root))
    print(safe_json_dumps(summary))
    return 0 if summary["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
