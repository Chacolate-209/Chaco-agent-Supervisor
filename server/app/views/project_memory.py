from __future__ import annotations

from quart import Blueprint, jsonify, request

from server.app.core_tool.project_memory import project_memory_service


project_memory_bp = Blueprint("project_memory", __name__, url_prefix="/api/project-memory")


@project_memory_bp.route("/projects", methods=["GET"])
async def list_projects():
    try:
        limit = max(1, min(int(request.args.get("limit", 80)), 300))
        projects = project_memory_service.list_projects(limit=limit)
        return jsonify({"projects": projects, "count": len(projects)})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@project_memory_bp.route("/functional-index", methods=["GET"])
async def get_functional_index():
    """Cross-project, derived package-purpose index; never changes graph ownership."""
    try:
        limit = max(1, min(int(request.args.get("limit", 80)), 300))
        return jsonify(project_memory_service.functional_index(limit=limit))
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@project_memory_bp.route("/functional-index/<domain_id>", methods=["GET"])
async def get_functional_domain(domain_id: str):
    try:
        detail = project_memory_service.functional_domain(domain_id)
        if not detail:
            return jsonify({"error": "Functional domain not found"}), 404
        return jsonify(detail)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@project_memory_bp.route("/projects/<project_id>/graph", methods=["GET"])
async def get_project_graph(project_id: str):
    try:
        graph = project_memory_service.graph(project_id)
        if not graph:
            return jsonify({"error": "Project not found"}), 404
        return jsonify(graph)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@project_memory_bp.route("/projects/<project_id>", methods=["PATCH"])
async def update_project(project_id: str):
    try:
        body = await request.get_json(silent=True) or {}
        project = project_memory_service.update_project(project_id, body)
        if not project:
            return jsonify({"error": "No valid project change"}), 400
        return jsonify({"project": project})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@project_memory_bp.route("/nodes/<node_id>", methods=["PATCH"])
async def review_node(node_id: str):
    try:
        body = await request.get_json(silent=True) or {}
        node = project_memory_service.review_node(node_id, body)
        if not node:
            return jsonify({"error": "Node not found"}), 404
        return jsonify({"node": node})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@project_memory_bp.route("/nodes/<node_id>", methods=["DELETE"])
async def delete_node(node_id: str):
    try:
        if not project_memory_service.delete_node(node_id):
            return jsonify({"error": "Node not found"}), 404
        return jsonify({"success": True})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@project_memory_bp.route("/sync", methods=["POST"])
async def sync_projects():
    try:
        return jsonify(project_memory_service.sync_from_task_packages(force=True))
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@project_memory_bp.route("/sync-status", methods=["GET"])
async def project_sync_status():
    try:
        project_id = str(request.args.get("project_id") or "").strip()
        return jsonify(project_memory_service.pending_sync_status(project_id=project_id))
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500
