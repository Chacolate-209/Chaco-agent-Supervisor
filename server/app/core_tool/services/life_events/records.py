"""Unified structured life records read (account + diet projection)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from server.app.core_tool.core.global_params import DIET_PATH
from server.app.core_tool.core.main_manager.SQLite_manage import (
    get_account_record,
    get_account_records_by_range,
)
from server.app.core_tool.services.life_events import store as life_store
import json
import os


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _load_diet_day(day: str) -> List[Dict[str, Any]]:
    path = os.path.join(DIET_PATH, f"{day}.json")
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
    except Exception:
        return []
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, dict)]


def list_life_records(
    *,
    date: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    type: str = "all",
    limit: int = 200,
) -> Dict[str, Any]:
    """
    Unified read over structured stores written by day-end AI (and food path).

    type: all | bill | account | meal | diet | event
    """
    type_key = str(type or "all").strip().lower()
    if type_key in {"account", "accounts", "bill", "bills"}:
        type_key = "bill"
    elif type_key in {"meal", "meals", "diet", "food"}:
        type_key = "meal"
    elif type_key in {"event", "events", "capture"}:
        type_key = "event"
    else:
        type_key = "all"

    day = str(date or "").strip()[:10]
    start = str(start_date or "").strip()[:10]
    end = str(end_date or "").strip()[:10]
    if day:
        start = end = day
    if not start or not end:
        today = datetime.now().strftime("%Y-%m-%d")
        start = end = today

    records: List[Dict[str, Any]] = []

    if type_key in {"all", "bill"}:
        if start == end:
            try:
                dt = datetime.strptime(start, "%Y-%m-%d")
                rows = get_account_record({"year": dt.year, "month": dt.month, "day": dt.day})
            except Exception:
                rows = []
            for row in rows or []:
                # row: id, name, bz, time, year, month, day, type, money
                try:
                    rid, name, bz, time_text, year, month, day_n, rtype, money = row[:9]
                except Exception:
                    continue
                records.append(
                    {
                        "type": "bill",
                        "id": rid,
                        "date": str(time_text or start)[:10],
                        "title": str(name or ""),
                        "note": str(bz or ""),
                        "amount": _safe_float(money),
                        "direction": "income" if int(rtype or 0) == 1 else "expense",
                        "source": "account_data",
                    }
                )
        else:
            for item in get_account_records_by_range(start, end):
                records.append(
                    {
                        "type": "bill",
                        "id": item.get("id"),
                        "date": str(item.get("time") or "")[:10],
                        "title": str(item.get("category") or ""),
                        "note": str(item.get("note") or ""),
                        "amount": _safe_float(item.get("amount")),
                        "direction": item.get("direction") or "expense",
                        "source": "account_data",
                    }
                )

    if type_key in {"all", "meal"}:
        # iterate dates
        try:
            cur = datetime.strptime(start, "%Y-%m-%d")
            end_dt = datetime.strptime(end, "%Y-%m-%d")
        except Exception:
            cur = end_dt = datetime.now()
        from datetime import timedelta

        while cur <= end_dt:
            day_key = cur.strftime("%Y-%m-%d")
            for idx, item in enumerate(_load_diet_day(day_key)):
                records.append(
                    {
                        "type": "meal",
                        "id": f"{day_key}-{idx}",
                        "date": day_key,
                        "title": str(item.get("name") or ""),
                        "note": str(item.get("meal_type") or ""),
                        "time": str(item.get("time") or ""),
                        "source": "diet",
                    }
                )
            cur += timedelta(days=1)

    if type_key in {"all", "event"}:
        # event captures for range
        try:
            cur = datetime.strptime(start, "%Y-%m-%d")
            end_dt = datetime.strptime(end, "%Y-%m-%d")
        except Exception:
            cur = end_dt = datetime.now()
        from datetime import timedelta

        while cur <= end_dt:
            day_key = cur.strftime("%Y-%m-%d")
            for item in life_store.load_day_events(day_key):
                records.append(
                    {
                        "type": "event",
                        "id": item.get("id"),
                        "date": day_key,
                        "title": str(item.get("filename") or item.get("id") or ""),
                        "note": "",
                        "ocr_status": item.get("ocr_status"),
                        "struct_status": item.get("struct_status"),
                        "char_count": item.get("char_count"),
                        "media_path": item.get("media_path"),
                        "source": "life_events",
                    }
                )
            cur += timedelta(days=1)

    records.sort(key=lambda r: (str(r.get("date") or ""), str(r.get("time") or r.get("id") or "")), reverse=True)
    limit_n = max(1, min(int(limit or 200), 1000))
    sliced = records[:limit_n]
    summary = {
        "bill_count": sum(1 for r in records if r.get("type") == "bill"),
        "meal_count": sum(1 for r in records if r.get("type") == "meal"),
        "event_count": sum(1 for r in records if r.get("type") == "event"),
        "returned": len(sliced),
        "total": len(records),
    }
    return {
        "range": {"start": start, "end": end},
        "type": type_key,
        "summary": summary,
        "records": sliced,
    }
