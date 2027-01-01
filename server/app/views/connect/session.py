"""Mobile/session endpoints: daily reports, thresholds, mood, memos.

The shared schedule / SSE routes live in ``food.py``; this module must not
re-register them (duplicate decorators break app construction).
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from quart import jsonify, request

from server.app.core_tool.core.main_manager.schedule_manager import schedule_manager
from server.app.views.connect._common import (
    _append_schedule_tracking_record,
    _coerce_bool,
    _daily_report_report_date,
    _get_daily_refresh_manager,
    _load_daily_reports,
    _read_request_payload,
    _safe_float,
    mod,
    record_api_call,
)






def _normalized_thresholds(value: Any) -> dict:
    """One schema for the threshold config the mobile client edits."""
    current = dict(value or {})
    alerts = current.get("weather_alerts")
    if not isinstance(alerts, list):
        alerts = ["雨", "雪", "雷", "暴", "台风", "大风"]
    cleaned: list[str] = []
    for item in alerts:
        text = str(item or "").strip()
        if text and text not in cleaned:
            cleaned.append(text[:20])
    return {
        "version": 1,
        "daily_expense": max(0.0, _safe_float(current.get("daily_expense"), 200.0)),
        "weather_alerts": cleaned[:20],
        "time_trigger_enabled": _coerce_bool(current.get("time_trigger_enabled"), True),
    }


def _parse_completed_at(value: Any) -> str:
    """Accept ISO-8601 or the legacy local format; store a local ISO second."""
    text = str(value or "").strip()
    parsed: datetime | None = None
    if text:
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
                try:
                    parsed = datetime.strptime(text[: len(fmt) + 2].strip(), fmt)
                    break
                except ValueError:
                    continue
    if parsed is None:
        parsed = datetime.now()
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone().replace(tzinfo=None)
    return parsed.strftime("%Y-%m-%dT%H:%M:%S")


def _duration_seconds(value: Any) -> int | None:
    """Normalize ``duration``/``duration_seconds``; unknown values become None."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return max(0, int(value))
    text = str(value).strip()
    if text.lower() in {"unknown", "none", "null", "-"}:
        return None
    if text.isdigit():
        return int(text)
    if ":" in text:
        try:
            parts = [int(part) for part in text.split(":")]
        except ValueError:
            return None
        seconds = 0
        for part in parts:
            seconds = seconds * 60 + part
        return max(0, seconds)
    return None


@mod.route("/thresholds", methods=["GET"])
@record_api_call
def get_thresholds():
    try:
        manager = _get_daily_refresh_manager()
        return jsonify({"status": "success", "data": _normalized_thresholds(manager.thresholds)})
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 500




@mod.route("/thresholds", methods=["POST"])
@record_api_call
async def save_thresholds():
    try:
        data = await _read_request_payload()
        if not isinstance(data, dict):
            return jsonify({"status": "error", "message": "Invalid thresholds payload"}), 400

        manager = _get_daily_refresh_manager()
        updated = _normalized_thresholds(manager.thresholds)
        changed = False

        if "daily_expense" in data:
            value = _safe_float(data.get("daily_expense"), 0.0)
            if value < 0:
                return jsonify({"status": "error", "message": "daily_expense must be >= 0"}), 400
            updated["daily_expense"] = value
            changed = True

        if "weather_alerts" in data:
            alerts = data.get("weather_alerts")
            if not isinstance(alerts, list):
                return jsonify({"status": "error", "message": "weather_alerts must be a list"}), 400
            cleaned: list[str] = []
            for item in alerts:
                text = str(item or "").strip()
                if text and text not in cleaned:
                    cleaned.append(text[:20])
                if len(cleaned) >= 20:
                    break
            updated["weather_alerts"] = cleaned
            changed = True

        if "time_trigger_enabled" in data:
            updated["time_trigger_enabled"] = _coerce_bool(data.get("time_trigger_enabled"))
            changed = True
            if not manager.save_mood_trigger_state(updated["time_trigger_enabled"]):
                return jsonify({"status": "error", "message": "Failed to save time trigger state"}), 500

        if not changed:
            return jsonify({"status": "error", "message": "No supported threshold fields provided"}), 400

        if not manager.save_thresholds(updated):
            return jsonify({"status": "error", "message": "Failed to save thresholds"}), 500

        return jsonify({"status": "success", "message": "Settings saved", "data": updated}), 200
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 500




@mod.route("/getDailyReport", methods=["GET"])
@record_api_call
async def get_daily_report():
    try:
        date_str = request.args.get("date") or datetime.now().strftime("%Y-%m-%d")
        reports = [report for report in _load_daily_reports() if _daily_report_report_date(report) == date_str]
        return jsonify({"status": "success", "data": reports})
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 500


@mod.route("/save_schedule_tracking", methods=["POST"])
@record_api_call
async def save_schedule_tracking():
    try:
        data = await _read_request_payload()
        if not isinstance(data, dict):
            return jsonify({"status": "error", "message": "Invalid payload"}), 400

        schedule_id = str(data.get("schedule_id") or "").strip()
        affair = str(data.get("affair") or "").strip()
        # New clients send duration_seconds (int); legacy clients send duration
        # as "unknown" or "HH:MM:SS" — both are normalized to seconds.
        seconds = _duration_seconds(
            data.get("duration_seconds")
            if "duration_seconds" in data
            else data.get("duration")
        )
        completed_at = _parse_completed_at(data.get("completed_at"))
        note = str(data.get("note") or "").strip() or None
        complete_schedule = _coerce_bool(data.get("complete_schedule"), True)
        source = str(data.get("source") or "client").strip()[:32] or "client"
        client_version = str(data.get("client_version") or "").strip()[:32]

        if schedule_id:
            linked = schedule_manager.get_by_id(schedule_id)
            if not linked:
                return jsonify({"status": "error", "message": "Schedule not found"}), 404
            if not affair:
                affair = str(linked.get("affairs") or "").strip()

        if not affair:
            return jsonify({"status": "error", "message": "Missing affair"}), 400

        duration_text = (
            f"{seconds // 3600:02d}:{(seconds % 3600) // 60:02d}:{seconds % 60:02d}"
            if seconds is not None
            else "unknown"
        )
        tracking_record = _append_schedule_tracking_record(
            {
                "schedule_id": schedule_id,
                "affair": affair,
                "duration": duration_text,
                "duration_seconds": seconds,
                "completed_at": completed_at,
                "note": note,
                "source": source,
                "client_version": client_version,
            }
        )

        completed_schedule = None
        if schedule_id and complete_schedule:
            completed_schedule = schedule_manager.mark_completed(schedule_id)

        return (
            jsonify(
                {
                    "status": "success",
                    "message": "Schedule tracking saved",
                    "data": {
                        "schedule_tracking_id": tracking_record.get("id"),
                        "tracking": tracking_record,
                        "schedule_completed": bool(completed_schedule),
                        "schedule": completed_schedule,
                    },
                }
            ),
            200,
        )
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 500






