from __future__ import annotations

from typing import Dict

from quart import Blueprint, jsonify, request

from server.app.core_tool.core.chat_glm import get_task_processor_dispatch_stats
from server.app.core_tool.core.execution_lanes import get_execution_lane_stats
from server.app.core_tool.file.chaco_file_manager import chaco_manager

home_bp = Blueprint("home", __name__, url_prefix="/api/home")



@home_bp.route("/file-stats", methods=["GET"])
async def get_home_file_stats():
    scope = (request.args.get("scope") or "global").strip().lower()

    stats = chaco_manager.get_chaco_stats()
    file_types = stats.get("file_types", {}) if isinstance(stats, dict) else {}
    chart_data = [{"name": name, "value": count} for name, count in file_types.items()]
    return jsonify(
        {
            "status": "success",
            "data": chart_data,
            "scope": "global",
            "total_files": stats.get("total_files") if isinstance(stats, dict) else None,
            "total_size_mb": stats.get("total_size_mb") if isinstance(stats, dict) else None,
        }
    )


@home_bp.route("/runtime-queues", methods=["GET"])
async def get_runtime_queues():
    return jsonify(
        {
            "status": "success",
            "data": {
                "execution_lanes": get_execution_lane_stats(),
                "task_processor_dispatch": get_task_processor_dispatch_stats(),
            },
        }
    )


@home_bp.route("/source-hub-warehouse", methods=["GET"])
async def get_source_hub_warehouse():
    """Home overview: recent Source Hub publishes into the system warehouse."""
    from server.app.extend_util.source_hub.materials import materials_service

    try:
        days = int(request.args.get("days") or 14)
    except Exception:
        days = 14
    try:
        limit = int(request.args.get("limit") or 30)
    except Exception:
        limit = 30
    channel = (request.args.get("channel") or "").strip()
    result = materials_service.list_warehouse_recent(limit=limit, days=days, channel=channel)
    return jsonify({"status": "success", "success": True, **result})
