"""
Periodic report generation based on structured time-event materials.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
from typing import Any, Dict

from server.app.core_tool.core.chat_llm import Chat_llm
from server.app.core_tool.core.global_params import DATA_PATH
from server.app.core_tool.core.report_material_collector import (
    collect_time_event_materials,
    render_time_event_materials,
)
from server.app.prompt.main_prompt import main

REPORTS_DIR = os.path.join(DATA_PATH, "periodic_reports")
os.makedirs(REPORTS_DIR, exist_ok=True)

WEEKLY_PROMPT = """
<任务>
你会收到上一自然周的时间事件材料包，材料来自账目、日程、项目和逐日时间事件总览。

要求：
1. 只根据材料包生成周报，禁止引用日报摘要，禁止臆造不存在的数据。
2. 明确写出统计区间。
3. 分别总结：
   - 本周账目概览：收入、支出、净额、主要消费类别、按天波动。
   - 本周日程执行：完成/取消/过期/待处理，指出执行节奏问题。
   - 本周项目进展：结合项目材料说明进行中的项目、任务数变化与最近更新；没有项目就写“暂无数据”。
   - 本周时间事件回顾：基于逐日时间事件总览，整理 3-5 条关键变化。
4. 最后给出 2-4 条下周建议，必须具体、可执行。
5. 对没有数据的部分，明确写“暂无数据”，不要硬编。

输出要求：
- 使用清晰标题分段。
- 语言自然，但以事实为主。
"""

MONTHLY_PROMPT = """
<任务>
你会收到上一自然月的时间事件材料包，材料来自账目、日程、项目和逐日时间事件总览。

要求：
1. 只根据材料包生成月报，禁止引用日报摘要，禁止臆造不存在的数据。
2. 明确写出统计区间。
3. 分别总结：
   - 本月账目总览：收入、支出、净额、主要消费类别、阶段变化。
   - 本月日程执行：完成/取消/过期/待处理情况，识别执行节奏和问题。
   - 本月项目进展：结合项目材料说明进行中的项目、任务数变化与最近更新；没有项目就写“暂无数据”。
   - 本月关键时间事件复盘：基于逐日时间事件总览提炼 4-6 条重要变化。
4. 最后给出 3-5 条下月建议，必须具体、可执行。
5. 对没有数据的部分，明确写“暂无数据”，不要硬编。

输出要求：
- 使用清晰标题分段。
- 语言自然，但以事实为主。
"""


def _report_file_path(report_type: str) -> str:
    return os.path.join(REPORTS_DIR, f"{report_type}_reports.json")


def _build_report_payload(
    *,
    report_type: str,
    start_date: str,
    end_date: str,
    content: str,
    materials: Dict[str, Any],
) -> Dict[str, Any]:
    report_date = datetime.now().strftime("%Y-%m-%d")
    return {
        "type": report_type,
        "report_type": report_type,
        "report_date": report_date,
        "period": f"{start_date} ~ {end_date}",
        "start_date": start_date,
        "end_date": end_date,
        "source_range": {
            "start": start_date,
            "end": end_date,
        },
        "content": content,
        "generated_at": datetime.now().isoformat(),
        "materials": materials,
        "raw_stats": {
            "account": materials.get("account", {}).get("summary", {}),
            "schedule": materials.get("schedule", {}).get("summary", {}),
            "projects": materials.get("projects", {}).get("summary", {}),
            "location": materials.get("location", {}).get("summary", {}),
        },
    }


def _generate_report(*, report_type: str, start_date: str, end_date: str, prompt_text: str) -> Dict[str, Any]:
    materials = collect_time_event_materials(start_date, end_date)
    material_text = render_time_event_materials(materials)
    content = Chat_llm(prompt=main + prompt_text, message=material_text)
    report = _build_report_payload(
        report_type=report_type,
        start_date=start_date,
        end_date=end_date,
        content=content,
        materials=materials,
    )
    _save_report(report)
    return report


def generate_weekly_report() -> Dict[str, Any]:
    """Generate the previous natural week's report."""
    today = datetime.now()
    last_sunday = today - timedelta(days=today.weekday() + 1)
    last_monday = last_sunday - timedelta(days=6)
    start_date = last_monday.strftime("%Y-%m-%d")
    end_date = last_sunday.strftime("%Y-%m-%d")
    return _generate_report(
        report_type="weekly",
        start_date=start_date,
        end_date=end_date,
        prompt_text=WEEKLY_PROMPT,
    )


def generate_monthly_report() -> Dict[str, Any]:
    """Generate the previous natural month's report."""
    today = datetime.now()
    first_of_this_month = today.replace(day=1)
    last_of_previous_month = first_of_this_month - timedelta(days=1)
    first_of_previous_month = last_of_previous_month.replace(day=1)
    start_date = first_of_previous_month.strftime("%Y-%m-%d")
    end_date = last_of_previous_month.strftime("%Y-%m-%d")
    return _generate_report(
        report_type="monthly",
        start_date=start_date,
        end_date=end_date,
        prompt_text=MONTHLY_PROMPT,
    )


def _save_report(report: Dict[str, Any]) -> None:
    report_type = str(report.get("type") or "weekly")
    file_path = _report_file_path(report_type)
    try:
        if os.path.exists(file_path):
            with open(file_path, "r", encoding="utf-8") as handle:
                reports = json.load(handle)
        else:
            reports = []

        if not isinstance(reports, list):
            reports = []

        reports.append(report)
        max_count = 52 if report_type == "weekly" else 24
        reports = reports[-max_count:]

        with open(file_path, "w", encoding="utf-8") as handle:
            json.dump(reports, handle, ensure_ascii=False, indent=2)
    except Exception as exc:
        print(f"保存{report_type}报告失败: {exc}")


def list_reports(report_type: str = "weekly", limit: int = 10) -> list:
    file_path = _report_file_path(report_type)
    if not os.path.exists(file_path):
        return []

    with open(file_path, "r", encoding="utf-8") as handle:
        reports = json.load(handle)

    if not isinstance(reports, list):
        return []

    reports.sort(key=lambda item: str(item.get("generated_at") or ""), reverse=True)
    return reports[:limit]
