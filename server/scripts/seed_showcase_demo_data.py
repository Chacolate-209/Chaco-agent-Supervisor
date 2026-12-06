from __future__ import annotations

import argparse
import json
import sqlite3
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

from tinydb import Query, TinyDB


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_ROOT = PROJECT_ROOT / "data"
SHOWCASE_PREFIX = "demo-showcase-"
SHOWCASE_LOOKBACK_DAYS = 13
SHOWCASE_DAILY_REPORT_DAYS = 7
SHOWCASE_WEEKLY_REPORT_COUNT = 2
SHOWCASE_MONTHLY_REPORT_COUNT = 2


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Seed realistic showcase data for schedules, account books, diet, reports, and knowledge graph."
    )
    parser.add_argument(
        "--data-root",
        default=str(DEFAULT_DATA_ROOT),
        help="Target data directory. Defaults to the repository data/ directory.",
    )
    parser.add_argument(
        "--base-date",
        default="",
        help="Anchor date in YYYY-MM-DD format. Defaults to today.",
    )
    return parser.parse_args()


def ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def write_json(path: Path, payload: Any) -> None:
    ensure_parent(path)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def parse_date(value: str) -> date:
    return datetime.strptime(value, "%Y-%m-%d").date()


def parse_datetime(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%d %H:%M:%S")


def format_dt(day: date, hm: str) -> str:
    return f"{day.isoformat()} {hm}:00"


def daterange(start: date, end: date) -> Iterable[date]:
    cursor = start
    while cursor <= end:
        yield cursor
        cursor += timedelta(days=1)


def month_start(day: date) -> date:
    return day.replace(day=1)


def next_month_start(day: date) -> date:
    return (day.replace(day=1) + timedelta(days=32)).replace(day=1)


def previous_month_start(day: date) -> date:
    return (day.replace(day=1) - timedelta(days=1)).replace(day=1)


def seed_active_schedules(base_date: date) -> list[dict[str, Any]]:
    today = base_date
    tomorrow = base_date + timedelta(days=1)
    next_team_day = base_date + timedelta(days=3)
    next_review_day = base_date + timedelta(days=4)

    return [
        {
            "id": f"{SHOWCASE_PREFIX}sch-active-01",
            "affairs": "检查桌面端演示环境、后端服务和关键依赖状态",
            "date": format_dt(today, "09:30"),
            "repeat_type": "none",
            "repeat_weekdays": [],
            "action": "reminder",
            "agent_target": None,
            "agent_task": None,
            "remind_before_minutes": 20,
            "priority": "high",
            "status": "pending",
            "notified": False,
            "source": "demo_seed",
            "tags": ["展示准备", "桌面端"],
            "created_at": f"{(today - timedelta(days=1)).isoformat()}T20:30:00",
            "completed_at": None,
            "reminded_at": None,
            "rolled_over_at": None,
            "archived_at": None,
        },
        {
            "id": f"{SHOWCASE_PREFIX}sch-active-02",
            "affairs": "走查主流程展示：任务模式、文件工作区、知识图谱面板",
            "date": format_dt(today, "14:00"),
            "repeat_type": "none",
            "repeat_weekdays": [],
            "action": "agent",
            "agent_target": "task_processor",
            "agent_task": "按展示顺序核对任务模式、文件工作区和知识图谱面板是否能顺畅演示",
            "remind_before_minutes": 30,
            "priority": "high",
            "status": "pending",
            "notified": False,
            "source": "demo_seed",
            "tags": ["展示准备", "主流程"],
            "created_at": f"{(today - timedelta(days=1)).isoformat()}T21:00:00",
            "completed_at": None,
            "reminded_at": None,
            "rolled_over_at": None,
            "archived_at": None,
        },
        {
            "id": f"{SHOWCASE_PREFIX}sch-active-03",
            "affairs": "导出演示包并核对运行时数据目录是否已同步",
            "date": format_dt(today, "19:30"),
            "repeat_type": "none",
            "repeat_weekdays": [],
            "action": "agent",
            "agent_target": "task_processor",
            "agent_task": "导出桌面端演示包，检查 runtime/data、runtime/logs、runtime/docker 和 desktop.env",
            "remind_before_minutes": 40,
            "priority": "high",
            "status": "pending",
            "notified": False,
            "source": "demo_seed",
            "tags": ["打包", "运行时数据"],
            "created_at": f"{(today - timedelta(days=1)).isoformat()}T21:15:00",
            "completed_at": None,
            "reminded_at": None,
            "rolled_over_at": None,
            "archived_at": None,
        },
        {
            "id": f"{SHOWCASE_PREFIX}sch-active-04",
            "affairs": "录制三分钟演示视频备份",
            "date": format_dt(tomorrow, "10:00"),
            "repeat_type": "none",
            "repeat_weekdays": [],
            "action": "reminder",
            "agent_target": None,
            "agent_task": None,
            "remind_before_minutes": 30,
            "priority": "normal",
            "status": "pending",
            "notified": False,
            "source": "demo_seed",
            "tags": ["演示视频", "备份"],
            "created_at": f"{today.isoformat()}T09:00:00",
            "completed_at": None,
            "reminded_at": None,
            "rolled_over_at": None,
            "archived_at": None,
        },
        {
            "id": f"{SHOWCASE_PREFIX}sch-active-05",
            "affairs": "补齐近期日报、周报和账目趋势图展示内容",
            "date": format_dt(tomorrow, "16:00"),
            "repeat_type": "none",
            "repeat_weekdays": [],
            "action": "agent",
            "agent_target": "task_processor",
            "agent_task": "检查日报周报展示、账目趋势图和饮食卡片是否与最新数据一致",
            "remind_before_minutes": 20,
            "priority": "normal",
            "status": "pending",
            "notified": False,
            "source": "demo_seed",
            "tags": ["报表", "个人页"],
            "created_at": f"{today.isoformat()}T09:05:00",
            "completed_at": None,
            "reminded_at": None,
            "rolled_over_at": None,
            "archived_at": None,
        },
        {
            "id": f"{SHOWCASE_PREFIX}sch-active-06",
            "affairs": "团队过一遍答辩分工和切页节奏",
            "date": format_dt(next_team_day, "09:30"),
            "repeat_type": "none",
            "repeat_weekdays": [],
            "action": "reminder",
            "agent_target": None,
            "agent_task": None,
            "remind_before_minutes": 30,
            "priority": "normal",
            "status": "pending",
            "notified": False,
            "source": "demo_seed",
            "tags": ["团队协同", "答辩"],
            "created_at": f"{today.isoformat()}T09:10:00",
            "completed_at": None,
            "reminded_at": None,
            "rolled_over_at": None,
            "archived_at": None,
        },
        {
            "id": f"{SHOWCASE_PREFIX}sch-active-07",
            "affairs": "晚间整理工作区、同步展示数据与说明文档",
            "date": format_dt(next_review_day, "21:00"),
            "repeat_type": "weekdays",
            "repeat_weekdays": [],
            "action": "agent",
            "agent_target": "task_processor",
            "agent_task": "清理工作区临时资料，补充展示说明和运行时数据同步记录",
            "remind_before_minutes": 20,
            "priority": "low",
            "status": "pending",
            "notified": False,
            "source": "demo_seed",
            "tags": ["工作区", "收口"],
            "created_at": f"{today.isoformat()}T09:20:00",
            "completed_at": None,
            "reminded_at": None,
            "rolled_over_at": None,
            "archived_at": None,
        },
    ]


def seed_history_schedules(base_date: date) -> list[dict[str, Any]]:
    def completed_record(
        suffix: str,
        day_offset: int,
        due_hm: str,
        done_hm: str,
        affairs: str,
        action: str = "reminder",
        agent_task: str | None = None,
        priority: str = "normal",
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        day = base_date + timedelta(days=day_offset)
        reminded_at = parse_datetime(format_dt(day, due_hm)) - timedelta(minutes=20)
        completed_at = format_dt(day, done_hm)
        return {
            "id": f"{SHOWCASE_PREFIX}{suffix}",
            "affairs": affairs,
            "date": format_dt(day, due_hm),
            "repeat_type": "none",
            "repeat_weekdays": [],
            "action": action,
            "agent_target": "task_processor" if action == "agent" else None,
            "agent_task": agent_task if action == "agent" else None,
            "remind_before_minutes": 20,
            "priority": priority,
            "status": "completed",
            "notified": True,
            "source": "demo_seed",
            "tags": tags or [],
            "created_at": f"{day.isoformat()}T08:30:00",
            "completed_at": completed_at.replace(" ", "T"),
            "reminded_at": reminded_at.isoformat(timespec="seconds"),
            "rolled_over_at": None,
            "archived_at": (parse_datetime(completed_at) + timedelta(minutes=5)).isoformat(timespec="seconds"),
        }

    def cancelled_record(
        suffix: str,
        day_offset: int,
        due_hm: str,
        closed_hm: str,
        affairs: str,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        day = base_date + timedelta(days=day_offset)
        reminded_at = parse_datetime(format_dt(day, due_hm)) - timedelta(minutes=25)
        closed_at = parse_datetime(format_dt(day, closed_hm))
        return {
            "id": f"{SHOWCASE_PREFIX}{suffix}",
            "affairs": affairs,
            "date": format_dt(day, due_hm),
            "repeat_type": "none",
            "repeat_weekdays": [],
            "action": "reminder",
            "agent_target": None,
            "agent_task": None,
            "remind_before_minutes": 25,
            "priority": "normal",
            "status": "cancelled",
            "notified": True,
            "source": "demo_seed",
            "tags": tags or [],
            "created_at": f"{day.isoformat()}T09:00:00",
            "completed_at": closed_at.isoformat(timespec="seconds"),
            "reminded_at": reminded_at.isoformat(timespec="seconds"),
            "rolled_over_at": None,
            "archived_at": (closed_at + timedelta(minutes=2)).isoformat(timespec="seconds"),
        }

    def expired_record(
        suffix: str,
        day_offset: int,
        due_hm: str,
        closed_hm: str,
        affairs: str,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        day = base_date + timedelta(days=day_offset)
        closed_at = parse_datetime(format_dt(day, closed_hm))
        return {
            "id": f"{SHOWCASE_PREFIX}{suffix}",
            "affairs": affairs,
            "date": format_dt(day, due_hm),
            "repeat_type": "none",
            "repeat_weekdays": [],
            "action": "reminder",
            "agent_target": None,
            "agent_task": None,
            "remind_before_minutes": 30,
            "priority": "low",
            "status": "expired",
            "notified": False,
            "source": "demo_seed",
            "tags": tags or [],
            "created_at": f"{day.isoformat()}T08:00:00",
            "completed_at": closed_at.isoformat(timespec="seconds"),
            "reminded_at": None,
            "rolled_over_at": None,
            "archived_at": closed_at.isoformat(timespec="seconds"),
        }

    return [
        completed_record(
            "sch-history-01",
            -6,
            "20:00",
            "21:25",
            "补录最近两周的账目、饮食和展示截图说明",
            priority="high",
            tags=["展示数据", "个人页"],
        ),
        completed_record(
            "sch-history-02",
            -5,
            "10:30",
            "11:40",
            "检查 Electron 桌面端启动链路与依赖状态",
            action="agent",
            agent_task="验证 Electron、Python 后端和 Docker 模板目录能正常联动",
            priority="high",
            tags=["桌面端", "联调"],
        ),
        completed_record(
            "sch-history-03",
            -4,
            "15:00",
            "16:20",
            "整理知识图谱展示节点、关系和说明词",
            action="agent",
            agent_task="补齐知识图谱的展示节点、关系边和语义事实说明",
            priority="high",
            tags=["知识图谱", "展示"],
        ),
        completed_record(
            "sch-history-04",
            -3,
            "19:30",
            "20:40",
            "核对移动端轻量文件入口说明和演示路径",
            priority="normal",
            tags=["移动端", "文件入口"],
        ),
        cancelled_record(
            "sch-history-05",
            -2,
            "10:00",
            "11:10",
            "重录一版旧桌面端界面切换视频",
            tags=["备用素材", "录屏"],
        ),
        completed_record(
            "sch-history-06",
            -2,
            "14:30",
            "16:00",
            "预演答辩讲解顺序并压缩讲稿时长",
            priority="high",
            tags=["答辩", "讲稿"],
        ),
        expired_record(
            "sch-history-07",
            -1,
            "09:30",
            "13:20",
            "导出旧版备用桌面包",
            tags=["旧包", "打包"],
        ),
        completed_record(
            "sch-history-08",
            -1,
            "18:30",
            "20:05",
            "同步本周日报周报与运行时说明文档",
            action="agent",
            agent_task="更新日报、周报和桌面端运行时数据目录说明",
            priority="normal",
            tags=["报表", "文档"],
        ),
    ]


def replace_prefixed_records(existing: list[dict[str, Any]], seeded: list[dict[str, Any]]) -> list[dict[str, Any]]:
    filtered = [
        item
        for item in existing
        if not str(item.get("id") or "").startswith(SHOWCASE_PREFIX)
    ]
    filtered.extend(seeded)
    return filtered


def seed_schedules(data_root: Path, base_date: date) -> dict[str, Any]:
    schedules_path = data_root / "schedules.json"
    history_path = data_root / "schedules_history.json"

    active_seed = seed_active_schedules(base_date)
    history_seed = seed_history_schedules(base_date)

    active_payload = replace_prefixed_records(load_json(schedules_path, []), active_seed)
    history_payload = replace_prefixed_records(load_json(history_path, []), history_seed)

    active_payload.sort(key=lambda item: str(item.get("date") or ""))
    history_payload.sort(
        key=lambda item: str(item.get("completed_at") or item.get("archived_at") or ""),
        reverse=True,
    )

    write_json(schedules_path, active_payload)
    write_json(history_path, history_payload)

    return {
        "active_count": len(active_seed),
        "history_count": len(history_seed),
        "schedules_path": str(schedules_path),
        "history_path": str(history_path),
    }


BREAKFASTS = [
    [("燕麦酸奶杯", 260), ("水煮蛋", 80)],
    [("全麦三明治", 320), ("无糖豆浆", 95)],
    [("包子", 180), ("豆浆", 110)],
    [("鸡蛋饼", 340), ("热美式", 20)],
]

LUNCHES = [
    [("鸡胸沙拉", 360), ("玉米杯", 110)],
    [("黑椒鸡排饭", 680)],
    [("番茄牛肉饭", 620)],
    [("菌菇意面", 560), ("小番茄", 35)],
]

DINNERS = [
    [("牛肉粉", 540)],
    [("时蔬盖饭", 510)],
    [("三鲜馄饨", 430), ("凉拌黄瓜", 60)],
    [("番茄鸡蛋面", 520)],
]

SNACKS = [
    [("香蕉", 95)],
    [("酸奶", 120)],
    [("苹果", 90)],
    [("拿铁", 160)],
]

EXPENSE_EXTRAS = [
    ("交通出行", "地铁往返实验室", 4),
    ("咖啡饮品", "下午美式续杯", 18),
    ("资料打印", "打印展示讲稿和流程页", 8),
    ("云服务", "对象存储月内流量补量", 22),
    ("团队协作", "和同学讨论展示时的共享茶点", 28),
    ("零食水果", "晚间橙子和坚果", 16),
]


def build_account_seed(base_date: date) -> list[dict[str, Any]]:
    start = base_date - timedelta(days=10)
    records: list[dict[str, Any]] = []

    for index, day in enumerate(daterange(start, base_date)):
        breakfast = BREAKFASTS[index % len(BREAKFASTS)]
        lunch = LUNCHES[(index + 1) % len(LUNCHES)]
        dinner = DINNERS[(index + 2) % len(DINNERS)]
        snack = SNACKS[(index + 3) % len(SNACKS)]
        extra = EXPENSE_EXTRAS[index % len(EXPENSE_EXTRAS)]

        records.extend(
            [
                {
                    "date": day.isoformat(),
                    "name": "餐饮",
                    "bz": " / ".join(item[0] for item in breakfast),
                    "type": 0,
                    "money": round(sum(item[1] for item in breakfast) / 10) * 1.0,
                },
                {
                    "date": day.isoformat(),
                    "name": "餐饮",
                    "bz": " / ".join(item[0] for item in lunch),
                    "type": 0,
                    "money": round(sum(item[1] for item in lunch) / 12) * 1.0,
                },
                {
                    "date": day.isoformat(),
                    "name": "餐饮",
                    "bz": " / ".join(item[0] for item in dinner),
                    "type": 0,
                    "money": round(sum(item[1] for item in dinner) / 11) * 1.0,
                },
            ]
        )

        if day.weekday() in {0, 1, 2, 3, 4}:
            records.append(
                {
                    "date": day.isoformat(),
                    "name": extra[0],
                    "bz": extra[1],
                    "type": 0,
                    "money": float(extra[2]),
                }
            )

        if day.weekday() in {1, 4}:
            records.append(
                {
                    "date": day.isoformat(),
                    "name": "咖啡饮品",
                    "bz": "展示准备时的拿铁或冰美式",
                    "type": 0,
                    "money": 18.0,
                }
            )

        if index in {3, 8}:
            records.append(
                {
                    "date": day.isoformat(),
                    "name": "项目报销" if index == 8 else "兼职收入",
                    "bz": "展示交通与素材打印报销" if index == 8 else "协助整理资料的阶段性收入",
                    "type": 1,
                    "money": 680.0 if index == 8 else 1600.0,
                }
            )

        if index % 3 == 0:
            records.append(
                {
                    "date": day.isoformat(),
                    "name": snack[0][0] in {"拿铁"} and "咖啡饮品" or "零食水果",
                    "bz": " / ".join(item[0] for item in snack),
                    "type": 0,
                    "money": round(sum(item[1] for item in snack) / 8) * 1.0,
                }
            )

    normalized: list[dict[str, Any]] = []
    for item in records:
        day = parse_date(item["date"])
        normalized.append(
            {
                "time": item["date"],
                "year": day.year,
                "month": day.month,
                "day": day.day,
                "name": item["name"],
                "bz": item["bz"],
                "type": int(item["type"]),
                "money": float(item["money"]),
            }
        )
    return normalized


def ensure_account_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS account_data (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            bz TEXT,
            time TEXT,
            year INTEGER,
            month INTEGER,
            day INTEGER,
            type INTEGER,
            money REAL
        )
        """
    )
    conn.commit()


def seed_account_data(data_root: Path, base_date: date) -> dict[str, Any]:
    db_path = data_root / "account_data.db"
    ensure_parent(db_path)

    seed_records = build_account_seed(base_date)
    inserted = 0
    skipped = 0

    with sqlite3.connect(db_path) as conn:
        ensure_account_table(conn)
        cursor = conn.cursor()
        existing_rows = cursor.execute(
            "SELECT time, name, bz, type, money FROM account_data"
        ).fetchall()
        existing = {
            (
                str(row[0] or ""),
                str(row[1] or ""),
                str(row[2] or ""),
                int(row[3] or 0),
                round(float(row[4] or 0), 2),
            )
            for row in existing_rows
        }

        for item in seed_records:
            signature = (
                item["time"],
                item["name"],
                item["bz"],
                item["type"],
                round(item["money"], 2),
            )
            if signature in existing:
                skipped += 1
                continue

            cursor.execute(
                """
                INSERT INTO account_data (name, bz, time, year, month, day, type, money)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item["name"],
                    item["bz"],
                    item["time"],
                    item["year"],
                    item["month"],
                    item["day"],
                    item["type"],
                    item["money"],
                ),
            )
            existing.add(signature)
            inserted += 1

        conn.commit()

    return {
        "db_path": str(db_path),
        "seeded_records": len(seed_records),
        "inserted": inserted,
        "skipped": skipped,
    }


def build_diet_seed(base_date: date) -> dict[str, list[dict[str, Any]]]:
    start = base_date - timedelta(days=10)
    payload: dict[str, list[dict[str, Any]]] = {}

    for index, day in enumerate(daterange(start, base_date)):
        breakfast = BREAKFASTS[index % len(BREAKFASTS)]
        lunch = LUNCHES[(index + 1) % len(LUNCHES)]
        dinner = DINNERS[(index + 2) % len(DINNERS)]
        snack = SNACKS[(index + 3) % len(SNACKS)]

        items: list[dict[str, Any]] = []
        meal_clock = {
            "早餐": ["07:48:00", "07:55:00"],
            "午餐": ["12:18:00", "12:26:00"],
            "晚餐": ["18:32:00", "19:05:00"],
            "加餐": ["15:18:00", "21:10:00"],
        }

        for time_slot, item in zip(meal_clock["早餐"], breakfast):
            items.append(
                {
                    "name": item[0],
                    "value": float(item[1]),
                    "time": time_slot,
                    "meal_type": "早餐",
                    "source": "showcase_demo",
                }
            )
        for time_slot, item in zip(meal_clock["午餐"], lunch):
            items.append(
                {
                    "name": item[0],
                    "value": float(item[1]),
                    "time": time_slot,
                    "meal_type": "午餐",
                    "source": "showcase_demo",
                }
            )
        for time_slot, item in zip(meal_clock["晚餐"], dinner):
            items.append(
                {
                    "name": item[0],
                    "value": float(item[1]),
                    "time": time_slot,
                    "meal_type": "晚餐",
                    "source": "showcase_demo",
                }
            )
        for time_slot, item in zip(meal_clock["加餐"], snack):
            items.append(
                {
                    "name": item[0],
                    "value": float(item[1]),
                    "time": time_slot,
                    "meal_type": "加餐",
                    "source": "showcase_demo",
                }
            )

        payload[day.isoformat()] = items

    return payload


def seed_diet_data(data_root: Path, base_date: date) -> dict[str, Any]:
    diet_root = data_root / "diet"
    diet_root.mkdir(parents=True, exist_ok=True)

    payload = build_diet_seed(base_date)
    for day_text, items in payload.items():
        write_json(diet_root / f"{day_text}.json", items)

    return {
        "diet_root": str(diet_root),
        "days_written": len(payload),
        "latest_day": max(payload.keys()) if payload else "",
    }


def load_account_records_between(data_root: Path, start: date, end: date) -> list[dict[str, Any]]:
    db_path = data_root / "account_data.db"
    if not db_path.exists():
        return []

    with sqlite3.connect(db_path) as conn:
        cursor = conn.cursor()
        rows = cursor.execute(
            """
            SELECT id, name, bz, time, year, month, day, type, money
            FROM account_data
            WHERE time BETWEEN ? AND ?
            ORDER BY time ASC, id ASC
            """,
            (start.isoformat(), end.isoformat()),
        ).fetchall()

    results: list[dict[str, Any]] = []
    for row in rows:
        record_id, name, note, time_text, year, month, day, record_type, money = row
        results.append(
            {
                "id": int(record_id),
                "category": str(name or ""),
                "note": str(note or ""),
                "time": str(time_text or ""),
                "year": int(year or 0),
                "month": int(month or 0),
                "day": int(day or 0),
                "type": int(record_type or 0),
                "direction": "income" if int(record_type or 0) == 1 else "expense",
                "amount": float(money or 0),
            }
        )
    return results


def load_diet_between(data_root: Path, start: date, end: date) -> dict[str, list[dict[str, Any]]]:
    diet_root = data_root / "diet"
    results: dict[str, list[dict[str, Any]]] = {}
    for day in daterange(start, end):
        path = diet_root / f"{day.isoformat()}.json"
        items = load_json(path, [])
        if isinstance(items, list):
            results[day.isoformat()] = items
    return results


def load_schedule_between(
    data_root: Path, start: date, end: date
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    def in_range(item: dict[str, Any]) -> bool:
        raw = str(item.get("date") or "")[:10]
        if not raw:
            return False
        try:
            current = parse_date(raw)
        except ValueError:
            return False
        return start <= current <= end

    active = [item for item in load_json(data_root / "schedules.json", []) if in_range(item)]
    history = [item for item in load_json(data_root / "schedules_history.json", []) if in_range(item)]
    return active, history


def summarize_account(records: list[dict[str, Any]]) -> dict[str, Any]:
    total_income = round(sum(item["amount"] for item in records if item["direction"] == "income"), 2)
    total_expense = round(sum(item["amount"] for item in records if item["direction"] == "expense"), 2)

    by_date: dict[str, dict[str, float]] = defaultdict(lambda: {"income": 0.0, "expense": 0.0})
    by_category: dict[str, dict[str, float]] = defaultdict(lambda: {"income": 0.0, "expense": 0.0})
    grouped_records: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for item in records:
        day = item["time"][:10]
        grouped_records[day].append(item)
        by_date[day][item["direction"]] += item["amount"]
        by_category[item["category"]][item["direction"]] += item["amount"]

    daily_stats = []
    for day, values in sorted(by_date.items()):
        daily_stats.append(
            {
                "date": day,
                "income": round(values["income"], 2),
                "expense": round(values["expense"], 2),
                "net": round(values["income"] - values["expense"], 2),
                "record_count": len(grouped_records.get(day, [])),
            }
        )

    return {
        "summary": {
            "total_income": total_income,
            "total_expense": total_expense,
            "net_amount": round(total_income - total_expense, 2),
            "record_count": len(records),
        },
        "daily_stats": daily_stats,
        "records_by_date": dict(sorted(grouped_records.items())),
        "category_stats": {
            "expense": [
                {"category": key, "amount": round(value["expense"], 2)}
                for key, value in sorted(by_category.items(), key=lambda item: item[1]["expense"], reverse=True)
                if value["expense"] > 0
            ],
            "income": [
                {"category": key, "amount": round(value["income"], 2)}
                for key, value in sorted(by_category.items(), key=lambda item: item[1]["income"], reverse=True)
                if value["income"] > 0
            ],
        },
    }


def summarize_diet(items_by_date: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    meal_type_totals: dict[str, float] = defaultdict(float)
    total_calories = 0.0
    total_items = 0

    normalized: dict[str, list[dict[str, Any]]] = {}
    for day, items in sorted(items_by_date.items()):
        normalized_items: list[dict[str, Any]] = []
        for item in items:
            value = float(item.get("value", item.get("calories", 0)) or 0)
            meal_type = str(item.get("meal_type") or "unknown")
            normalized_item = {
                "name": str(item.get("name") or item.get("food") or ""),
                "calories": value,
                "meal_type": meal_type,
                "time": str(item.get("time") or ""),
            }
            normalized_items.append(normalized_item)
            meal_type_totals[meal_type] += value
            total_calories += value
            total_items += 1
        normalized[day] = normalized_items

    return {
        "summary": {
            "total_calories": round(total_calories, 2),
            "total_items": total_items,
            "meal_type_totals": {
                key: round(value, 2) for key, value in sorted(meal_type_totals.items())
            },
        },
        "items_by_date": normalized,
    }


def summarize_schedule(active: list[dict[str, Any]], history: list[dict[str, Any]]) -> dict[str, Any]:
    summary = {
        "completed": 0,
        "cancelled": 0,
        "expired": 0,
        "pending": len(active),
    }
    items_by_date: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for item in history:
        status = str(item.get("status") or "")
        if status in summary:
            summary[status] += 1
        day = str(item.get("date") or "")[:10]
        items_by_date[day].append(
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

    for item in active:
        day = str(item.get("date") or "")[:10]
        items_by_date[day].append(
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

    total = sum(summary.values())
    summary["total"] = total
    summary["completion_rate"] = round(summary["completed"] / total, 2) if total else 0.0

    return {
        "summary": summary,
        "items_by_date": dict(sorted(items_by_date.items())),
        "history_items": history,
        "active_items": active,
    }


def build_materials(data_root: Path, start: date, end: date) -> dict[str, Any]:
    account_records = load_account_records_between(data_root, start, end)
    diet_items = load_diet_between(data_root, start, end)
    active, history = load_schedule_between(data_root, start, end)

    account = summarize_account(account_records)
    diet = summarize_diet(diet_items)
    schedule = summarize_schedule(active, history)

    daily_timeline = []
    account_daily = {item["date"]: item for item in account["daily_stats"]}
    for day in daterange(start, end):
        day_text = day.isoformat()
        account_day = account_daily.get(day_text, {})
        schedule_items = schedule["items_by_date"].get(day_text, [])
        diet_day = diet["items_by_date"].get(day_text, [])
        daily_timeline.append(
            {
                "date": day_text,
                "account": {
                    "income": round(float(account_day.get("income", 0)), 2),
                    "expense": round(float(account_day.get("expense", 0)), 2),
                    "net": round(float(account_day.get("net", 0)), 2),
                    "record_count": int(account_day.get("record_count", 0)),
                },
                "schedule": {
                    "completed": sum(1 for item in schedule_items if item.get("status") == "completed"),
                    "cancelled": sum(1 for item in schedule_items if item.get("status") == "cancelled"),
                    "expired": sum(1 for item in schedule_items if item.get("status") == "expired"),
                    "pending": sum(1 for item in schedule_items if item.get("status") == "pending"),
                },
                "diet": {
                    "item_count": len(diet_day),
                    "total_calories": round(sum(float(item.get("calories", 0)) for item in diet_day), 2),
                },
                "location": {
                    "visit_count": 0,
                    "names": [],
                },
            }
        )

    return {
        "range": {
            "start": start.isoformat(),
            "end": end.isoformat(),
            "days": len(list(daterange(start, end))),
        },
        "account": account,
        "schedule": schedule,
        "diet": diet,
        "location": {
            "summary": {"visit_count": 0, "location_count": 0},
            "items_by_date": {},
        },
        "daily_timeline": daily_timeline,
    }


def build_daily_report(day: date, materials: dict[str, Any]) -> dict[str, Any]:
    account_summary = materials["account"]["summary"]
    diet_summary = materials["diet"]["summary"]
    schedule_summary = materials["schedule"]["summary"]
    important_events = materials["schedule"]["items_by_date"].get(day.isoformat(), [])
    top_expense = materials["account"]["category_stats"]["expense"][:2]
    expense_text = "、".join(
        f"{item['category']}{item['amount']:.0f}元" for item in top_expense
    ) or "暂无明显集中支出"
    event_titles = "；".join(item.get("affairs", "") for item in important_events[:3]) or "今天主要在做展示联调和资料收口"

    content = (
        f"今日概览：共记录 {account_summary['record_count']} 笔账目，支出 {account_summary['total_expense']:.0f} 元，"
        f"收入 {account_summary['total_income']:.0f} 元；饮食记录 {diet_summary['total_items']} 项，"
        f"摄入约 {diet_summary['total_calories']:.0f} 千卡。\n\n"
        f"任务推进：{event_titles}。\n\n"
        f"消费观察：主要支出集中在 {expense_text}。"
        f"当前展示重点仍然放在桌面端主流程、文件工作区、知识图谱和日报周报这几块。"
        f"今日任务统计为完成 {schedule_summary['completed']} 项、待处理 {schedule_summary['pending']} 项。"
    )

    account_records = []
    for items in materials["account"]["records_by_date"].values():
        account_records.extend(items)

    diet_items = []
    for items in materials["diet"]["items_by_date"].values():
        diet_items.extend(items)

    return {
        "id": f"{SHOWCASE_PREFIX}report-{day.isoformat()}",
        "type": "daily",
        "report_type": "daily",
        "date": day.isoformat(),
        "report_date": day.isoformat(),
        "source_date": day.isoformat(),
        "source_range": {
            "start": day.isoformat(),
            "end": day.isoformat(),
        },
        "generated_at": f"{day.isoformat()}T21:20:00",
        "content": content,
        "materials": {
            "report_type": "daily",
            "report_date": day.isoformat(),
            "source_date": day.isoformat(),
            "source_range": {
                "start": day.isoformat(),
                "end": day.isoformat(),
            },
            "account_records": account_records[:8],
            "diet": {
                "items": diet_items,
                "total_calories": diet_summary["total_calories"],
            },
            "important_events": [
                {"日期": item.get("date"), "事务": item.get("affairs")}
                for item in important_events[:6]
            ],
            "schedule_stats": schedule_summary,
        },
        "schedule_stats": schedule_summary,
    }


def build_periodic_content(title: str, materials: dict[str, Any]) -> str:
    account_summary = materials["account"]["summary"]
    diet_summary = materials["diet"]["summary"]
    schedule_summary = materials["schedule"]["summary"]
    focus_dates = [
        item
        for item in materials["daily_timeline"]
        if item["account"]["record_count"] or any(item["schedule"].values()) or item["diet"]["item_count"]
    ]
    focus_text = "；".join(
        f"{item['date']} 支出{item['account']['expense']:.0f}元/任务{item['schedule']['completed'] + item['schedule']['pending']}项"
        for item in focus_dates[:4]
    ) or "本周期内主要以展示准备和资料整理为主。"

    return (
        f"# {title}\n\n"
        f"账目概览：收入 {account_summary['total_income']:.0f} 元，支出 {account_summary['total_expense']:.0f} 元，"
        f"净额 {account_summary['net_amount']:.0f} 元，共 {account_summary['record_count']} 笔记录。\n\n"
        f"任务推进：完成 {schedule_summary['completed']} 项，取消 {schedule_summary['cancelled']} 项，"
        f"过期 {schedule_summary['expired']} 项，当前仍待处理 {schedule_summary['pending']} 项。\n\n"
        f"饮食记录：共 {diet_summary['total_items']} 项，累计约 {diet_summary['total_calories']:.0f} 千卡。"
        f"这一批数据主要用于展示个人页趋势图、日报周报和时间线。\n\n"
        f"重点观察：{focus_text}"
    )


def merge_reports_by_key(
    existing: list[dict[str, Any]],
    seeded: list[dict[str, Any]],
    key_field: str,
) -> list[dict[str, Any]]:
    seed_keys = {str(item.get(key_field) or "") for item in seeded}
    filtered = [
        item
        for item in existing
        if not str(item.get("id") or "").startswith(SHOWCASE_PREFIX)
        and str(item.get(key_field) or "") not in seed_keys
    ]
    filtered.extend(seeded)
    filtered.sort(key=lambda item: str(item.get(key_field) or ""), reverse=True)
    return filtered


def seed_reports(data_root: Path, base_date: date) -> dict[str, Any]:
    daily_path = data_root / "daily_reports.json"
    weekly_path = data_root / "periodic_reports" / "weekly_reports.json"
    monthly_path = data_root / "periodic_reports" / "monthly_reports.json"

    daily_seed: list[dict[str, Any]] = []
    for offset in range(3, -1, -1):
        day = base_date - timedelta(days=offset)
        materials = build_materials(data_root, day, day)
        daily_seed.append(build_daily_report(day, materials))

    week_start = base_date - timedelta(days=base_date.weekday())
    week_end = week_start + timedelta(days=6)
    week_materials = build_materials(data_root, week_start, week_end)
    weekly_seed = [
        {
            "id": f"{SHOWCASE_PREFIX}weekly-{week_start.isoformat()}",
            "type": "weekly",
            "report_type": "weekly",
            "report_date": base_date.isoformat(),
            "period": f"{week_start.isoformat()} ~ {week_end.isoformat()}",
            "start_date": week_start.isoformat(),
            "end_date": week_end.isoformat(),
            "source_range": {
                "start": week_start.isoformat(),
                "end": week_end.isoformat(),
            },
            "content": build_periodic_content(
                f"周报：{week_start.isoformat()} ~ {week_end.isoformat()}",
                week_materials,
            ),
            "generated_at": f"{base_date.isoformat()}T21:30:00",
            "materials": week_materials,
            "raw_stats": {
                "account": week_materials["account"]["summary"],
                "schedule": week_materials["schedule"]["summary"],
                "diet": week_materials["diet"]["summary"],
                "location": week_materials["location"]["summary"],
            },
        }
    ]

    month_start = base_date.replace(day=1)
    next_month = (month_start + timedelta(days=32)).replace(day=1)
    month_end = next_month - timedelta(days=1)
    month_materials = build_materials(data_root, month_start, month_end)
    monthly_seed = [
        {
            "id": f"{SHOWCASE_PREFIX}monthly-{month_start.isoformat()}",
            "type": "monthly",
            "report_type": "monthly",
            "report_date": base_date.isoformat(),
            "period": month_start.strftime("%Y-%m"),
            "start_date": month_start.isoformat(),
            "end_date": month_end.isoformat(),
            "source_range": {
                "start": month_start.isoformat(),
                "end": month_end.isoformat(),
            },
            "content": build_periodic_content(
                f"月报：{month_start.strftime('%Y-%m')}",
                month_materials,
            ),
            "generated_at": f"{base_date.isoformat()}T21:40:00",
            "materials": month_materials,
            "raw_stats": {
                "account": month_materials["account"]["summary"],
                "schedule": month_materials["schedule"]["summary"],
                "diet": month_materials["diet"]["summary"],
                "location": month_materials["location"]["summary"],
            },
        }
    ]

    write_json(daily_path, merge_reports_by_key(load_json(daily_path, []), daily_seed, "report_date"))
    write_json(weekly_path, merge_reports_by_key(load_json(weekly_path, []), weekly_seed, "period"))
    write_json(monthly_path, merge_reports_by_key(load_json(monthly_path, []), monthly_seed, "period"))

    return {
        "daily_reports": len(daily_seed),
        "weekly_reports": len(weekly_seed),
        "monthly_reports": len(monthly_seed),
        "daily_path": str(daily_path),
        "weekly_path": str(weekly_path),
        "monthly_path": str(monthly_path),
        "weekly_period": weekly_seed[0]["period"],
        "monthly_period": monthly_seed[0]["period"],
    }


def normalize_fact_key(subject: str, predicate: str, value: str) -> str:
    return "|".join(part.strip().lower() for part in (subject, predicate, value))


def upsert_graph_entities(data_root: Path, base_date: date) -> dict[str, Any]:
    graph_root = data_root / "graphbase"
    graph_root.mkdir(parents=True, exist_ok=True)
    db = TinyDB(graph_root / "knowledge_base.json")
    entities = db.table("entities")
    attributes = db.table("attributes")
    relationships = db.table("relationships")
    semantic_facts = db.table("memory_facts")

    entity_specs = [
        {
            "id": "showcase_project",
            "name": "OpenMagnolia 项目",
            "category": "organization",
            "reference_weight": 1.8,
            "attention_level": 4.8,
            "attributes": {
                "relationship_type": "主项目",
                "category": "AI 信息管理系统",
                "location": "桌面端与移动端联动",
                "sentiment": "focused",
            },
        },
        {
            "id": "showcase_preparation",
            "name": "项目展示准备",
            "category": "event",
            "reference_weight": 1.7,
            "attention_level": 4.6,
            "attributes": {
                "importance": "high",
                "outcome": "展示链路稳定",
                "duration": "2 weeks",
                "category": "showcase",
            },
        },
        {
            "id": "showcase_desktop_debug",
            "name": "桌面端联调",
            "category": "event",
            "reference_weight": 1.5,
            "attention_level": 4.4,
            "attributes": {
                "importance": "high",
                "outcome": "Electron 与后端协同可用",
                "duration": "3 days",
                "category": "desktop",
            },
        },
        {
            "id": "showcase_workspace",
            "name": "文件工作区",
            "category": "item",
            "reference_weight": 1.45,
            "attention_level": 4.2,
            "attributes": {
                "usage_frequency": "high",
                "satisfaction": "high",
                "condition": "active",
                "brand": "OpenMagnolia",
            },
        },
        {
            "id": "showcase_graph_panel",
            "name": "知识图谱面板",
            "category": "item",
            "reference_weight": 1.45,
            "attention_level": 4.2,
            "attributes": {
                "usage_frequency": "high",
                "satisfaction": "high",
                "condition": "demo_ready",
                "brand": "OpenMagnolia",
            },
        },
        {
            "id": "showcase_package",
            "name": "桌面端打包版",
            "category": "item",
            "reference_weight": 1.35,
            "attention_level": 4.0,
            "attributes": {
                "usage_frequency": "high",
                "condition": "ready",
                "purchase_date": base_date.isoformat(),
                "brand": "Electron",
            },
        },
        {
            "id": "showcase_mobile_entry",
            "name": "移动端轻入口",
            "category": "item",
            "reference_weight": 1.3,
            "attention_level": 3.9,
            "attributes": {
                "usage_frequency": "medium",
                "satisfaction": "stable",
                "condition": "active",
                "brand": "Android",
            },
        },
        {
            "id": "showcase_dataset",
            "name": "展示数据集",
            "category": "item",
            "reference_weight": 1.35,
            "attention_level": 4.1,
            "attributes": {
                "usage_frequency": "high",
                "satisfaction": "high",
                "condition": "fresh",
                "brand": "showcase",
            },
        },
        {
            "id": "showcase_room",
            "name": "答辩教室",
            "category": "location",
            "reference_weight": 1.2,
            "attention_level": 3.6,
            "attributes": {
                "purpose": "project_demo",
                "accessibility": "scheduled",
                "environment_score": "4.2",
                "visit_frequency": "planned",
            },
        },
        {
            "id": "showcase_owner",
            "name": "项目负责人",
            "category": "person",
            "reference_weight": 1.25,
            "attention_level": 3.8,
            "attributes": {
                "relationship": "owner",
                "contact_frequency": "daily",
                "sentiment": "focused",
                "common_interests": "工程实现,展示叙事",
            },
        },
    ]

    EntityQuery = Query()
    entity_doc_ids: dict[str, int] = {}
    entity_upserts = 0
    attribute_upserts = 0
    now_iso = f"{base_date.isoformat()}T21:10:00"

    for spec in entity_specs:
        existing = entities.get(EntityQuery.name == spec["name"])
        payload = {
            "id": spec["id"],
            "name": spec["name"],
            "category": spec["category"],
            "reference_weight": spec["reference_weight"],
            "attention_level": spec["attention_level"],
            "created_at": existing.get("created_at") if existing else now_iso,
            "last_mentioned_at": now_iso,
            "mention_count": max(int(existing.get("mention_count", 1)) if existing else 1, 3),
        }
        if existing:
            entities.update(payload, doc_ids=[existing.doc_id])
            doc_id = existing.doc_id
        else:
            doc_id = entities.insert(payload)
        entity_doc_ids[spec["name"]] = doc_id
        entity_upserts += 1

        for attr_name, attr_value in spec["attributes"].items():
            attr_query = Query()
            existing_attr = attributes.get(
                (attr_query.entity_id == doc_id) & (attr_query.name == attr_name)
            )
            attr_payload = {
                "entity_id": doc_id,
                "name": attr_name,
                "value": str(attr_value),
                "created_at": now_iso,
            }
            if existing_attr:
                attributes.update(attr_payload, doc_ids=[existing_attr.doc_id])
            else:
                attributes.insert(attr_payload)
            attribute_upserts += 1

    relationship_specs = [
        ("项目负责人", "OpenMagnolia 项目", "part_of", 1.1),
        ("项目展示准备", "OpenMagnolia 项目", "part_of", 1.2),
        ("桌面端联调", "项目展示准备", "part_of", 1.1),
        ("文件工作区", "OpenMagnolia 项目", "part_of", 1.0),
        ("知识图谱面板", "OpenMagnolia 项目", "part_of", 1.0),
        ("移动端轻入口", "OpenMagnolia 项目", "part_of", 1.0),
        ("展示数据集", "项目展示准备", "part_of", 1.1),
        ("桌面端联调", "桌面端打包版", "causes", 0.9),
        ("答辩教室", "项目展示准备", "paired_with", 0.8),
        ("文件工作区", "知识图谱面板", "paired_with", 0.8),
    ]

    relation_query = Query()
    relation_upserts = 0
    for source_name, target_name, relation_type, weight in relationship_specs:
        source_id = entity_doc_ids[source_name]
        target_id = entity_doc_ids[target_name]
        existing = relationships.get(
            (relation_query.source_id == source_id)
            & (relation_query.target_id == target_id)
            & (relation_query.relation_type == relation_type)
        )
        payload = {
            "source_id": source_id,
            "target_id": target_id,
            "relation_type": relation_type,
            "weight": weight,
            "created_at": now_iso,
        }
        if existing:
            relationships.update(payload, doc_ids=[existing.doc_id])
        else:
            relationships.insert(payload)
        relation_upserts += 1

    fact_specs = [
        (
            "OpenMagnolia 项目",
            "当前阶段",
            "项目展示准备与桌面端打包收口",
            "OpenMagnolia 当前正在做展示链路稳定、数据补全和桌面端打包收口。",
            ["OpenMagnolia 项目", "项目展示准备", "桌面端打包版"],
        ),
        (
            "桌面端演示",
            "展示重点",
            "任务模式、文件工作区、知识图谱、日报周报",
            "桌面端展示时重点讲任务模式、文件工作区、知识图谱面板和日报周报。",
            ["OpenMagnolia 项目", "文件工作区", "知识图谱面板"],
        ),
        (
            "移动端轻入口",
            "当前定位",
            "轻量查看通知与文件操作入口",
            "移动端当前更适合作为轻量入口，负责通知查看、文件获取、上传和下载。",
            ["移动端轻入口"],
        ),
        (
            "展示数据集",
            "覆盖模块",
            "日程、账目、饮食、知识图谱",
            "这批展示数据覆盖日程、账目、饮食和知识图谱，确保前端面板和知识检索都有内容。",
            ["展示数据集", "项目展示准备"],
        ),
        (
            "桌面端运行时",
            "数据目录",
            "%APPDATA%/chat-vue/runtime/data",
            "桌面端打包后实际持久化数据目录位于 %APPDATA%/chat-vue/runtime/data。",
            ["桌面端打包版"],
        ),
        (
            "桌面端运行时",
            "关键子目录",
            "data、logs、docker、config/desktop.env",
            "桌面端运行时关键目录包括 runtime/data、runtime/logs、runtime/docker 和 runtime/config/desktop.env。",
            ["桌面端打包版"],
        ),
        (
            "文件工作区",
            "展示价值",
            "任务结果沉淀为可归档、可搜索、可复用的资料",
            "文件工作区的展示价值在于把任务结果沉淀为可归档、可搜索、可复用的资料。",
            ["文件工作区"],
        ),
        (
            "知识图谱面板",
            "展示价值",
            "把近期事实、节点和关系结构化可视化",
            "知识图谱面板负责把近期事实、节点和关系做成可视化结构，便于讲解系统记忆能力。",
            ["知识图谱面板"],
        ),
        (
            "答辩演示",
            "叙事顺序",
            "任务执行到文件沉淀，再到移动端和知识图谱",
            "答辩演示建议按任务执行、专题流程、文件工作区、移动端轻入口、知识图谱的顺序展开。",
            ["项目展示准备", "文件工作区", "移动端轻入口", "知识图谱面板"],
        ),
    ]

    fact_query = Query()
    fact_upserts = 0
    for subject, predicate, value, text, refs in fact_specs:
        key = normalize_fact_key(subject, predicate, value)
        payload = {
            "normalized_key": key,
            "subject": subject,
            "predicate": predicate,
            "value": value,
            "text": text,
            "fact_type": "fact",
            "state": "confirmed",
            "entity_refs": refs,
            "updated_at": now_iso,
        }
        existing = semantic_facts.get(fact_query.normalized_key == key)
        if existing:
            semantic_facts.update(payload, doc_ids=[existing.doc_id])
        else:
            semantic_facts.insert(payload)
        fact_upserts += 1

    return {
        "graph_file": str(graph_root / "knowledge_base.json"),
        "entities_upserted": entity_upserts,
        "attributes_upserted": attribute_upserts,
        "relations_upserted": relation_upserts,
        "semantic_facts_upserted": fact_upserts,
    }


def seed_active_schedules(base_date: date) -> list[dict[str, Any]]:
    today = base_date
    tomorrow = base_date + timedelta(days=1)
    next_team_day = base_date + timedelta(days=3)
    next_review_day = base_date + timedelta(days=4)
    next_packaging_day = base_date + timedelta(days=5)
    next_mobile_day = base_date + timedelta(days=6)

    return [
        {
            "id": f"{SHOWCASE_PREFIX}sch-active-01",
            "affairs": "检查桌面端展示环境、后端服务和关键依赖状态",
            "date": format_dt(today, "09:30"),
            "repeat_type": "none",
            "repeat_weekdays": [],
            "action": "reminder",
            "agent_target": None,
            "agent_task": None,
            "remind_before_minutes": 20,
            "priority": "high",
            "status": "pending",
            "notified": False,
            "source": "demo_seed",
            "tags": ["展示准备", "桌面端"],
            "created_at": f"{(today - timedelta(days=1)).isoformat()}T20:30:00",
            "completed_at": None,
            "reminded_at": None,
            "rolled_over_at": None,
            "archived_at": None,
        },
        {
            "id": f"{SHOWCASE_PREFIX}sch-active-02",
            "affairs": "走查主流程展示：任务模式、文件工作区、知识图谱面板",
            "date": format_dt(today, "14:00"),
            "repeat_type": "none",
            "repeat_weekdays": [],
            "action": "agent",
            "agent_target": "task_processor",
            "agent_task": "按展示顺序核对任务模式、文件工作区和知识图谱面板是否能顺畅演示",
            "remind_before_minutes": 30,
            "priority": "high",
            "status": "pending",
            "notified": False,
            "source": "demo_seed",
            "tags": ["展示准备", "主流程"],
            "created_at": f"{(today - timedelta(days=1)).isoformat()}T21:00:00",
            "completed_at": None,
            "reminded_at": None,
            "rolled_over_at": None,
            "archived_at": None,
        },
        {
            "id": f"{SHOWCASE_PREFIX}sch-active-03",
            "affairs": "准备一组知识库检索演示问题，覆盖项目介绍、打包和展示数据",
            "date": format_dt(today, "16:30"),
            "repeat_type": "none",
            "repeat_weekdays": [],
            "action": "agent",
            "agent_target": "task_processor",
            "agent_task": "整理三到五个适合现场演示的知识库检索问题，覆盖项目介绍、运行时目录和展示数据来源",
            "remind_before_minutes": 20,
            "priority": "high",
            "status": "pending",
            "notified": False,
            "source": "demo_seed",
            "tags": ["知识库检索", "现场演示"],
            "created_at": f"{(today - timedelta(days=1)).isoformat()}T21:10:00",
            "completed_at": None,
            "reminded_at": None,
            "rolled_over_at": None,
            "archived_at": None,
        },
        {
            "id": f"{SHOWCASE_PREFIX}sch-active-04",
            "affairs": "导出演示包并核对运行时数据目录是否已同步",
            "date": format_dt(today, "19:30"),
            "repeat_type": "none",
            "repeat_weekdays": [],
            "action": "agent",
            "agent_target": "task_processor",
            "agent_task": "导出演示包，检查 runtime/data、runtime/logs、runtime/docker 和 desktop.env",
            "remind_before_minutes": 40,
            "priority": "high",
            "status": "pending",
            "notified": False,
            "source": "demo_seed",
            "tags": ["打包", "运行时数据"],
            "created_at": f"{(today - timedelta(days=1)).isoformat()}T21:15:00",
            "completed_at": None,
            "reminded_at": None,
            "rolled_over_at": None,
            "archived_at": None,
        },
        {
            "id": f"{SHOWCASE_PREFIX}sch-active-05",
            "affairs": "录制三分钟演示视频备份",
            "date": format_dt(tomorrow, "10:00"),
            "repeat_type": "none",
            "repeat_weekdays": [],
            "action": "reminder",
            "agent_target": None,
            "agent_task": None,
            "remind_before_minutes": 30,
            "priority": "normal",
            "status": "pending",
            "notified": False,
            "source": "demo_seed",
            "tags": ["演示视频", "备份"],
            "created_at": f"{today.isoformat()}T09:00:00",
            "completed_at": None,
            "reminded_at": None,
            "rolled_over_at": None,
            "archived_at": None,
        },
        {
            "id": f"{SHOWCASE_PREFIX}sch-active-06",
            "affairs": "补齐近期日报、周报和账目趋势图展示内容",
            "date": format_dt(tomorrow, "16:00"),
            "repeat_type": "none",
            "repeat_weekdays": [],
            "action": "agent",
            "agent_target": "task_processor",
            "agent_task": "检查日报周报展示、账目趋势图和饮食卡片是否与最新数据一致",
            "remind_before_minutes": 20,
            "priority": "normal",
            "status": "pending",
            "notified": False,
            "source": "demo_seed",
            "tags": ["报表", "个人页"],
            "created_at": f"{today.isoformat()}T09:05:00",
            "completed_at": None,
            "reminded_at": None,
            "rolled_over_at": None,
            "archived_at": None,
        },
        {
            "id": f"{SHOWCASE_PREFIX}sch-active-07",
            "affairs": "团队过一遍答辩分工和切页节奏",
            "date": format_dt(next_team_day, "09:30"),
            "repeat_type": "none",
            "repeat_weekdays": [],
            "action": "reminder",
            "agent_target": None,
            "agent_task": None,
            "remind_before_minutes": 30,
            "priority": "normal",
            "status": "pending",
            "notified": False,
            "source": "demo_seed",
            "tags": ["团队协同", "答辩"],
            "created_at": f"{today.isoformat()}T09:10:00",
            "completed_at": None,
            "reminded_at": None,
            "rolled_over_at": None,
            "archived_at": None,
        },
        {
            "id": f"{SHOWCASE_PREFIX}sch-active-08",
            "affairs": "晚间整理工作区、同步展示数据与说明文档",
            "date": format_dt(next_review_day, "21:00"),
            "repeat_type": "weekdays",
            "repeat_weekdays": [],
            "action": "agent",
            "agent_target": "task_processor",
            "agent_task": "清理工作区临时资料，补充展示说明和运行时数据同步记录",
            "remind_before_minutes": 20,
            "priority": "low",
            "status": "pending",
            "notified": False,
            "source": "demo_seed",
            "tags": ["工作区", "收口"],
            "created_at": f"{today.isoformat()}T09:20:00",
            "completed_at": None,
            "reminded_at": None,
            "rolled_over_at": None,
            "archived_at": None,
        },
        {
            "id": f"{SHOWCASE_PREFIX}sch-active-09",
            "affairs": "整理打包后的交付说明和迁移步骤",
            "date": format_dt(next_packaging_day, "18:00"),
            "repeat_type": "none",
            "repeat_weekdays": [],
            "action": "agent",
            "agent_target": "task_processor",
            "agent_task": "输出打包结果说明，写清桌面端安装包、可点击包和运行时迁移数据的使用方式",
            "remind_before_minutes": 30,
            "priority": "normal",
            "status": "pending",
            "notified": False,
            "source": "demo_seed",
            "tags": ["交付说明", "打包"],
            "created_at": f"{today.isoformat()}T09:30:00",
            "completed_at": None,
            "reminded_at": None,
            "rolled_over_at": None,
            "archived_at": None,
        },
        {
            "id": f"{SHOWCASE_PREFIX}sch-active-10",
            "affairs": "检查移动端通知、文件获取和上传入口是否能配合展示",
            "date": format_dt(next_mobile_day, "11:00"),
            "repeat_type": "none",
            "repeat_weekdays": [],
            "action": "reminder",
            "agent_target": None,
            "agent_task": None,
            "remind_before_minutes": 25,
            "priority": "normal",
            "status": "pending",
            "notified": False,
            "source": "demo_seed",
            "tags": ["移动端", "轻入口"],
            "created_at": f"{today.isoformat()}T09:35:00",
            "completed_at": None,
            "reminded_at": None,
            "rolled_over_at": None,
            "archived_at": None,
        },
    ]


def seed_history_schedules(base_date: date) -> list[dict[str, Any]]:
    def completed_record(
        suffix: str,
        day_offset: int,
        due_hm: str,
        done_hm: str,
        affairs: str,
        action: str = "reminder",
        agent_task: str | None = None,
        priority: str = "normal",
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        day = base_date + timedelta(days=day_offset)
        reminded_at = parse_datetime(format_dt(day, due_hm)) - timedelta(minutes=20)
        completed_at = format_dt(day, done_hm)
        return {
            "id": f"{SHOWCASE_PREFIX}{suffix}",
            "affairs": affairs,
            "date": format_dt(day, due_hm),
            "repeat_type": "none",
            "repeat_weekdays": [],
            "action": action,
            "agent_target": "task_processor" if action == "agent" else None,
            "agent_task": agent_task if action == "agent" else None,
            "remind_before_minutes": 20,
            "priority": priority,
            "status": "completed",
            "notified": True,
            "source": "demo_seed",
            "tags": tags or [],
            "created_at": f"{day.isoformat()}T08:30:00",
            "completed_at": completed_at.replace(" ", "T"),
            "reminded_at": reminded_at.isoformat(timespec="seconds"),
            "rolled_over_at": None,
            "archived_at": (parse_datetime(completed_at) + timedelta(minutes=5)).isoformat(timespec="seconds"),
        }

    def cancelled_record(
        suffix: str,
        day_offset: int,
        due_hm: str,
        closed_hm: str,
        affairs: str,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        day = base_date + timedelta(days=day_offset)
        reminded_at = parse_datetime(format_dt(day, due_hm)) - timedelta(minutes=25)
        closed_at = parse_datetime(format_dt(day, closed_hm))
        return {
            "id": f"{SHOWCASE_PREFIX}{suffix}",
            "affairs": affairs,
            "date": format_dt(day, due_hm),
            "repeat_type": "none",
            "repeat_weekdays": [],
            "action": "reminder",
            "agent_target": None,
            "agent_task": None,
            "remind_before_minutes": 25,
            "priority": "normal",
            "status": "cancelled",
            "notified": True,
            "source": "demo_seed",
            "tags": tags or [],
            "created_at": f"{day.isoformat()}T09:00:00",
            "completed_at": closed_at.isoformat(timespec="seconds"),
            "reminded_at": reminded_at.isoformat(timespec="seconds"),
            "rolled_over_at": None,
            "archived_at": (closed_at + timedelta(minutes=2)).isoformat(timespec="seconds"),
        }

    def expired_record(
        suffix: str,
        day_offset: int,
        due_hm: str,
        closed_hm: str,
        affairs: str,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        day = base_date + timedelta(days=day_offset)
        closed_at = parse_datetime(format_dt(day, closed_hm))
        return {
            "id": f"{SHOWCASE_PREFIX}{suffix}",
            "affairs": affairs,
            "date": format_dt(day, due_hm),
            "repeat_type": "none",
            "repeat_weekdays": [],
            "action": "reminder",
            "agent_target": None,
            "agent_task": None,
            "remind_before_minutes": 30,
            "priority": "low",
            "status": "expired",
            "notified": False,
            "source": "demo_seed",
            "tags": tags or [],
            "created_at": f"{day.isoformat()}T08:00:00",
            "completed_at": closed_at.isoformat(timespec="seconds"),
            "reminded_at": None,
            "rolled_over_at": None,
            "archived_at": closed_at.isoformat(timespec="seconds"),
        }

    return [
        completed_record(
            "sch-history-00",
            -9,
            "19:00",
            "20:10",
            "整理桌面端侧边栏、主页面和 Live2D 展示细节",
            priority="high",
            tags=["桌面端", "界面收口"],
        ),
        completed_record(
            "sch-history-01",
            -6,
            "20:00",
            "21:25",
            "补录最近两周的账目、饮食和展示截图说明",
            priority="high",
            tags=["展示数据", "个人页"],
        ),
        completed_record(
            "sch-history-01b",
            -6,
            "09:40",
            "10:45",
            "补齐近两周的周报、月报和个人页趋势图说明",
            action="agent",
            agent_task="根据最近的账目、饮食和日程数据生成周报月报并检查图表展示",
            priority="high",
            tags=["周报月报", "趋势图"],
        ),
        completed_record(
            "sch-history-02",
            -5,
            "10:30",
            "11:40",
            "检查 Electron 桌面端启动链路与依赖状态",
            action="agent",
            agent_task="验证 Electron、Python 后端和 Docker 模板目录能正常联动",
            priority="high",
            tags=["桌面端", "联调"],
        ),
        completed_record(
            "sch-history-03",
            -4,
            "15:00",
            "16:20",
            "整理知识图谱展示节点、关系和说明词",
            action="agent",
            agent_task="补齐知识图谱的展示节点、关系边和语义事实说明",
            priority="high",
            tags=["知识图谱", "展示"],
        ),
        completed_record(
            "sch-history-04",
            -3,
            "19:30",
            "20:40",
            "核对移动端轻量文件入口说明和演示路径",
            priority="normal",
            tags=["移动端", "文件入口"],
        ),
        completed_record(
            "sch-history-04b",
            -3,
            "10:20",
            "11:30",
            "整理展示讲稿、PPT 页序和答辩口播节奏",
            priority="normal",
            tags=["讲稿", "答辩流程"],
        ),
        cancelled_record(
            "sch-history-05",
            -2,
            "10:00",
            "11:10",
            "重录一版旧桌面端界面切换视频",
            tags=["备用素材", "录屏"],
        ),
        completed_record(
            "sch-history-06",
            -2,
            "14:30",
            "16:00",
            "预演答辩讲解顺序并压缩讲稿时长",
            priority="high",
            tags=["答辩", "讲稿"],
        ),
        completed_record(
            "sch-history-06b",
            -2,
            "20:20",
            "21:25",
            "补充知识库检索展示文档，准备项目介绍和打包问答",
            action="agent",
            agent_task="补充一组适合展示的知识库文档，覆盖项目简介、打包方式和运行时数据目录",
            priority="normal",
            tags=["知识库", "展示问答"],
        ),
        expired_record(
            "sch-history-07",
            -1,
            "09:30",
            "13:20",
            "导出旧版备用桌面包",
            tags=["旧包", "打包"],
        ),
        completed_record(
            "sch-history-08",
            -1,
            "18:30",
            "20:05",
            "同步本周日报周报与运行时说明文档",
            action="agent",
            agent_task="更新日报、周报和桌面端运行时数据目录说明",
            priority="normal",
            tags=["报表", "文档"],
        ),
        completed_record(
            "sch-history-09",
            -1,
            "21:00",
            "22:00",
            "再次核对桌面端运行时目录和同步脚本的覆盖范围",
            priority="normal",
            tags=["运行时目录", "同步脚本"],
        ),
    ]


def build_account_seed(base_date: date) -> list[dict[str, Any]]:
    start = base_date - timedelta(days=SHOWCASE_LOOKBACK_DAYS)
    records: list[dict[str, Any]] = []

    for index, day in enumerate(daterange(start, base_date)):
        breakfast = BREAKFASTS[index % len(BREAKFASTS)]
        lunch = LUNCHES[(index + 1) % len(LUNCHES)]
        dinner = DINNERS[(index + 2) % len(DINNERS)]
        snack = SNACKS[(index + 3) % len(SNACKS)]
        extra = EXPENSE_EXTRAS[index % len(EXPENSE_EXTRAS)]

        records.extend(
            [
                {
                    "date": day.isoformat(),
                    "name": "餐饮",
                    "bz": " / ".join(item[0] for item in breakfast),
                    "type": 0,
                    "money": round(sum(item[1] for item in breakfast) / 10) * 1.0,
                },
                {
                    "date": day.isoformat(),
                    "name": "餐饮",
                    "bz": " / ".join(item[0] for item in lunch),
                    "type": 0,
                    "money": round(sum(item[1] for item in lunch) / 12) * 1.0,
                },
                {
                    "date": day.isoformat(),
                    "name": "餐饮",
                    "bz": " / ".join(item[0] for item in dinner),
                    "type": 0,
                    "money": round(sum(item[1] for item in dinner) / 11) * 1.0,
                },
            ]
        )

        if day.weekday() in {0, 1, 2, 3, 4}:
            records.append(
                {
                    "date": day.isoformat(),
                    "name": extra[0],
                    "bz": extra[1],
                    "type": 0,
                    "money": float(extra[2]),
                }
            )

        if day.weekday() in {1, 4}:
            records.append(
                {
                    "date": day.isoformat(),
                    "name": "咖啡饮品",
                    "bz": "展示准备时的拿铁或冰美式",
                    "type": 0,
                    "money": 18.0,
                }
            )

        if index in {3, 8, 12}:
            records.append(
                {
                    "date": day.isoformat(),
                    "name": "项目报销" if index in {8, 12} else "兼职收入",
                    "bz": "展示交通与素材打印报销" if index in {8, 12} else "协助整理资料的阶段性收入",
                    "type": 1,
                    "money": 680.0 if index == 8 else (520.0 if index == 12 else 1600.0),
                }
            )

        if index % 3 == 0:
            records.append(
                {
                    "date": day.isoformat(),
                    "name": "咖啡饮品" if snack[0][0] == "拿铁" else "零食水果",
                    "bz": " / ".join(item[0] for item in snack),
                    "type": 0,
                    "money": round(sum(item[1] for item in snack) / 8) * 1.0,
                }
            )

    normalized: list[dict[str, Any]] = []
    for item in records:
        day = parse_date(item["date"])
        normalized.append(
            {
                "time": item["date"],
                "year": day.year,
                "month": day.month,
                "day": day.day,
                "name": item["name"],
                "bz": item["bz"],
                "type": int(item["type"]),
                "money": float(item["money"]),
            }
        )
    return normalized


def build_diet_seed(base_date: date) -> dict[str, list[dict[str, Any]]]:
    start = base_date - timedelta(days=SHOWCASE_LOOKBACK_DAYS)
    payload: dict[str, list[dict[str, Any]]] = {}

    for index, day in enumerate(daterange(start, base_date)):
        breakfast = BREAKFASTS[index % len(BREAKFASTS)]
        lunch = LUNCHES[(index + 1) % len(LUNCHES)]
        dinner = DINNERS[(index + 2) % len(DINNERS)]
        snack = SNACKS[(index + 3) % len(SNACKS)]

        items: list[dict[str, Any]] = []
        meal_clock = {
            "早餐": ["07:48:00", "07:55:00"],
            "午餐": ["12:18:00", "12:26:00"],
            "晚餐": ["18:32:00", "19:05:00"],
            "加餐": ["15:18:00", "21:10:00"],
        }

        for time_slot, item in zip(meal_clock["早餐"], breakfast):
            items.append(
                {
                    "name": item[0],
                    "value": float(item[1]),
                    "time": time_slot,
                    "meal_type": "早餐",
                    "source": "showcase_demo",
                }
            )
        for time_slot, item in zip(meal_clock["午餐"], lunch):
            items.append(
                {
                    "name": item[0],
                    "value": float(item[1]),
                    "time": time_slot,
                    "meal_type": "午餐",
                    "source": "showcase_demo",
                }
            )
        for time_slot, item in zip(meal_clock["晚餐"], dinner):
            items.append(
                {
                    "name": item[0],
                    "value": float(item[1]),
                    "time": time_slot,
                    "meal_type": "晚餐",
                    "source": "showcase_demo",
                }
            )
        for time_slot, item in zip(meal_clock["加餐"], snack):
            items.append(
                {
                    "name": item[0],
                    "value": float(item[1]),
                    "time": time_slot,
                    "meal_type": "加餐",
                    "source": "showcase_demo",
                }
            )

        payload[day.isoformat()] = items

    return payload


def build_showcase_weekly_reports(base_date: date, data_root: Path) -> list[dict[str, Any]]:
    reports: list[dict[str, Any]] = []
    for week_index in range(SHOWCASE_WEEKLY_REPORT_COUNT):
        current_week_day = base_date - timedelta(days=7 * week_index)
        week_begin = current_week_day - timedelta(days=current_week_day.weekday())
        week_end = week_begin + timedelta(days=6)
        materials = build_materials(data_root, week_begin, week_end)
        reports.append(
            {
                "id": f"{SHOWCASE_PREFIX}weekly-{week_begin.isoformat()}",
                "type": "weekly",
                "report_type": "weekly",
                "report_date": base_date.isoformat(),
                "period": f"{week_begin.isoformat()} ~ {week_end.isoformat()}",
                "start_date": week_begin.isoformat(),
                "end_date": week_end.isoformat(),
                "source_range": {
                    "start": week_begin.isoformat(),
                    "end": week_end.isoformat(),
                },
                "content": build_periodic_content(
                    f"周报：{week_begin.isoformat()} ~ {week_end.isoformat()}",
                    materials,
                ),
                "generated_at": f"{base_date.isoformat()}T21:{30 + week_index:02d}:00",
                "materials": materials,
                "raw_stats": {
                    "account": materials["account"]["summary"],
                    "schedule": materials["schedule"]["summary"],
                    "diet": materials["diet"]["summary"],
                    "location": materials["location"]["summary"],
                },
            }
        )
    return reports


def build_showcase_monthly_reports(base_date: date, data_root: Path) -> list[dict[str, Any]]:
    reports: list[dict[str, Any]] = []
    cursor = month_start(base_date)
    for month_index in range(SHOWCASE_MONTHLY_REPORT_COUNT):
        period_start = cursor
        period_end = next_month_start(period_start) - timedelta(days=1)
        materials = build_materials(data_root, period_start, period_end)
        reports.append(
            {
                "id": f"{SHOWCASE_PREFIX}monthly-{period_start.isoformat()}",
                "type": "monthly",
                "report_type": "monthly",
                "report_date": base_date.isoformat(),
                "period": period_start.strftime("%Y-%m"),
                "start_date": period_start.isoformat(),
                "end_date": period_end.isoformat(),
                "source_range": {
                    "start": period_start.isoformat(),
                    "end": period_end.isoformat(),
                },
                "content": build_periodic_content(
                    f"月报：{period_start.strftime('%Y-%m')}",
                    materials,
                ),
                "generated_at": f"{base_date.isoformat()}T21:{40 + month_index:02d}:00",
                "materials": materials,
                "raw_stats": {
                    "account": materials["account"]["summary"],
                    "schedule": materials["schedule"]["summary"],
                    "diet": materials["diet"]["summary"],
                    "location": materials["location"]["summary"],
                },
            }
        )
        cursor = previous_month_start(period_start)
    return reports


def seed_reports(data_root: Path, base_date: date) -> dict[str, Any]:
    daily_path = data_root / "daily_reports.json"
    weekly_path = data_root / "periodic_reports" / "weekly_reports.json"
    monthly_path = data_root / "periodic_reports" / "monthly_reports.json"

    daily_seed: list[dict[str, Any]] = []
    for offset in range(SHOWCASE_DAILY_REPORT_DAYS - 1, -1, -1):
        day = base_date - timedelta(days=offset)
        materials = build_materials(data_root, day, day)
        daily_seed.append(build_daily_report(day, materials))

    weekly_seed = build_showcase_weekly_reports(base_date, data_root)
    monthly_seed = build_showcase_monthly_reports(base_date, data_root)

    write_json(daily_path, merge_reports_by_key(load_json(daily_path, []), daily_seed, "report_date"))
    write_json(weekly_path, merge_reports_by_key(load_json(weekly_path, []), weekly_seed, "period"))
    write_json(monthly_path, merge_reports_by_key(load_json(monthly_path, []), monthly_seed, "period"))

    return {
        "daily_reports": len(daily_seed),
        "weekly_reports": len(weekly_seed),
        "monthly_reports": len(monthly_seed),
        "daily_path": str(daily_path),
        "weekly_path": str(weekly_path),
        "monthly_path": str(monthly_path),
        "weekly_periods": [item["period"] for item in weekly_seed],
        "monthly_periods": [item["period"] for item in monthly_seed],
    }


def upsert_graph_entities(data_root: Path, base_date: date) -> dict[str, Any]:
    graph_root = data_root / "graphbase"
    graph_root.mkdir(parents=True, exist_ok=True)
    db = TinyDB(graph_root / "knowledge_base.json")
    entities = db.table("entities")
    attributes = db.table("attributes")
    relationships = db.table("relationships")
    semantic_facts = db.table("memory_facts")

    entity_specs = [
        {
            "id": "showcase_project",
            "name": "OpenMagnolia 项目",
            "category": "organization",
            "reference_weight": 1.8,
            "attention_level": 4.8,
            "attributes": {
                "relationship_type": "主项目",
                "category": "AI 信息管理系统",
                "location": "桌面端与移动端联动",
                "sentiment": "focused",
            },
        },
        {
            "id": "showcase_preparation",
            "name": "项目展示准备",
            "category": "event",
            "reference_weight": 1.7,
            "attention_level": 4.6,
            "attributes": {
                "importance": "high",
                "outcome": "展示链路稳定",
                "duration": "2 weeks",
                "category": "showcase",
            },
        },
        {
            "id": "showcase_desktop_debug",
            "name": "桌面端联调",
            "category": "event",
            "reference_weight": 1.5,
            "attention_level": 4.4,
            "attributes": {
                "importance": "high",
                "outcome": "Electron 与后端协同可用",
                "duration": "3 days",
                "category": "desktop",
            },
        },
        {
            "id": "showcase_workspace",
            "name": "文件工作区",
            "category": "item",
            "reference_weight": 1.45,
            "attention_level": 4.2,
            "attributes": {
                "usage_frequency": "high",
                "satisfaction": "high",
                "condition": "active",
                "brand": "OpenMagnolia",
            },
        },
        {
            "id": "showcase_graph_panel",
            "name": "知识图谱面板",
            "category": "item",
            "reference_weight": 1.45,
            "attention_level": 4.2,
            "attributes": {
                "usage_frequency": "high",
                "satisfaction": "high",
                "condition": "demo_ready",
                "brand": "OpenMagnolia",
            },
        },
        {
            "id": "showcase_package",
            "name": "桌面端打包版",
            "category": "item",
            "reference_weight": 1.35,
            "attention_level": 4.0,
            "attributes": {
                "usage_frequency": "high",
                "condition": "ready",
                "purchase_date": base_date.isoformat(),
                "brand": "Electron",
            },
        },
        {
            "id": "showcase_mobile_entry",
            "name": "移动端轻入口",
            "category": "item",
            "reference_weight": 1.3,
            "attention_level": 3.9,
            "attributes": {
                "usage_frequency": "medium",
                "satisfaction": "stable",
                "condition": "active",
                "brand": "Android",
            },
        },
        {
            "id": "showcase_dataset",
            "name": "展示数据集",
            "category": "item",
            "reference_weight": 1.35,
            "attention_level": 4.1,
            "attributes": {
                "usage_frequency": "high",
                "satisfaction": "high",
                "condition": "fresh",
                "brand": "showcase",
            },
        },
        {
            "id": "showcase_room",
            "name": "答辩教室",
            "category": "location",
            "reference_weight": 1.2,
            "attention_level": 3.6,
            "attributes": {
                "purpose": "project_demo",
                "accessibility": "scheduled",
                "environment_score": "4.2",
                "visit_frequency": "planned",
            },
        },
        {
            "id": "showcase_owner",
            "name": "项目负责人",
            "category": "person",
            "reference_weight": 1.25,
            "attention_level": 3.8,
            "attributes": {
                "relationship": "owner",
                "contact_frequency": "daily",
                "sentiment": "focused",
                "common_interests": "工程实现,展示叙事",
            },
        },
        {
            "id": "showcase_demo_script",
            "name": "展示讲稿",
            "category": "item",
            "reference_weight": 1.3,
            "attention_level": 4.0,
            "attributes": {
                "usage_frequency": "high",
                "satisfaction": "stable",
                "condition": "iterating",
                "brand": "presentation",
            },
        },
        {
            "id": "showcase_kb_search",
            "name": "知识库检索展示",
            "category": "event",
            "reference_weight": 1.35,
            "attention_level": 4.1,
            "attributes": {
                "importance": "high",
                "outcome": "可现场回答项目与打包问题",
                "duration": "10 min",
                "category": "knowledge_search",
            },
        },
        {
            "id": "showcase_runtime_folder",
            "name": "桌面端运行时目录",
            "category": "item",
            "reference_weight": 1.25,
            "attention_level": 3.9,
            "attributes": {
                "usage_frequency": "medium",
                "satisfaction": "high",
                "condition": "documented",
                "brand": "runtime",
            },
        },
    ]

    entity_query = Query()
    entity_doc_ids: dict[str, int] = {}
    entity_upserts = 0
    attribute_upserts = 0
    now_iso = f"{base_date.isoformat()}T21:10:00"

    for spec in entity_specs:
        existing = entities.get(entity_query.name == spec["name"])
        payload = {
            "id": spec["id"],
            "name": spec["name"],
            "category": spec["category"],
            "reference_weight": spec["reference_weight"],
            "attention_level": spec["attention_level"],
            "created_at": existing.get("created_at") if existing else now_iso,
            "last_mentioned_at": now_iso,
            "mention_count": max(int(existing.get("mention_count", 1)) if existing else 1, 3),
        }
        if existing:
            entities.update(payload, doc_ids=[existing.doc_id])
            doc_id = existing.doc_id
        else:
            doc_id = entities.insert(payload)
        entity_doc_ids[spec["name"]] = doc_id
        entity_upserts += 1

        for attr_name, attr_value in spec["attributes"].items():
            attr_query = Query()
            existing_attr = attributes.get(
                (attr_query.entity_id == doc_id) & (attr_query.name == attr_name)
            )
            attr_payload = {
                "entity_id": doc_id,
                "name": attr_name,
                "value": str(attr_value),
                "created_at": now_iso,
            }
            if existing_attr:
                attributes.update(attr_payload, doc_ids=[existing_attr.doc_id])
            else:
                attributes.insert(attr_payload)
            attribute_upserts += 1

    relationship_specs = [
        ("项目负责人", "OpenMagnolia 项目", "part_of", 1.1),
        ("项目展示准备", "OpenMagnolia 项目", "part_of", 1.2),
        ("桌面端联调", "项目展示准备", "part_of", 1.1),
        ("文件工作区", "OpenMagnolia 项目", "part_of", 1.0),
        ("知识图谱面板", "OpenMagnolia 项目", "part_of", 1.0),
        ("移动端轻入口", "OpenMagnolia 项目", "part_of", 1.0),
        ("展示数据集", "项目展示准备", "part_of", 1.1),
        ("桌面端联调", "桌面端打包版", "causes", 0.9),
        ("答辩教室", "项目展示准备", "paired_with", 0.8),
        ("文件工作区", "知识图谱面板", "paired_with", 0.8),
        ("展示讲稿", "项目展示准备", "part_of", 0.9),
        ("知识库检索展示", "项目展示准备", "part_of", 0.9),
        ("桌面端运行时目录", "桌面端打包版", "part_of", 0.9),
        ("知识库检索展示", "知识图谱面板", "paired_with", 0.8),
        ("展示讲稿", "OpenMagnolia 项目", "part_of", 0.8),
    ]

    relation_query = Query()
    relation_upserts = 0
    for source_name, target_name, relation_type, weight in relationship_specs:
        source_id = entity_doc_ids[source_name]
        target_id = entity_doc_ids[target_name]
        existing = relationships.get(
            (relation_query.source_id == source_id)
            & (relation_query.target_id == target_id)
            & (relation_query.relation_type == relation_type)
        )
        payload = {
            "source_id": source_id,
            "target_id": target_id,
            "relation_type": relation_type,
            "weight": weight,
            "created_at": now_iso,
        }
        if existing:
            relationships.update(payload, doc_ids=[existing.doc_id])
        else:
            relationships.insert(payload)
        relation_upserts += 1

    fact_specs = [
        (
            "OpenMagnolia 项目",
            "当前阶段",
            "项目展示准备与桌面端打包收口",
            "OpenMagnolia 当前正在做展示链路稳定、数据补全和桌面端打包收口。",
            ["OpenMagnolia 项目", "项目展示准备", "桌面端打包版"],
        ),
        (
            "桌面端演示",
            "展示重点",
            "任务模式、文件工作区、知识图谱、日报周报",
            "桌面端展示时重点讲任务模式、文件工作区、知识图谱面板和日报周报。",
            ["OpenMagnolia 项目", "文件工作区", "知识图谱面板"],
        ),
        (
            "移动端轻入口",
            "当前定位",
            "轻量查看通知与文件操作入口",
            "移动端当前更适合作为轻量入口，负责通知查看、文件获取、上传和下载。",
            ["移动端轻入口"],
        ),
        (
            "展示数据集",
            "覆盖模块",
            "日程、账目、饮食、知识图谱、知识库检索",
            "这批展示数据覆盖日程、账目、饮食、知识图谱和知识库检索，确保前端面板和知识检索都有内容。",
            ["展示数据集", "项目展示准备", "知识库检索展示"],
        ),
        (
            "桌面端运行时",
            "数据目录",
            "%APPDATA%/chat-vue/runtime/data",
            "桌面端打包后实际持久化数据目录位于 %APPDATA%/chat-vue/runtime/data。",
            ["桌面端打包版", "桌面端运行时目录"],
        ),
        (
            "桌面端运行时",
            "关键子目录",
            "data、logs、docker、config/desktop.env",
            "桌面端运行时关键目录包括 runtime/data、runtime/logs、runtime/docker 和 runtime/config/desktop.env。",
            ["桌面端打包版", "桌面端运行时目录"],
        ),
        (
            "文件工作区",
            "展示价值",
            "任务结果沉淀为可归档、可搜索、可复用的资料",
            "文件工作区的展示价值在于把任务结果沉淀为可归档、可搜索、可复用的资料。",
            ["文件工作区"],
        ),
        (
            "知识图谱面板",
            "展示价值",
            "把近期事实、节点和关系结构化可视化",
            "知识图谱面板负责把近期事实、节点和关系做成可视化结构，便于讲解系统记忆能力。",
            ["知识图谱面板"],
        ),
        (
            "答辩演示",
            "叙事顺序",
            "任务执行到文件沉淀，再到移动端和知识图谱",
            "答辩演示建议按任务执行、专题流程、文件工作区、移动端轻入口、知识图谱的顺序展开。",
            ["项目展示准备", "文件工作区", "移动端轻入口", "知识图谱面板"],
        ),
        (
            "知识库检索展示",
            "典型问题",
            "项目是什么、展示数据在哪、桌面端如何带着运行时数据迁移",
            "知识库检索展示建议准备三类问题：项目定位、展示数据来源、桌面端带运行时数据迁移方式。",
            ["知识库检索展示", "桌面端运行时目录", "展示数据集"],
        ),
        (
            "展示讲稿",
            "当前状态",
            "已压缩为三到五分钟版本并保留问答扩展点",
            "展示讲稿已经压缩为三到五分钟版本，同时保留项目结构、知识库检索和打包说明的问答扩展点。",
            ["展示讲稿", "项目展示准备"],
        ),
    ]

    fact_query = Query()
    fact_upserts = 0
    for subject, predicate, value, text, refs in fact_specs:
        key = normalize_fact_key(subject, predicate, value)
        payload = {
            "normalized_key": key,
            "subject": subject,
            "predicate": predicate,
            "value": value,
            "text": text,
            "fact_type": "fact",
            "state": "confirmed",
            "entity_refs": refs,
            "updated_at": now_iso,
        }
        existing = semantic_facts.get(fact_query.normalized_key == key)
        if existing:
            semantic_facts.update(payload, doc_ids=[existing.doc_id])
        else:
            semantic_facts.insert(payload)
        fact_upserts += 1

    return {
        "graph_file": str(graph_root / "knowledge_base.json"),
        "entities_upserted": entity_upserts,
        "attributes_upserted": attribute_upserts,
        "relations_upserted": relation_upserts,
        "semantic_facts_upserted": fact_upserts,
    }


def seed_knowledge_bases(data_root: Path, base_date: date) -> dict[str, Any]:
    registry_path = data_root / "kb_registry.json"
    kb_root = data_root / "knowledge_bases"
    agents_path = data_root / "agents.json"

    kb_items = [
        {
            "kb_id": "showcase_project_overview",
            "kb_name": "项目展示总览",
            "kb_description": "用于展示项目定位、核心能力和答辩时的主叙事。",
            "category": "项目展示",
            "collection_name": "kb_showcase_project_overview",
            "embedding_dim": 768,
            "model_name": "BAAI/bge-base-zh",
            "weight": 1.2,
            "status": "active",
            "content_lines": [
                "OpenMagnolia 的定位不是单纯会聊天的智能体，而是结合任务执行与信息沉淀的信息管理系统。",
                "桌面端展示时优先讲主流程任务处理、专题流程、文件工作区、移动端轻入口和知识图谱。",
                "项目展示里最容易让老师快速理解价值的部分，是任务结果能继续沉淀成文件、知识和可检索资料。",
                "演示节奏建议控制在三到五分钟，先走主路径，再留出一到两个问答扩展点。",
                f"当前这一版展示数据以 {base_date.isoformat()} 为锚点，覆盖最近两周的日程、账目、饮食和报告。",
            ],
        },
        {
            "kb_id": "showcase_packaging_runtime",
            "kb_name": "桌面端打包与运行时",
            "kb_description": "说明 Electron 打包、运行时目录和跨机器迁移方式。",
            "category": "运行部署",
            "collection_name": "kb_showcase_packaging_runtime",
            "embedding_dim": 768,
            "model_name": "BAAI/bge-base-zh",
            "weight": 1.15,
            "status": "active",
            "content_lines": [
                "Electron 桌面端的安装包只包含程序壳层、前端产物、Python 运行时和后端资源，不自动携带当前机器的 runtime 数据。",
                "桌面端实际持久化目录位于 %APPDATA%/chat-vue/runtime，关键子目录包含 data、logs、docker 和 config/desktop.env。",
                "如果要带着当前展示数据迁移到另一台机器，除了安装包，还需要打包 runtime/data 相关内容。",
                "这次展示数据同步脚本已经覆盖 account_data.db、diet、daily_reports、periodic_reports、graphbase、knowledge_bases 等目录。",
                "对外交付时可以同时保留安装包、可点击包和运行时迁移包，分别满足安装、直接运行和跨机恢复三种场景。",
            ],
        },
        {
            "kb_id": "showcase_demo_dataset_notes",
            "kb_name": "展示数据说明",
            "kb_description": "说明展示数据的来源、模块覆盖和适合现场演示的提问方向。",
            "category": "项目展示",
            "collection_name": "kb_showcase_demo_dataset_notes",
            "embedding_dim": 768,
            "model_name": "BAAI/bge-base-zh",
            "weight": 1.05,
            "status": "active",
            "content_lines": [
                "这一组展示数据主要覆盖日程、账目、饮食、日报周报、知识图谱和知识库检索。",
                "前端面板偏向读取今天、最近一周和当月，所以展示数据需要落在靠近当前日期的位置。",
                "知识图谱展示适合强调节点、关系和语义事实；知识库检索展示适合回答项目介绍、打包方式和展示数据来源。",
                "账目与饮食数据采用较轻的真实日常节奏，不追求夸张波动，而是强调连贯性和可解释性。",
                "展示时可以直接询问：项目是什么、最近在准备什么、桌面端数据保存在哪里、迁移时要带哪些目录。",
            ],
        },
    ]

    registry = load_json(registry_path, {})
    if not isinstance(registry, dict):
        registry = {}

    written_kbs = 0
    for item in kb_items:
        category = str(item["category"])
        current_items = registry.get(category)
        if not isinstance(current_items, list):
            current_items = []
        current_items = [kb for kb in current_items if str(kb.get("kb_id") or "") != item["kb_id"]]
        current_items.append(
            {
                "kb_id": item["kb_id"],
                "kb_name": item["kb_name"],
                "kb_description": item["kb_description"],
                "collection_name": item["collection_name"],
                "embedding_dim": item["embedding_dim"],
                "model_name": item["model_name"],
                "weight": item["weight"],
                "status": item["status"],
                "category": category,
            }
        )
        current_items.sort(key=lambda kb: str(kb.get("kb_id") or ""))
        registry[category] = current_items

        kb_dir = kb_root / item["kb_id"]
        kb_dir.mkdir(parents=True, exist_ok=True)
        (kb_dir / "content.txt").write_text("\n".join(item["content_lines"]) + "\n", encoding="utf-8")
        written_kbs += 1

    write_json(registry_path, registry)

    updated_agents = 0
    if agents_path.exists():
        agents = load_json(agents_path, [])
        if isinstance(agents, list):
            bindings = {
                "manager-project": [
                    {"kb_id": "showcase_project_overview", "weight": 1.0},
                    {"kb_id": "showcase_packaging_runtime", "weight": 0.95},
                    {"kb_id": "showcase_demo_dataset_notes", "weight": 0.9},
                ],
                "manager-strategy": [
                    {"kb_id": "showcase_project_overview", "weight": 0.95},
                    {"kb_id": "showcase_demo_dataset_notes", "weight": 0.9},
                ],
            }
            for agent in agents:
                agent_id = str(agent.get("id") or "")
                extra_items = bindings.get(agent_id)
                if not extra_items:
                    continue
                current = agent.get("knowledgeBases")
                if not isinstance(current, list):
                    current = []
                by_id = {str(item.get("kb_id") or ""): item for item in current if isinstance(item, dict)}
                for item in extra_items:
                    by_id[item["kb_id"]] = item
                agent["knowledgeBases"] = list(by_id.values())
                updated_agents += 1
            write_json(agents_path, agents)

    return {
        "registry_path": str(registry_path),
        "knowledge_base_root": str(kb_root),
        "written_kbs": written_kbs,
        "categories": sorted(registry.keys()),
        "updated_agents": updated_agents,
    }


def main() -> None:
    args = parse_args()
    data_root = Path(args.data_root).expanduser().resolve()
    base_date = parse_date(args.base_date) if str(args.base_date).strip() else date.today()
    data_root.mkdir(parents=True, exist_ok=True)

    schedule_summary = seed_schedules(data_root, base_date)
    account_summary = seed_account_data(data_root, base_date)
    diet_summary = seed_diet_data(data_root, base_date)
    report_summary = seed_reports(data_root, base_date)
    graph_summary = upsert_graph_entities(data_root, base_date)
    kb_summary = seed_knowledge_bases(data_root, base_date)

    print(
        json.dumps(
            {
                "base_date": base_date.isoformat(),
                "data_root": str(data_root),
                "schedules": schedule_summary,
                "account": account_summary,
                "diet": diet_summary,
                "reports": report_summary,
                "graph": graph_summary,
                "knowledge_bases": kb_summary,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
