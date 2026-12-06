"""
Life material hub (unified write path for general life captures).

Write:
  POST /api/life/ingest     images → events (OCR async, day-end AI → account_data/diet)
  POST /api/life/timeline   create timeline node (time segment + optional text)
  PATCH/DELETE /api/life/timeline/<id>
  POST /api/life/ocr/run    manual OCR
  POST /api/life/structure/* day structure / catch-up

Read:
  GET /api/life/status
  GET /api/life/events
  GET /api/life/timeline  day or range nodes (text_preview for list UI)
  GET /api/life/records   unified structured records (account+diet+events)

Structured display also remains on /api/connect and /api/charts.  The old
food/diet endpoints on /api/connect were removed; diet files are still read by
the daily report but no longer have a write path.
"""

from __future__ import annotations

import logging
import os
from typing import Any, List, Optional, Tuple

from quart import Blueprint, jsonify, request

from server.app.core_tool.services.life_events import (
    create_timeline_node,
    delete_timeline_node,
    get_day_status,
    ingest_images,
    ingest_text,
    list_timeline,
    list_timeline_range,
    process_pending_ocr,
    run_day_structure,
    run_day_structure_for_yesterday,
    update_timeline_node,
)
from server.app.core_tool.services.life_events.service import get_batch_status
from server.app.core_tool.services.life_events.promote import (
    consolidate_preferences,
    get_promotion_standards,
)
from server.app.core_tool.services.life_events.records import list_life_records
from server.app.core_tool.services.life_events.service import run_pending_structure_up_to_yesterday
from server.app.core_tool.services.life_events import store as life_store
from server.app.core_tool.services.life_events.schedule_bridge import (
    cancel_planned_from_node,
    list_unprocessed_badge_days,
)

logger = logging.getLogger(__name__)

life_bp = Blueprint("life", __name__, url_prefix="/api/life")


def _check_life_ingest_auth() -> Optional[Tuple[Any, int]]:
    """Optional shared-token gate via env CHACO_LIFE_INGEST_TOKEN.

    When unset/empty: open (legacy local-network mode).
    When set: require Authorization: Bearer <token> or X-Life-Token header.
    """
    expected = str(os.getenv("CHACO_LIFE_INGEST_TOKEN") or "").strip()
    if not expected:
        return None
    auth = str(request.headers.get("Authorization") or "").strip()
    token = ""
    if auth.lower().startswith("bearer "):
        token = auth[7:].strip()
    if not token:
        token = str(request.headers.get("X-Life-Token") or "").strip()
    if token != expected:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    return None


def _collect_files(files_obj: Any) -> List[Any]:
    if not files_obj:
        return []
    collected: List[Any] = []
    # Common field names from mobile clients
    for key in ("files", "file", "images", "image"):
        if key not in files_obj:
            continue
        value = files_obj.getlist(key) if hasattr(files_obj, "getlist") else [files_obj.get(key)]
        for item in value or []:
            if item is not None and getattr(item, "filename", None):
                collected.append(item)
    if collected:
        return collected
    # Fallback: any file part
    try:
        for key in files_obj:
            value = files_obj.getlist(key) if hasattr(files_obj, "getlist") else [files_obj.get(key)]
            for item in value or []:
                if item is not None and getattr(item, "filename", None):
                    collected.append(item)
    except Exception:
        pass
    return collected


@life_bp.route("/ingest", methods=["POST"])
async def life_ingest():
    """Ingest images (multipart) and/or plain text (JSON or form field `text`)."""
    try:
        denied = _check_life_ingest_auth()
        if denied is not None:
            return denied

        content_type = str(request.content_type or "").lower()
        # JSON text-only path
        if "application/json" in content_type:
            body = await request.get_json(silent=True) or {}
            text = str(body.get("text") or body.get("content") or "").strip()
            if not text:
                return jsonify({"ok": False, "error": "missing text", "accepted": 0, "items": [], "errors": []}), 400
            result = ingest_text(
                text,
                source=str(body.get("source") or "mobile_text").strip() or "mobile_text",
                client_batch_id=str(body.get("client_batch_id") or body.get("batch_id") or "").strip(),
                event_date=str(body.get("event_date") or "").strip() or None,
                time_start=str(body.get("time_start") or "").strip(),
                time_end=str(body.get("time_end") or "").strip(),
            )
            status = 200 if result.get("ok") and int(result.get("accepted") or 0) > 0 else 400
            return jsonify(result), status

        files = await request.files
        form = await request.form
        file_list = _collect_files(files)
        text = str(form.get("text") or form.get("content") or "").strip()
        source = str(form.get("source") or "mobile").strip() or "mobile"
        client_batch_id = str(form.get("client_batch_id") or form.get("batch_id") or "").strip()
        event_date = str(form.get("event_date") or "").strip() or None
        time_start = str(form.get("time_start") or "").strip()
        time_end = str(form.get("time_end") or "").strip()

        if not file_list and not text:
            return jsonify({"ok": False, "error": "missing text or image files", "accepted": 0, "items": [], "errors": []}), 400

        # Prefer text-only form when no files
        if text and not file_list:
            result = ingest_text(
                text,
                source=str(form.get("source") or "mobile_text").strip() or "mobile_text",
                client_batch_id=client_batch_id,
                event_date=event_date,
                time_start=time_start,
                time_end=time_end,
            )
            status = 200 if result.get("ok") and int(result.get("accepted") or 0) > 0 else 400
            return jsonify(result), status

        result = ingest_images(
            file_list,
            source=source,
            client_batch_id=client_batch_id,
            event_date=event_date,
        )
        # Optional: also accept text in same multipart request
        if text and result.get("ok"):
            text_result = ingest_text(
                text,
                source="mobile_text",
                client_batch_id=client_batch_id or str(result.get("batch_id") or ""),
                event_date=event_date or str(result.get("event_date") or ""),
            )
            if text_result.get("ok"):
                result["accepted"] = int(result.get("accepted") or 0) + int(text_result.get("accepted") or 0)
                items = list(result.get("items") or [])
                items.extend(list(text_result.get("items") or []))
                result["items"] = items
            else:
                errs = list(result.get("errors") or [])
                errs.extend(list(text_result.get("errors") or []))
                result["errors"] = errs

        if not result.get("ok") and int(result.get("accepted") or 0) == 0 and result.get("error"):
            return jsonify(result), 400
        status = 200
        if int(result.get("accepted") or 0) == 0 and result.get("errors"):
            status = 400
        return jsonify(result), status
    except Exception as exc:
        logger.exception("life ingest failed")
        return jsonify({"ok": False, "error": str(exc), "accepted": 0, "items": [], "errors": [str(exc)]}), 500


@life_bp.route("/status", methods=["GET"])
async def life_status():
    try:
        day = str(request.args.get("date") or "").strip() or None
        return jsonify({"ok": True, **get_day_status(day)})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500


@life_bp.route("/batches/<batch_id>", methods=["GET"])
@life_bp.route("/batches/<batch_id>/", methods=["GET"])
async def life_batch_status(batch_id: str):
    try:
        day = str(request.args.get("date") or "").strip() or None
        result = get_batch_status(batch_id, day=day)
        if not result.get("ok"):
            return jsonify(result), 400
        return jsonify(result)
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500


@life_bp.route("/events", methods=["GET"])
async def life_events():
    try:
        day = str(request.args.get("date") or "").strip()
        if not day:
            from datetime import date

            day = date.today().isoformat()
        events = life_store.load_day_events(day)
        # Do not return full OCR by default if huge; include summary fields
        light = []
        for item in events:
            light.append(
                {
                    "id": item.get("id"),
                    "filename": item.get("filename"),
                    "uploaded_at": item.get("uploaded_at"),
                    "ocr_status": item.get("ocr_status"),
                    "struct_status": item.get("struct_status"),
                    "char_count": item.get("char_count"),
                    "media_path": item.get("media_path"),
                }
            )
        return jsonify({"ok": True, "event_date": day, "events": light})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500


@life_bp.route("/timeline/badges", methods=["GET"])
async def life_timeline_badges():
    """Dates with unfilled planned schedule markers (not cancelled, not filled)."""
    try:
        start = str(request.args.get("start_date") or request.args.get("start") or "").strip() or None
        end = str(request.args.get("end_date") or request.args.get("end") or "").strip() or None
        result = list_unprocessed_badge_days(start_date=start, end_date=end)
        if not result.get("ok"):
            return jsonify(result), 400
        return jsonify(result)
    except Exception as exc:
        logger.exception("life timeline badges failed")
        return jsonify({"ok": False, "error": str(exc)}), 500


@life_bp.route("/timeline", methods=["GET"])
async def life_timeline_list():
    """Day or range timeline nodes. List UI should prefer text_preview over full text."""
    try:
        start = str(request.args.get("start_date") or "").strip() or None
        end = str(request.args.get("end_date") or "").strip() or None
        day = str(request.args.get("date") or request.args.get("event_date") or "").strip() or None
        if start or end:
            result = list_timeline_range(start_date=start or day, end_date=end or start or day)
        else:
            result = list_timeline(day)
        if not result.get("ok"):
            return jsonify(result), 400
        # Lighten list payload: omit full text unless detail=1
        detail = str(request.args.get("detail") or "").strip() in {"1", "true", "yes"}
        if not detail:
            for node in result.get("nodes") or []:
                if isinstance(node, dict) and "text" in node:
                    node.pop("text", None)
            for day_block in result.get("days") or []:
                if not isinstance(day_block, dict):
                    continue
                for node in day_block.get("nodes") or []:
                    if isinstance(node, dict) and "text" in node:
                        node.pop("text", None)
        return jsonify(result)
    except Exception as exc:
        logger.exception("life timeline list failed")
        return jsonify({"ok": False, "error": str(exc)}), 500


@life_bp.route("/timeline", methods=["POST"])
async def life_timeline_create():
    try:
        denied = _check_life_ingest_auth()
        if denied is not None:
            return denied
        body = await request.get_json(silent=True) or {}
        result = create_timeline_node(
            event_date=str(body.get("event_date") or body.get("date") or "").strip() or None,
            time_start=str(body.get("time_start") or "").strip(),
            time_end=str(body.get("time_end") or "").strip(),
            text=str(body.get("text") or body.get("content") or "").strip(),
            source=str(body.get("source") or "mobile_timeline").strip() or "mobile_timeline",
            color_index=body.get("color_index"),
        )
        if not result.get("ok"):
            return jsonify(result), 400
        return jsonify(result)
    except Exception as exc:
        logger.exception("life timeline create failed")
        return jsonify({"ok": False, "error": str(exc)}), 500


@life_bp.route("/timeline/<item_id>", methods=["GET"])
async def life_timeline_get(item_id: str):
    """Single node with full text for edit dialog."""
    try:
        day = str(request.args.get("date") or request.args.get("event_date") or "").strip() or None
        # Prefer scan via update path helpers: list day then find
        if day:
            res = list_timeline(day)
            if res.get("ok"):
                for node in res.get("nodes") or []:
                    if str(node.get("id") or "") == str(item_id):
                        return jsonify({"ok": True, "node": node})
        # Scan recent days
        for d in reversed(life_store.list_event_days()[-60:]):
            res = list_timeline(d)
            if not res.get("ok"):
                continue
            for node in res.get("nodes") or []:
                if str(node.get("id") or "") == str(item_id):
                    return jsonify({"ok": True, "node": node})
        return jsonify({"ok": False, "error": "node not found"}), 404
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500


@life_bp.route("/timeline/<item_id>", methods=["PATCH", "PUT"])
async def life_timeline_update(item_id: str):
    try:
        denied = _check_life_ingest_auth()
        if denied is not None:
            return denied
        body = await request.get_json(silent=True) or {}
        if body.get("cancel_schedule") is True or str(body.get("action") or "").strip() == "cancel_schedule":
            result = cancel_planned_from_node(
                item_id,
                event_date=str(body.get("event_date") or body.get("date") or "").strip() or None,
            )
            if not result.get("ok"):
                status = 404 if "not found" in str(result.get("error") or "") else 400
                return jsonify(result), status
            return jsonify(result)
        color = body.get("color_index")
        result = update_timeline_node(
            item_id,
            event_date=str(body.get("event_date") or body.get("date") or "").strip() or None,
            time_start=str(body.get("time_start")).strip() if body.get("time_start") is not None else None,
            time_end=str(body.get("time_end")).strip() if body.get("time_end") is not None else None,
            text=str(body.get("text")) if body.get("text") is not None else (
                str(body.get("content")) if body.get("content") is not None else None
            ),
            color_index=int(color) if color is not None and str(color).strip() != "" else None,
        )
        if not result.get("ok"):
            status = 404 if "not found" in str(result.get("error") or "") else 400
            return jsonify(result), status
        return jsonify(result)
    except Exception as exc:
        logger.exception("life timeline update failed")
        return jsonify({"ok": False, "error": str(exc)}), 500


@life_bp.route("/timeline/<item_id>", methods=["DELETE"])
async def life_timeline_delete(item_id: str):
    try:
        denied = _check_life_ingest_auth()
        if denied is not None:
            return denied
        day = str(request.args.get("date") or request.args.get("event_date") or "").strip() or None
        if not day:
            body = await request.get_json(silent=True) or {}
            day = str(body.get("event_date") or body.get("date") or "").strip() or None
        result = delete_timeline_node(item_id, event_date=day)
        if not result.get("ok"):
            status = 404 if "not found" in str(result.get("error") or "") else 400
            return jsonify(result), status
        return jsonify(result)
    except Exception as exc:
        logger.exception("life timeline delete failed")
        return jsonify({"ok": False, "error": str(exc)}), 500


@life_bp.route("/records", methods=["GET"])
async def life_records():
    """
    Unified structured records read.
    Query: date=YYYY-MM-DD | start_date&end_date, type=all|bill|meal|event, limit=
    Legacy /api/connect/account/* and /diet/* remain for existing UIs.
    """
    try:
        result = list_life_records(
            date=request.args.get("date"),
            start_date=request.args.get("start_date"),
            end_date=request.args.get("end_date"),
            type=str(request.args.get("type") or "all"),
            limit=int(request.args.get("limit") or 200),
        )
        return jsonify({"ok": True, **result})
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except Exception as exc:
        logger.exception("life records failed")
        return jsonify({"ok": False, "error": str(exc)}), 500


@life_bp.route("/ocr/run", methods=["POST"])
async def life_ocr_run():
    """Manual OCR trigger (debug / catch-up)."""
    try:
        body = await request.get_json(silent=True) or {}
        day = str(body.get("date") or request.args.get("date") or "").strip() or None
        result = process_pending_ocr(day)
        return jsonify({"ok": True, **result})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500


@life_bp.route("/structure/run", methods=["POST"])
async def life_structure_run():
    """
    Manual day structure trigger.
    body: { "date": "YYYY-MM-DD", "force": false }
    default date = yesterday
    """
    try:
        body = await request.get_json(silent=True) or {}
        day = str(body.get("date") or request.args.get("date") or "").strip()
        force = bool(body.get("force")) if isinstance(body, dict) else False
        if day:
            result = run_day_structure(day, force=force)
        else:
            result = run_day_structure_for_yesterday()
        return jsonify(result)
    except Exception as exc:
        logger.exception("life structure run failed")
        return jsonify({"ok": False, "error": str(exc)}), 500


@life_bp.route("/structure/catch-up", methods=["POST"])
async def life_structure_catch_up():
    try:
        result = run_pending_structure_up_to_yesterday()
        try:
            prefs = consolidate_preferences()
        except Exception as prom_exc:
            prefs = {"ok": False, "error": str(prom_exc)}
        if isinstance(result, dict):
            result = {**result, "preferences": prefs}
        return jsonify(result)
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500


@life_bp.route("/preferences/standards", methods=["GET"])
async def life_preference_standards():
    """Documented multi-day thresholds for event → preference promotion."""
    return jsonify({"ok": True, "standards": get_promotion_standards()})


@life_bp.route("/preferences/consolidate", methods=["POST"])
async def life_preference_consolidate():
    """Manually run multi-day preference consolidation into semantic facts."""
    try:
        body = await request.get_json(silent=True) or {}
        as_of = str(body.get("as_of") or request.args.get("as_of") or "").strip() or None
        result = consolidate_preferences(as_of=as_of)
        return jsonify(result)
    except Exception as exc:
        logger.exception("preference consolidate failed")
        return jsonify({"ok": False, "error": str(exc)}), 500
