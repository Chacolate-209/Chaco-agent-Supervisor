"""Day-end LLM structuring: OCR packs → account_data / diet records."""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from typing import Any, Dict, List, Tuple

from server.app.core_tool.core.chat_llm import Chat_llm_raw
from server.app.core_tool.core.main_manager.SQLite_manage import init_db, insert_account_record
from server.app.core_tool.services.diet_utils import add_diet_record
from server.app.core_tool.services.life_events.ocr import event_body_text, format_bounded_ocr_pack

logger = logging.getLogger(__name__)

try:
    init_db()
except Exception:
    pass

STRUCTURE_PROMPT = """你是个人生活记录整理器。输入包含两类材料：
- <<<IMAGE ...>>>：截图/照片 OCR 文本
- <<<NOTE ...>>>：用户手写的时间轴/速记文本（可能带 time 时段）

请整理成可入库的结构化记录。只输出一个 JSON 对象（不要 markdown），格式：
{
  "accounts": [
    {
      "name": "分类或商户",
      "bz": "备注",
      "type": 0,
      "money": 0.0,
      "year": 2026,
      "month": 7,
      "day": 16,
      "source_item_ids": ["条目id"]
    }
  ],
  "diet": [
    {
      "name": "食物名",
      "date": "YYYY-MM-DD",
      "time": "HH:MM:SS",
      "meal_type": "breakfast|lunch|dinner|snack|unknown",
      "source_item_ids": ["条目id"]
    }
  ],
  "notes": [
    {
      "summary": "无法归入账目/饮食但有价值的一句话（含偏好/约束线索可写在这里）",
      "source_item_ids": ["条目id"]
    }
  ]
}

规则：
1. type: 0=支出, 1=收入。金额 money 必须是数字；账目金额禁止编造，文本没有金额就不要造 accounts。
2. 优先提取支付/账单/订单金额到 accounts；餐食/食物到 diet。
3. 饮食只记录食物/餐食名称、日期、时间和可判断的餐别；不要估算或输出热量、营养、份量。
4. 每条记录尽量带 source_item_ids，对应 <<<IMAGE id="...">>> 或 <<<NOTE id="...">>> 的 id。
5. 日期不确定时使用事件日 event_date；NOTE 的 time 字段可映射到 diet.time。
6. 账目大额数字不要编造；看不清可省略该账目条。
7. 无有效结构化内容时返回空数组，不要编造商户/金额。
8. 风景/无文字图可忽略或只放 notes。
9. 纯日记/时段叙事（如「下午在图书馆改论文」）若无账无食，写入 notes.summary，不要硬造金额。
10. 明确忌口/过敏/不要… 或 喜欢/常… 类句子写入 notes，便于后续偏好观测（不要直接当长期事实写入）。
"""


def _parse_jsonish(text: str) -> Any:
    raw = str(text or "").strip()
    if not raw:
        return {}
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        match = re.search(r"\{[\s\S]*\}", raw)
        if match:
            try:
                return json.loads(match.group(0))
            except json.JSONDecodeError:
                pass
    return {}


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def structure_day_items(event_date: str, items: List[Dict[str, Any]]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    Run LLM structure on OCR-ready items for one day.
    Returns (parsed_payload, apply_stats).
    """
    if not items:
        return {"accounts": [], "diet": [], "notes": []}, {
            "accounts_written": 0,
            "diet_written": 0,
            "notes": 0,
            "skipped": True,
        }

    pack = format_bounded_ocr_pack(items)
    text_notes = 0
    image_like = 0
    for it in items:
        media = str((it or {}).get("media_path") or "").strip()
        if media:
            image_like += 1
        elif event_body_text(it or {}):
            text_notes += 1
        else:
            image_like += 1
    user_message = (
        f"event_date={event_date}\n"
        f"item_count={len(items)} image_like={image_like} text_notes={text_notes}\n\n"
        f"{pack}"
    )

    raw = Chat_llm_raw(message=user_message, prompt=STRUCTURE_PROMPT, flag=0)
    parsed = _parse_jsonish(raw)
    if not isinstance(parsed, dict):
        logger.warning("life structure: non-dict LLM output for %s", event_date)
        parsed = {}

    accounts = parsed.get("accounts") if isinstance(parsed.get("accounts"), list) else []
    diet = parsed.get("diet") if isinstance(parsed.get("diet"), list) else []
    notes = parsed.get("notes") if isinstance(parsed.get("notes"), list) else []

    year_default, month_default, day_default = _split_date(event_date)
    accounts_written = 0
    diet_written = 0

    for row in accounts:
        if not isinstance(row, dict):
            continue
        money = _safe_float(row.get("money", row.get("amount")), 0.0)
        name = str(row.get("name") or row.get("merchant") or row.get("category") or "未分类").strip()
        if money == 0.0 and not str(row.get("bz") or "").strip():
            # allow zero only if clearly income/expense with name; still insert if money non-zero
            if not name or name == "未分类":
                continue
        year = _safe_int(row.get("year"), year_default)
        month = _safe_int(row.get("month"), month_default)
        day = _safe_int(row.get("day"), day_default)
        record_type = _safe_int(row.get("type"), 0)
        if record_type not in (0, 1):
            record_type = 0
        payload = {
            "name": name[:80],
            "bz": str(row.get("bz") or row.get("note") or "")[:200],
            "year": year,
            "month": month,
            "day": day,
            "type": record_type,
            "money": abs(money),
        }
        try:
            if insert_account_record(payload):
                accounts_written += 1
        except Exception as exc:
            logger.warning("insert account failed: %s", exc)

    for row in diet:
        if not isinstance(row, dict):
            continue
        food_name = str(row.get("name") or row.get("food") or "").strip()
        if not food_name:
            continue
        date_str = str(row.get("date") or event_date).strip()[:10] or event_date
        time_str = str(row.get("time") or datetime.now().strftime("%H:%M:%S")).strip()
        if len(time_str) == 5:
            time_str = f"{time_str}:00"
        try:
            if add_diet_record(
                food_name[:80],
                date_str=date_str,
                time_str=time_str,
                meal_type=str(row.get("meal_type") or "unknown"),
                source="life_structure",
            ):
                diet_written += 1
        except Exception as exc:
            logger.warning("insert diet failed: %s", exc)

    note_count = sum(1 for row in notes if isinstance(row, dict) and str(row.get("summary") or "").strip())

    stats = {
        "accounts_written": accounts_written,
        "diet_written": diet_written,
        "notes": note_count,
        "skipped": False,
        "raw_preview": str(raw or "")[:400],
    }
    return {
        "accounts": accounts,
        "diet": diet,
        "notes": notes,
    }, stats


def _split_date(event_date: str) -> Tuple[int, int, int]:
    try:
        parts = datetime.strptime(event_date[:10], "%Y-%m-%d")
        return parts.year, parts.month, parts.day
    except Exception:
        now = datetime.now()
        return now.year, now.month, now.day
