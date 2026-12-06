from __future__ import annotations

import json
import os
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any, Dict, Iterable, List

from server.app.core_tool.core.global_params import DATA_PATH
from server.app.core_tool.core.main_manager.SQLite_manage import (
    get_account_records_by_range,
    get_account_statistics,
)
from server.app.core_tool.core.main_manager.schedule_manager import schedule_manager

def _parse_date(date_str: str) -> datetime:
    return datetime.strptime(date_str, "%Y-%m-%d")


def _iter_dates(start_date: str, end_date: str) -> Iterable[str]:
    current = _parse_date(start_date)
    end = _parse_date(end_date)
    while current <= end:
        yield current.strftime("%Y-%m-%d")
        current += timedelta(days=1)


def _safe_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _load_json_file(path: str, default: Any) -> Any:
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except Exception:
        return default


def _schedule_tracking_path() -> str:
    return os.path.join(DATA_PATH, "schedule_tracking.json")


def _location_records_path() -> str:
    return os.path.join(DATA_PATH, "locations.json")


def _date_in_range(date_text: str, start_date: str, end_date: str) -> bool:
    day = str(date_text or "").strip()[:10]
    return bool(day and start_date <= day <= end_date)


def _load_schedule_tracking_records(start_date: str, end_date: str) -> List[Dict[str, Any]]:
    raw_records = _load_json_file(_schedule_tracking_path(), [])
    if not isinstance(raw_records, list):
        return []

    records: List[Dict[str, Any]] = []
    for item in raw_records:
        if not isinstance(item, dict):
            continue
        completed_at = str(item.get("completed_at") or item.get("created_at") or "").strip()
        if not _date_in_range(completed_at, start_date, end_date):
            continue
        records.append(
            {
                "id": item.get("id"),
                "schedule_id": item.get("schedule_id"),
                "affairs": item.get("affair") or item.get("affairs") or item.get("task"),
                "status": "tracked",
                "date": completed_at,
                "completed_at": completed_at,
                "duration": item.get("duration"),
                "note": item.get("note"),
                "action": "tracking",
                "priority": "normal",
                "source": "schedule_tracking",
                "created_at": item.get("created_at"),
            }
        )
    records.sort(key=lambda item: str(item.get("completed_at") or ""), reverse=True)
    return records


def _load_location_records(start_date: str, end_date: str) -> List[Dict[str, Any]]:
    payload = _load_json_file(_location_records_path(), [])
    if isinstance(payload, dict):
        raw_records = payload.get("records") or payload.get("items") or payload.get("locations") or []
    else:
        raw_records = payload
    if not isinstance(raw_records, list):
        return []

    records: List[Dict[str, Any]] = []
    for item in raw_records:
        if not isinstance(item, dict):
            continue
        timestamp = str(
            item.get("timestamp")
            or item.get("time")
            or item.get("visited_at")
            or item.get("created_at")
            or ""
        ).strip()
        if not _date_in_range(timestamp, start_date, end_date):
            continue
        name = str(
            item.get("name")
            or item.get("location")
            or item.get("address")
            or item.get("title")
            or ""
        ).strip()
        if not name:
            continue
        records.append(
            {
                "id": item.get("id"),
                "name": name,
                "timestamp": timestamp,
                "attributes": {
                    key: value
                    for key, value in item.items()
                    if key not in {"id", "name", "location", "address", "title", "timestamp", "time", "visited_at", "created_at"}
                },
            }
        )
    records.sort(key=lambda item: str(item.get("timestamp") or ""), reverse=True)
    return records


def collect_account_material(start_date: str, end_date: str) -> Dict[str, Any]:
    stats = get_account_statistics(start_date, end_date)
    records = get_account_records_by_range(start_date, end_date)

    records_by_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
    expense_categories: dict[str, float] = defaultdict(float)
    income_categories: dict[str, float] = defaultdict(float)

    for record in records:
        date_key = str(record.get("time") or "")[:10]
        records_by_date[date_key].append(record)
        category = str(record.get("category") or "Unknown").strip() or "Unknown"
        amount = _safe_float(record.get("amount"))
        if record.get("direction") == "income":
            income_categories[category] += amount
        else:
            expense_categories[category] += amount

    daily_stats = []
    raw_daily_stats = stats.get("daily_stats", {}) if isinstance(stats, dict) else {}
    for date_key in sorted(raw_daily_stats.keys()):
        values = raw_daily_stats.get(date_key) or {}
        daily_stats.append(
            {
                "date": date_key,
                "income": _safe_float(values.get("income")),
                "expense": _safe_float(values.get("expense")),
                "net": _safe_float(values.get("income")) - _safe_float(values.get("expense")),
                "record_count": len(records_by_date.get(date_key, [])),
            }
        )

    return {
        "summary": {
            "total_income": _safe_float(stats.get("summary", {}).get("total_income") if isinstance(stats, dict) else 0),
            "total_expense": _safe_float(stats.get("summary", {}).get("total_expense") if isinstance(stats, dict) else 0),
            "net_amount": _safe_float(stats.get("summary", {}).get("net_amount") if isinstance(stats, dict) else 0),
            "record_count": len(records),
        },
        "daily_stats": daily_stats,
        "records_by_date": dict(sorted(records_by_date.items())),
        "category_stats": {
            "expense": [
                {"category": key, "amount": value}
                for key, value in sorted(expense_categories.items(), key=lambda item: item[1], reverse=True)
            ],
            "income": [
                {"category": key, "amount": value}
                for key, value in sorted(income_categories.items(), key=lambda item: item[1], reverse=True)
            ],
        },
    }


def collect_schedule_material(start_date: str, end_date: str) -> Dict[str, Any]:
    history_items = schedule_manager.list_history_in_range(start_date, end_date)
    active_items = schedule_manager.list_active_in_range(start_date, end_date)
    tracking_items = _load_schedule_tracking_records(start_date, end_date)

    items_by_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
    status_summary = {
        "completed": 0,
        "cancelled": 0,
        "expired": 0,
        "pending": len(active_items),
        "tracked": len(tracking_items),
    }

    for item in history_items:
        status = str(item.get("status") or "")
        if status in status_summary:
            status_summary[status] += 1
        event_time = str(item.get("completed_at") or item.get("archived_at") or item.get("date") or "")
        date_key = event_time[:10]
        items_by_date[date_key].append(
            {
                "id": item.get("id"),
                "affairs": item.get("affairs"),
                "status": status,
                "date": item.get("date"),
                "completed_at": item.get("completed_at"),
                "action": item.get("action"),
                "priority": item.get("priority"),
                "source": item.get("source"),
            }
        )

    for item in active_items:
        date_key = str(item.get("date") or "")[:10]
        items_by_date[date_key].append(
            {
                "id": item.get("id"),
                "affairs": item.get("affairs"),
                "status": "pending",
                "date": item.get("date"),
                "completed_at": item.get("completed_at"),
                "action": item.get("action"),
                "priority": item.get("priority"),
                "source": item.get("source"),
            }
        )

    for item in tracking_items:
        date_key = str(item.get("completed_at") or item.get("date") or "")[:10]
        items_by_date[date_key].append(dict(item))

    total = sum(status_summary.values())
    status_summary["total"] = total
    status_summary["completion_rate"] = round(status_summary["completed"] / total, 2) if total else 0

    return {
        "summary": status_summary,
        "items_by_date": dict(sorted(items_by_date.items())),
        "history_items": history_items,
        "active_items": active_items,
        "tracking_items": tracking_items,
    }




def collect_project_material(start_date: str, end_date: str) -> Dict[str, Any]:
    """Active projects touched in the range (project graph summary)."""
    try:
        from server.app.core_tool.project_memory import project_memory_service

        rows = project_memory_service.list_projects(limit=120)
    except Exception:
        rows = []

    projects: list[dict[str, Any]] = []
    for row in rows:
        updated = str(row.get("updated_at") or "")[:10]
        if updated and not _date_in_range(updated, start_date, end_date):
            continue
        projects.append(
            {
                "title": str(row.get("title") or "").strip(),
                "status": str(row.get("status") or "active"),
                "task_count": int(row.get("task_count") or 0),
                "candidate_notes": int(row.get("candidate_count") or 0),
                "promoted_notes": int(row.get("promoted_count") or 0),
                "updated_at": str(row.get("updated_at") or ""),
            }
        )

    return {
        "projects": projects[:20],
        "summary": {"count": len(projects)},
    }


def collect_location_material(start_date: str, end_date: str) -> Dict[str, Any]:
    visits = _load_location_records(start_date, end_date)

    items_by_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in visits:
        timestamp = str(item.get("timestamp") or "")
        date_key = timestamp[:10]
        time_text = timestamp[11:19] if len(timestamp) >= 19 else ""
        items_by_date[date_key].append(
            {
                "id": item.get("id"),
                "name": item.get("name"),
                "time": time_text,
                "timestamp": timestamp,
                "attributes": item.get("attributes") or {},
            }
        )

    return {
        "summary": {
            "visit_count": len(visits),
            "location_count": len({item.get("name") for item in visits if item.get("name")}),
        },
        "items_by_date": dict(sorted(items_by_date.items())),
    }


def collect_time_event_materials(start_date: str, end_date: str) -> Dict[str, Any]:
    account = collect_account_material(start_date, end_date)
    schedule = collect_schedule_material(start_date, end_date)
    projects = collect_project_material(start_date, end_date)
    locations = collect_location_material(start_date, end_date)

    daily_timeline = []
    for date_key in _iter_dates(start_date, end_date):
        account_day = next((item for item in account["daily_stats"] if item.get("date") == date_key), {})
        schedule_items = schedule["items_by_date"].get(date_key, [])
        location_items = locations["items_by_date"].get(date_key, [])
        daily_timeline.append(
            {
                "date": date_key,
                "account": {
                    "income": _safe_float(account_day.get("income")),
                    "expense": _safe_float(account_day.get("expense")),
                    "net": _safe_float(account_day.get("net")),
                    "record_count": int(account_day.get("record_count", 0)),
                },
                "schedule": {
                    "completed": sum(1 for item in schedule_items if item.get("status") == "completed"),
                    "cancelled": sum(1 for item in schedule_items if item.get("status") == "cancelled"),
                    "expired": sum(1 for item in schedule_items if item.get("status") == "expired"),
                    "pending": sum(1 for item in schedule_items if item.get("status") == "pending"),
                    "tracked": sum(1 for item in schedule_items if item.get("status") == "tracked"),
                },
                "locations": {
                    "visit_count": len(location_items),
                    "names": [item.get("name") for item in location_items if item.get("name")],
                },
            }
        )

    return {
        "range": {
            "start": start_date,
            "end": end_date,
        "days": len(list(_iter_dates(start_date, end_date))),
        },
        "account": account,
        "schedule": schedule,
        "projects": projects,
        "location": locations,
        "daily_timeline": daily_timeline,
    }


def render_time_event_materials(materials: Dict[str, Any]) -> str:
    range_info = materials.get("range") or {}
    lines: list[str] = [
        f"统计区间: {range_info.get('start')} ~ {range_info.get('end')}",
        f"覆盖天数: {range_info.get('days')}",
        "",
        "## 账目材料",
        json.dumps(materials.get("account") or {}, ensure_ascii=False, indent=2),
        "",
        "## 日程材料",
        json.dumps(materials.get("schedule") or {}, ensure_ascii=False, indent=2),
        "",
        "## 项目材料",
        json.dumps(materials.get("projects") or {}, ensure_ascii=False, indent=2),
        "",
        "## 位置材料",
        json.dumps(materials.get("location") or {}, ensure_ascii=False, indent=2),
        "",
        "## 每日时间事件总览",
        json.dumps(materials.get("daily_timeline") or {}, ensure_ascii=False, indent=2),
    ]
    return "\n".join(lines)
