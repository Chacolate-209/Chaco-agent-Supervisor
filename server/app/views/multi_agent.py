from __future__ import annotations

from quart import Blueprint, jsonify

from server.app.core_tool.agent_toolkit.api import list_tool_catalog


multi_agent_bp = Blueprint("multi_agent", __name__, url_prefix="/api/multi-agent")


def _legacy_payload():
    return jsonify(
        {
            "success": False,
            "error": "legacy_team_workflow_disabled",
            "message": "旧团队工作流已从默认运行路径隔离，请使用智能体工作台或多机开发工作台。",
        }
    )


@multi_agent_bp.route("/teams", methods=["GET", "POST"])
@multi_agent_bp.route("/teams/<path:_path>", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
@multi_agent_bp.route("/team-blueprints", methods=["GET", "POST"])
@multi_agent_bp.route("/team-blueprints/<path:_path>", methods=["GET", "POST"])
@multi_agent_bp.route("/team-blueprints/preview", methods=["POST"])
@multi_agent_bp.route("/team-blueprints/apply", methods=["POST"])
@multi_agent_bp.route("/team-scenarios", methods=["GET"])
async def legacy_team_workflow(_path: str = ""):
    return _legacy_payload(), 410


@multi_agent_bp.route("/tools/catalog", methods=["GET"])
async def get_tool_catalog():
    try:
        payload = await list_tool_catalog()
    except Exception as exc:
        return jsonify({"tools": [], "summary": {"total": 0, "local": 0, "skill": 0, "mcp": 0}, "error": str(exc)}), 500
    return jsonify(payload)

