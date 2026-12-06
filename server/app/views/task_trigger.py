from __future__ import annotations

import logging
import json

from quart import Blueprint, jsonify, request

from server.app.core_tool.core.execution_lanes import (
    RejectedExecutionError,
    build_rejected_execution_payload,
    run_workbench_call,
)
from server.app.extend_util.task_trigger import task_trigger_service

logger = logging.getLogger("TaskTriggerAPI")

task_trigger_bp = Blueprint("task_trigger", __name__, url_prefix="/api/task-triggers")


@task_trigger_bp.route("/triggers", methods=["GET"])
@task_trigger_bp.route("/triggers/", methods=["GET"])
async def list_triggers():
    try:
        return jsonify({"success": True, "triggers": task_trigger_service.list_triggers()}), 200
    except Exception as exc:
        logger.error("Failed to list task triggers: %s", exc)
        return jsonify({"success": False, "message": str(exc)}), 500


@task_trigger_bp.route("/triggers", methods=["POST"])
@task_trigger_bp.route("/triggers/", methods=["POST"])
async def create_trigger():
    try:
        payload = await request.get_json() or {}
        trigger = task_trigger_service.upsert_trigger(payload)
        return jsonify({"success": True, "trigger": trigger}), 200
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        logger.error("Failed to save task trigger: %s", exc)
        return jsonify({"success": False, "message": str(exc)}), 500


@task_trigger_bp.route("/triggers/<trigger_id>", methods=["PUT"])
@task_trigger_bp.route("/triggers/<trigger_id>/", methods=["PUT"])
async def update_trigger(trigger_id: str):
    try:
        payload = await request.get_json() or {}
        payload["id"] = trigger_id
        trigger = task_trigger_service.upsert_trigger(payload)
        return jsonify({"success": True, "trigger": trigger}), 200
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        logger.error("Failed to update task trigger: %s", exc)
        return jsonify({"success": False, "message": str(exc)}), 500


@task_trigger_bp.route("/triggers/<trigger_id>", methods=["DELETE"])
@task_trigger_bp.route("/triggers/<trigger_id>/", methods=["DELETE"])
async def delete_trigger(trigger_id: str):
    try:
        ok = task_trigger_service.delete_trigger(trigger_id)
        if not ok:
            return jsonify({"success": False, "message": "trigger not found"}), 404
        return jsonify({"success": True}), 200
    except Exception as exc:
        logger.error("Failed to delete task trigger: %s", exc)
        return jsonify({"success": False, "message": str(exc)}), 500


@task_trigger_bp.route("/events/webhook", methods=["POST"])
@task_trigger_bp.route("/events/webhook/", methods=["POST"])
async def ingest_webhook_event():
    try:
        payload = await request.get_json() or {}
        if bool(payload.get("synchronous", False)):
            result = await run_workbench_call(task_trigger_service.ingest_webhook_event, payload)
            return jsonify(result), 200
        result = task_trigger_service.ingest_webhook_event(payload)
        return jsonify(result), 200 if result.get("ignored") or result.get("deduplicated") else 202
    except RejectedExecutionError as exc:
        return jsonify(build_rejected_execution_payload(exc, message="Webhook event was accepted, but the workbench lane is busy.")), 503
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        logger.error("Failed to ingest webhook event: %s", exc)
        return jsonify({"success": False, "message": str(exc)}), 500


@task_trigger_bp.route("/events", methods=["GET"])
@task_trigger_bp.route("/events/", methods=["GET"])
async def list_events():
    try:
        limit = int(request.args.get("limit") or 50)
        events = task_trigger_service.list_events(
            trigger_id=str(request.args.get("trigger_id") or "").strip(),
            source_type=str(request.args.get("source_type") or "").strip(),
            platform=str(request.args.get("platform") or "").strip(),
            status=str(request.args.get("status") or "").strip(),
            limit=limit,
            sync=str(request.args.get("sync") or "1").strip() not in {"0", "false", "False"},
        )
        return jsonify({"success": True, "events": events}), 200
    except Exception as exc:
        logger.error("Failed to list task events: %s", exc)
        return jsonify({"success": False, "message": str(exc)}), 500


@task_trigger_bp.route("/events/<event_id>/confirm", methods=["POST"])
@task_trigger_bp.route("/events/<event_id>/confirm/", methods=["POST"])
async def confirm_event(event_id: str):
    try:
        payload = await request.get_json() or {}
        if bool(payload.get("synchronous", False)):
            result = await run_workbench_call(task_trigger_service.confirm_event, event_id, payload)
            return jsonify(result), 200
        result = task_trigger_service.confirm_event(event_id, payload)
        return jsonify(result), 202
    except RejectedExecutionError as exc:
        return jsonify(build_rejected_execution_payload(exc, message="Task event confirmation was accepted, but the workbench lane is busy.")), 503
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        logger.error("Failed to confirm task event: %s", exc)
        return jsonify({"success": False, "message": str(exc)}), 500


@task_trigger_bp.route("/deliveries", methods=["GET"])
@task_trigger_bp.route("/deliveries/", methods=["GET"])
async def list_deliveries():
    try:
        source_type = str(request.args.get("source_type") or "").strip()
        limit = int(request.args.get("limit") or 100)
        deliveries = task_trigger_service.list_deliveries(
            event_id=str(request.args.get("event_id") or "").strip(),
            trigger_id=str(request.args.get("trigger_id") or "").strip(),
            source_type=source_type,
            platform=str(request.args.get("platform") or "").strip(),
            status=str(request.args.get("status") or "").strip(),
            target=str(request.args.get("target") or "").strip(),
            limit=limit,
            sync=str(request.args.get("sync") or "1").strip() not in {"0", "false", "False"},
        )
        return jsonify({"success": True, "deliveries": deliveries}), 200
    except Exception as exc:
        logger.error("Failed to list output deliveries: %s", exc)
        return jsonify({"success": False, "message": str(exc)}), 500


@task_trigger_bp.route("/deliveries/<delivery_id>/mark-sent", methods=["POST"])
@task_trigger_bp.route("/deliveries/<delivery_id>/mark-sent/", methods=["POST"])
async def mark_delivery_sent(delivery_id: str):
    try:
        payload = await request.get_json() or {}
        result = task_trigger_service.mark_delivery_sent(delivery_id, payload)
        return jsonify(result), 200
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        logger.error("Failed to mark output delivery sent: %s", exc)
        return jsonify({"success": False, "message": str(exc)}), 500


@task_trigger_bp.route("/deliveries/<delivery_id>/mark-ready", methods=["POST"])
@task_trigger_bp.route("/deliveries/<delivery_id>/mark-ready/", methods=["POST"])
async def mark_delivery_ready(delivery_id: str):
    try:
        payload = await request.get_json() or {}
        result = task_trigger_service.mark_delivery_ready(delivery_id, payload)
        return jsonify(result), 200
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        logger.error("Failed to mark output delivery ready: %s", exc)
        return jsonify({"success": False, "message": str(exc)}), 500


@task_trigger_bp.route("/manual/trigger", methods=["POST"])
@task_trigger_bp.route("/manual/trigger/", methods=["POST"])
async def trigger_manual():
    try:
        payload = await request.get_json() or {}
        if bool(payload.get("synchronous", False)):
            result = await run_workbench_call(task_trigger_service.trigger_manual, payload)
            return jsonify(result), 200
        result = task_trigger_service.trigger_manual(payload)
        return jsonify(result), 200 if result.get("ignored") or result.get("deduplicated") else 202
    except RejectedExecutionError as exc:
        return jsonify(build_rejected_execution_payload(exc, message="Manual task event was accepted, but the workbench lane is busy.")), 503
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        logger.error("Failed to trigger manual task event: %s", exc)
        return jsonify({"success": False, "message": str(exc)}), 500


@task_trigger_bp.route("/schedule/tick", methods=["POST"])
@task_trigger_bp.route("/schedule/tick/", methods=["POST"])
async def tick_schedule():
    try:
        payload = await request.get_json() or {}
        if bool(payload.get("synchronous", False)):
            result = await run_workbench_call(task_trigger_service.scheduler_tick_from_payload, payload)
        else:
            result = task_trigger_service.scheduler_tick_from_payload(payload)
        return jsonify(result), 200
    except RejectedExecutionError as exc:
        return jsonify(build_rejected_execution_payload(exc, message="Schedule tick was accepted, but the workbench lane is busy.")), 503
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        logger.error("Failed to run task-trigger scheduler tick: %s", exc)
        return jsonify({"success": False, "message": str(exc)}), 500


@task_trigger_bp.route("/schedule/status", methods=["GET"])
@task_trigger_bp.route("/schedule/status/", methods=["GET"])
async def get_schedule_status():
    try:
        return jsonify(task_trigger_service.get_scheduler_status()), 200
    except Exception as exc:
        logger.error("Failed to get task-trigger scheduler status: %s", exc)
        return jsonify({"success": False, "message": str(exc)}), 500
