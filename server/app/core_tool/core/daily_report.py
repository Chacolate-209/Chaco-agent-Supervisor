from __future__ import annotations

import json
import os
from datetime import datetime, timedelta

from dotenv import load_dotenv

from server.app.core_tool.core.chat_llm import Chat_llm
from server.app.core_tool.core.global_params import DATA_PATH
from server.app.core_tool.core.main_manager.SQLite_manage import get_account_record
from server.app.core_tool.core.main_manager.schedule_manager import schedule_manager
from server.app.core_tool.services.weather_util import get_today_forecast
from server.app.prompt.main_prompt import main
from server.app.prompt.report_prompt import prompt

load_dotenv()


def fresh_call():
    """
    Daily refresh entry.

    Conversation memory is committed by the extraction pool and is deliberately
    independent from the calendar-day report scheduler.
    """
    return generate_report()


def _load_yesterday_account_records(target_date: datetime) -> list[dict]:
    conditions = {
        "year": target_date.year,
        "month": target_date.month,
        "day": target_date.day,
    }
    raw_rows = get_account_record(conditions)
    records = []
    for row in raw_rows:
        records.append(
            {
                "id": row[0],
                "category": row[1],
                "note": row[2] or "",
                "time": row[3],
                "type": "income" if row[7] == 1 else "expense",
                "amount": float(row[8] or 0),
            }
        )
    return records


def _load_active_projects(limit: int = 5) -> list[dict]:
    """Active projects from the project graph, for the report's project section."""
    try:
        from server.app.core_tool.project_memory import project_memory_service

        rows = project_memory_service.list_projects(limit=80)
    except Exception as exc:
        print(f"获取项目数据失败: {exc}")
        return []
    projects = []
    for row in rows:
        if str(row.get("status") or "active") != "active":
            continue
        projects.append(
            {
                "title": str(row.get("title") or "").strip(),
                "status": "active",
                "task_count": int(row.get("task_count") or 0),
                "candidate_notes": int(row.get("candidate_count") or 0),
                "updated_at": str(row.get("updated_at") or ""),
            }
        )
        if len(projects) >= limit:
            break
    return projects


def _load_system_stats(source_date: str) -> dict:
    """Cheap counters the report can cite: dialogue, memory, knowledge graph."""
    stats: dict = {"source_date": source_date}
    try:
        from server.app.core_tool.core.main_manager.history_manager import history_manager

        stats["conversation_turns"] = len(
            history_manager.get_daily_records_by_date(source_date)
        )
    except Exception:
        stats["conversation_turns"] = 0
    try:
        from server.app.core_tool.core.tinydb_util import db_manager

        stats["memory_facts"] = len(db_manager.memory_facts.all())
        stats["entities"] = len(db_manager.entities.all())
        stats["relations"] = len(db_manager.relationships.all())
    except Exception:
        pass
    return stats


def _build_daily_materials() -> dict:
    report_dt = datetime.now()
    source_dt = report_dt - timedelta(days=1)
    report_date = report_dt.strftime("%Y-%m-%d")
    source_date = source_dt.strftime("%Y-%m-%d")

    account_records = _load_yesterday_account_records(source_dt)
    weather = get_today_forecast()
    pending_events = schedule_manager.get_pending_schedules_for_report()
    projects = _load_active_projects()
    system_stats = _load_system_stats(source_date)
    schedule_stats = schedule_manager.get_completion_stats(days=7)

    return {
        "report_type": "daily",
        "report_date": report_date,
        "source_date": source_date,
        "source_range": {
            "start": source_date,
            "end": source_date,
        },
        "account_records": account_records,
        "weather": weather,
        "important_events": pending_events,
        "projects": projects,
        "system_stats": system_stats,
        "schedule_stats": schedule_stats,
    }


def generate_report():
    print("日报更新")
    materials = _build_daily_materials()
    report_prompt = main + prompt

    try:
        from server.app.core_tool.core.sticker_processor import build_sticker_prompt, process_stickers

        sticker_hint = build_sticker_prompt("happy") or ""
        if sticker_hint:
            report_prompt += sticker_hint
    except Exception:
        process_stickers = None

    report_content = Chat_llm(
        prompt=report_prompt,
        message=json.dumps(materials, ensure_ascii=False, indent=2),
    )

    if process_stickers:
        try:
            report_content = process_stickers(report_content)
        except Exception:
            pass

    reports_file = os.path.join(DATA_PATH, "daily_reports.json")
    report_record = {
        "type": "daily",
        "report_type": "daily",
        "date": materials["report_date"],
        "report_date": materials["report_date"],
        "source_date": materials["source_date"],
        "source_range": materials["source_range"],
        "generated_at": datetime.now().isoformat(),
        "content": report_content,
        "materials": materials,
        "schedule_stats": materials["schedule_stats"],
    }

    try:
        if os.path.exists(reports_file):
            with open(reports_file, "r", encoding="utf-8") as handle:
                reports = json.load(handle)
        else:
            reports = []

        if not isinstance(reports, list):
            reports = []

        reports.append(report_record)
        reports = reports[-90:]

        with open(reports_file, "w", encoding="utf-8") as handle:
            json.dump(reports, handle, ensure_ascii=False, indent=2)
    except Exception as exc:
        print(f"保存日报失败: {exc}")

    expired_count = schedule_manager.cleanup_expired(archive=True)
    if expired_count:
        print(f"已归档 {expired_count} 个过期日程")

    return report_content
