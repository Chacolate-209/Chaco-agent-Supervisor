"""HTTP API for local work-profile registry (selection guidance).

Out of scope: remote Worker inventory and execution.
Does not replace /api/multi-agent tools catalog APIs.
"""

from __future__ import annotations

from quart import Blueprint, jsonify, request

from server.app.core_tool.capability_registry import capability_registry_service

capability_registry_bp = Blueprint(
    "capability_registry",
    __name__,
    url_prefix="/api/capability-registry",
)


@capability_registry_bp.route("/health", methods=["GET"])
async def health():
    return jsonify(
        {
            "status": "ok",
            "scope": "local_work_profiles_only",
            "excludes": ["remote_workers"],
        }
    )


@capability_registry_bp.route("/entries", methods=["GET"])
async def list_entries():
    items = capability_registry_service.list_entries()
    return jsonify({"entries": items, "total": len(items)})


@capability_registry_bp.route("/entries/<path:entry_id>", methods=["GET"])
async def get_entry(entry_id: str):
    item = capability_registry_service.get_entry(entry_id)
    if not item:
        return jsonify({"error": "entry not found"}), 404
    return jsonify({"entry": item})


@capability_registry_bp.route("/entries/<path:entry_id>", methods=["PUT"])
async def put_entry(entry_id: str):
    payload = await request.get_json() or {}
    if not isinstance(payload, dict):
        return jsonify({"error": "payload must be object"}), 400
    payload = dict(payload)
    payload["id"] = entry_id
    try:
        saved = capability_registry_service.upsert_entry(payload, partial=True)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500
    return jsonify({"entry": saved})


@capability_registry_bp.route("/entries/<path:entry_id>", methods=["DELETE"])
async def remove_entry(entry_id: str):
    ok = capability_registry_service.delete_entry(entry_id)
    if not ok:
        return jsonify({"error": "entry not found"}), 404
    return jsonify({"success": True})


@capability_registry_bp.route("/sync", methods=["POST"])
async def sync_entries():
    payload = await request.get_json() or {}
    if not isinstance(payload, dict):
        payload = {}
    result = capability_registry_service.sync(
        include_cli=bool(payload.get("include_cli", True)),
        include_mcp=bool(payload.get("include_mcp", True)),
    )
    return jsonify(result)


@capability_registry_bp.route("/selection-brief", methods=["GET"])
async def selection_brief():
    kinds_raw = str(request.args.get("kinds") or "").strip()
    groups_raw = str(request.args.get("selection_groups") or "").strip()
    include_draft = str(request.args.get("include_draft") or "").strip().lower() in {
        "1",
        "true",
        "yes",
    }
    try:
        max_items = int(request.args.get("max_items") or 50)
    except Exception:
        max_items = 50
    kinds = [part.strip() for part in kinds_raw.split(",") if part.strip()] or None
    groups = [part.strip() for part in groups_raw.split(",") if part.strip()] or None
    brief = capability_registry_service.selection_brief(
        kinds=kinds,
        selection_groups=groups,
        include_draft=include_draft,
        max_items=max_items,
    )
    return jsonify(brief)
