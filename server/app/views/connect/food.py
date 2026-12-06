"""Connect routes: personal schedules, schedule SSE, and account reads.

Food/diet analysis endpoints were removed: no client called them and their
write path had been dead for a while.  Life-event capture lives on
``/api/life/*``; structured account reads stay here for the mobile client.
"""
from __future__ import annotations

import uuid

from quart import jsonify, request

from server.app.core_tool.core.main_manager.SQLite_manage import (
    get_account_record,
    get_account_statistics,
)
from server.app.core_tool.core.main_manager.schedule_manager import schedule_manager, schedule_now
from server.app.core_tool.core.main_manager.schedule_service import create_schedule_from_payload
from server.app.views.connect._common import (
    _build_sse_response,
    _event_stream,
    _get_daily_refresh_manager,
    _parse_date,
    _read_request_payload,
    _safe_float,
    _safe_int,
    mod,
    record_api_call,
)


@mod.route("/", methods=["GET"])
def message_get():
    return "Chat Get!"


@mod.route("/receive_data", methods=["POST"])
@record_api_call
async def save_schedule():
    try:
        data = await _read_request_payload()
        if not isinstance(data, dict):
            data = {}
        result = create_schedule_from_payload(
            data,
            current_input=str(data.get("text") or data.get("affairs") or ""),
            default_source="manual",
        )
        return jsonify({"status": "success", "message": "Schedule saved successfully", "data": result}), 200
    except ValueError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 500


@mod.route("/schedules", methods=["GET"])
async def get_schedules():
    try:
        return jsonify({"status": "success", "data": schedule_manager.list_all()})
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 500


@mod.route("/schedule/<schedule_id>", methods=["PUT"])
@record_api_call
async def update_schedule(schedule_id):
    try:
        data = await _read_request_payload()
        if not isinstance(data, dict):
            return jsonify({"status": "error", "message": "Invalid schedule payload"}), 400
        result = schedule_manager.update(schedule_id, data)
        if result:
            return jsonify({"status": "success", "message": "Schedule updated", "data": result}), 200
        return jsonify({"status": "error", "message": "Schedule not found"}), 404
    except ValueError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 500




@mod.route("/schedule/<schedule_id>/complete", methods=["POST"])
@record_api_call
async def complete_schedule(schedule_id):
    try:
        result = schedule_manager.mark_completed(schedule_id)
        if result:
            return jsonify({"status": "success", "message": "Schedule completed", "data": result}), 200
        return jsonify({"status": "error", "message": "Schedule not found"}), 404
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 500


@mod.route("/schedule/<schedule_id>/cancel", methods=["POST"])
@record_api_call
async def cancel_schedule(schedule_id):
    try:
        result = schedule_manager.mark_cancelled(schedule_id)
        if result:
            return jsonify({"status": "success", "message": "Schedule cancelled", "data": result}), 200
        return jsonify({"status": "error", "message": "Schedule not found"}), 404
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 500


@mod.route("/schedule/<schedule_id>/retry", methods=["POST"])
@record_api_call
async def retry_schedule(schedule_id):
    try:
        result = schedule_manager.retry_agent(schedule_id)
        if result:
            return jsonify({"status": "success", "message": "Schedule queued for retry", "data": result}), 200
        return jsonify({"status": "error", "message": "Only failed agent schedules can be retried"}), 409
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 500


@mod.route("/schedules/overview", methods=["GET"])
@record_api_call
def get_schedule_overview():
    """Phone-shaped schedule list: today / upcoming / overdue, with last wake."""
    try:
        from datetime import timedelta

        from server.app.core_tool.core.main_manager.schedule_runs import list_runs

        days = max(1, min(_safe_int(request.args.get("days"), 14), 60))
        now = schedule_now()
        today = now.strftime("%Y-%m-%d")
        horizon = (now + timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
        now_text = now.strftime("%Y-%m-%d %H:%M:%S")

        latest_wake: dict[str, dict] = {}
        for row in list_runs(limit=400, types=["wake", "wake_failed"]):
            key = str(row.get("schedule_id") or "").strip()
            if key:
                latest_wake[key] = row

        buckets: dict[str, list] = {"today": [], "upcoming": [], "overdue": []}
        for schedule in schedule_manager.list_all():
            date_text = str(schedule.get("date") or "").strip()
            if not date_text:
                continue
            status = str(schedule.get("status") or "pending")
            if date_text[:10] == today:
                bucket = "today"
            elif date_text > now_text:
                if date_text > horizon:
                    continue
                bucket = "upcoming"
            else:
                bucket = "overdue"

            run = latest_wake.get(str(schedule.get("id") or ""))
            last_wake = None
            if run:
                decision = run.get("decision") if isinstance(run.get("decision"), dict) else {}
                content = ""
                if isinstance(run.get("result"), dict):
                    content = str(run["result"].get("content") or "")
                last_wake = {
                    "at": run.get("at"),
                    "type": run.get("type"),
                    "outcome": run.get("outcome") or decision.get("outcome"),
                    "late_by_minutes": run.get("late_by_minutes"),
                    "message": (str(decision.get("user_message") or content)).strip()[:200],
                }

            buckets[bucket].append(
                {
                    "id": schedule.get("id"),
                    "date": date_text,
                    "affairs": schedule.get("affairs"),
                    "status": status,
                    "kind": schedule.get("kind"),
                    "action": schedule.get("action"),
                    "priority": schedule.get("priority"),
                    "repeat_type": schedule.get("repeat_type"),
                    "source": schedule.get("source"),
                    "is_wake": (
                        str(schedule.get("kind") or "") == "wake"
                        or str(schedule.get("action") or "") == "agent"
                    ),
                    "wake_why": schedule.get("wake_why"),
                    "wake_depth": int(schedule.get("wake_depth") or 0),
                    "last_wake": last_wake,
                }
            )

        for items in buckets.values():
            items.sort(key=lambda item: item.get("date") or "")
        return (
            jsonify(
                {
                    "status": "success",
                    "data": {
                        "now": now_text,
                        "today": buckets["today"],
                        "upcoming": buckets["upcoming"],
                        "overdue": buckets["overdue"],
                        "counts": {key: len(value) for key, value in buckets.items()},
                    },
                }
            ),
            200,
        )
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 500


@mod.route("/schedules/history", methods=["GET"])
@record_api_call
async def get_schedule_history():
    try:
        limit = _safe_int(request.args.get("limit"), 50)
        return jsonify({"status": "success", "data": schedule_manager.list_history(limit=max(limit, 1))})
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 500


@mod.route("/schedule/<schedule_id>/runs", methods=["GET"])
@record_api_call
async def get_schedule_runs(schedule_id):
    """Rounds and decisions of the wake chain this schedule belongs to."""
    try:
        from server.app.core_tool.core.main_manager.schedule_runs import runs_for_schedule

        limit = max(1, min(_safe_int(request.args.get("limit"), 60), 200))
        return jsonify(
            {"status": "success", "data": runs_for_schedule(schedule_id, limit=limit)}
        ), 200
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 500






@mod.route("/events")
async def sse():
    return _build_sse_response(
        _event_stream(
            get_message=_get_daily_refresh_manager().get_web_message,
            persist_history=True,
            heartbeat_every=3,
            sleep_seconds=0.1,
        )
    )


@mod.route("/schedule-events")
async def schedule_notice_sse():
    """Desktop schedule notices (top bar), independent from the chat stream."""
    return _build_sse_response(
        _event_stream(
            get_message=_get_daily_refresh_manager().get_schedule_notice,
            persist_history=False,
            heartbeat_every=5,
            sleep_seconds=0.5,
        )
    )


@mod.route("/mobile-events")
async def mobile_sse():
    manager = _get_daily_refresh_manager()
    requested_client_id = str(request.args.get("client_id") or "").strip()
    client_id = manager.register_client(
        requested_client_id or f"mobile_events_{uuid.uuid4().hex}",
        "mobile",
    )
    return _build_sse_response(
        _event_stream(
            get_message=lambda: manager.get_client_message(client_id),
            persist_history=False,
            heartbeat_every=5,
            sleep_seconds=1.0,
            on_close=lambda: manager.unregister_client(client_id),
        ),
        mobile=True,
    )






@mod.route("/account/daily-records", methods=["GET"])
def get_daily_account_records():
    try:
        date_str = request.args.get("date")
        if not date_str:
            return jsonify({"status": "error", "message": "Missing date parameter"}), 400

        date_obj = _parse_date(date_str)
        records = get_account_record(
            {"year": date_obj.year, "month": date_obj.month, "day": date_obj.day}
        )

        totals: dict[tuple[str, str], float] = {}
        total_income = 0.0
        total_expense = 0.0
        for record in records:
            _, name, _, _, _, _, _, record_type, money = record
            amount = _safe_float(money, 0.0)
            category = str(name or "未分类").strip() or "未分类"
            kind = "income" if _safe_int(record_type) == 1 else "expense"
            totals[(category, kind)] = totals.get((category, kind), 0.0) + amount
            if kind == "income":
                total_income += amount
            else:
                total_expense += amount

        # Pure data: colours and chart shape belong to the client.
        categories = [
            {"category": category, "type": kind, "amount": round(amount, 2)}
            for (category, kind), amount in sorted(
                totals.items(), key=lambda item: item[1], reverse=True
            )
        ]
        return (
            jsonify(
                {
                    "status": "success",
                    "data": {
                        "date": date_str,
                        "categories": categories,
                        "summary": {
                            "total_income": round(total_income, 2),
                            "total_expense": round(total_expense, 2),
                            "net_amount": round(total_income - total_expense, 2),
                        },
                    },
                }
            ),
            200,
        )
    except ValueError:
        return jsonify({"status": "error", "message": "Invalid date format"}), 400
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 500




@mod.route("/account/statistics", methods=["GET"])
async def get_account():
    try:
        start_date = request.args.get("start_date")
        end_date = request.args.get("end_date")
        if not start_date or not end_date:
            return jsonify({"status": "error", "message": "Missing start_date or end_date"}), 400

        start_date_obj = _parse_date(start_date)
        end_date_obj = _parse_date(end_date)
        if start_date_obj > end_date_obj:
            return jsonify({"status": "error", "message": "start_date must be before end_date"}), 400

        stats = get_account_statistics(start_date, end_date)
        raw_daily_stats = stats.get("daily_stats", {}) if isinstance(stats, dict) else {}

        daily_totals: dict[str, dict[str, float]] = {}
        if isinstance(raw_daily_stats, dict):
            for date_key, values in raw_daily_stats.items():
                if date_key not in daily_totals:
                    daily_totals[date_key] = {"income": 0.0, "expense": 0.0}
                if isinstance(values, dict):
                    daily_totals[date_key]["income"] += _safe_float(values.get("income"), 0.0)
                    daily_totals[date_key]["expense"] += _safe_float(values.get("expense"), 0.0)

        daily = [
            {"date": date_key, "income": values["income"], "expense": values["expense"]}
            for date_key, values in daily_totals.items()
        ]
        daily.sort(key=lambda item: item["date"])
        return jsonify(
            {
                "status": "success",
                "data": {
                    "start_date": start_date,
                    "end_date": end_date,
                    "daily": daily,
                },
            }
        )
    except ValueError:
        return jsonify({"status": "error", "message": "Invalid date format"}), 400
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 500









