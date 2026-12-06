from __future__ import annotations

import logging

from quart import Blueprint, jsonify, request, send_file

from server.app.core_tool.agent_workbench import agent_workbench_service
from server.app.core_tool.core.execution_lanes import (
    RejectedExecutionError,
    build_rejected_execution_payload,
    run_workbench_call,
)

logger = logging.getLogger("AgentWorkbenchAPI")

agent_workbench_bp = Blueprint("agent_workbench", __name__, url_prefix="/api/agent-workbench")


@agent_workbench_bp.route("/board", methods=["GET"])
@agent_workbench_bp.route("/board/", methods=["GET"])
async def get_board():
    try:
        return jsonify({"success": True, **agent_workbench_service.get_board()}), 200
    except Exception as exc:
        logger.error("获取工作台工位失败: %s", exc)
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_workbench_bp.route("/board/stations/<station_id>", methods=["PUT"])
@agent_workbench_bp.route("/board/stations/<station_id>/", methods=["PUT"])
async def assign_board_station(station_id: str):
    try:
        payload = await request.get_json() or {}
        board = agent_workbench_service.assign_board_station(station_id, payload)
        return jsonify({"success": True, **board}), 200
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        logger.error("更新工作台工位失败: %s", exc)
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_workbench_bp.route("/board/layout", methods=["PUT"])
@agent_workbench_bp.route("/board/layout/", methods=["PUT"])
async def update_board_layout():
    try:
        payload = await request.get_json() or {}
        board = agent_workbench_service.update_board_layout(payload)
        return jsonify({"success": True, **board}), 200
    except Exception as exc:
        logger.error("更新工作台布局失败: %s", exc)
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_workbench_bp.route("/avatars", methods=["GET"])
@agent_workbench_bp.route("/avatars/", methods=["GET"])
async def list_avatars():
    try:
        return jsonify(agent_workbench_service.list_avatar_catalog()), 200
    except Exception as exc:
        logger.error(f"获取智能体头像目录失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_workbench_bp.route("/avatars/<avatar_type>/<path:filename>", methods=["GET"])
async def get_avatar_file(avatar_type: str, filename: str):
    try:
        target = agent_workbench_service.resolve_avatar_file(avatar_type, filename)
        return await send_file(target, mimetype=agent_workbench_service._avatar_mimetype(target))
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 404
    except Exception as exc:
        logger.error(f"读取智能体头像失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_workbench_bp.route("/profiles", methods=["GET"])
@agent_workbench_bp.route("/profiles/", methods=["GET"])
async def list_profiles():
    try:
        return jsonify({"success": True, "profiles": agent_workbench_service.list_profiles()}), 200
    except Exception as exc:
        logger.error(f"获取智能体工作台配置失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_workbench_bp.route("/profiles", methods=["POST"])
@agent_workbench_bp.route("/profiles/", methods=["POST"])
async def create_profile():
    try:
        payload = await request.get_json() or {}
        profile = agent_workbench_service.create_profile(payload)
        return jsonify({"success": True, "profile": profile}), 201
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        logger.error(f"创建智能体工作台配置失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_workbench_bp.route("/profiles/<agent_id>", methods=["PUT"])
@agent_workbench_bp.route("/profiles/<agent_id>/", methods=["PUT"])
async def update_profile(agent_id: str):
    try:
        payload = await request.get_json() or {}
        profile = agent_workbench_service.update_profile(agent_id, payload)
        if profile is None:
            return jsonify({"success": False, "message": "智能体不存在"}), 404
        return jsonify({"success": True, "profile": profile}), 200
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        logger.error(f"更新智能体工作台配置失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_workbench_bp.route("/profiles/<agent_id>", methods=["DELETE"])
@agent_workbench_bp.route("/profiles/<agent_id>/", methods=["DELETE"])
async def delete_profile(agent_id: str):
    try:
        profile = agent_workbench_service.delete_profile(agent_id)
        if profile is None:
            return jsonify({"success": False, "message": "智能体不存在"}), 404
        return jsonify({"success": True, "profile": profile}), 200
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        logger.error(f"删除智能体工作台配置失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_workbench_bp.route("/profiles/<agent_id>/terminal", methods=["POST"])
@agent_workbench_bp.route("/profiles/<agent_id>/terminal/", methods=["POST"])
async def open_profile_terminal(agent_id: str):
    """Open the role's fixed CLI conversation in a native PTY/TUI."""
    from server.app.core_tool.delegate_agent.interactive_terminal import interactive_terminal_manager

    try:
        payload = await request.get_json(silent=True) or {}
        target = agent_workbench_service.get_role_terminal_target(
            agent_id,
            str(payload.get("conversation_id") or ""),
        )
        result = await interactive_terminal_manager.open_role(
            conversation_id=target["conversation_id"],
            provider=target["provider"],
            native_session_id=target["native_session_id"],
            workspace_dir=target["workspace_dir"],
            rows=int(payload.get("rows") or 30),
            cols=int(payload.get("cols") or 100),
        )
        return jsonify(result), 200
    except LookupError as exc:
        return jsonify({"success": False, "message": str(exc)}), 404
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        logger.error(f"打开角色原生终端失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_workbench_bp.route("/profiles/<agent_id>/terminal/close", methods=["POST"])
@agent_workbench_bp.route("/profiles/<agent_id>/terminal/close/", methods=["POST"])
async def close_profile_terminal(agent_id: str):
    from server.app.core_tool.delegate_agent.interactive_terminal import interactive_terminal_manager

    payload = await request.get_json(silent=True) or {}
    requested_conversation = str(payload.get("conversation_id") or "").strip()
    try:
        target = agent_workbench_service.get_role_terminal_target(agent_id, requested_conversation)
    except ValueError:
        profile = agent_workbench_service._get_profile(agent_id) or {}
        conversation_id = requested_conversation or str(profile.get("conversation_id") or f"role-{agent_id}").strip()
    else:
        conversation_id = target["conversation_id"]
    try:
        closed = await interactive_terminal_manager.close(conversation_id, "role")
        return jsonify({"success": True, "closed": bool(closed)}), 200
    except Exception as exc:
        logger.error(f"关闭角色原生终端失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_workbench_bp.route("/profiles/<agent_id>/avatar", methods=["POST"])
@agent_workbench_bp.route("/profiles/<agent_id>/avatar/", methods=["POST"])
async def upload_profile_avatar(agent_id: str):
    try:
        files = await request.files
        result = agent_workbench_service.upload_profile_avatar(agent_id, files)
        return jsonify(result), 200
    except ValueError as exc:
        status = 404 if "不存在" in str(exc) else 400
        return jsonify({"success": False, "message": str(exc)}), status
    except Exception as exc:
        logger.error(f"上传智能体头像失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_workbench_bp.route("/profiles/<agent_id>/results", methods=["GET"])
@agent_workbench_bp.route("/profiles/<agent_id>/results/", methods=["GET"])
async def list_profile_results(agent_id: str):
    try:
        return jsonify(agent_workbench_service.list_profile_results(agent_id)), 200
    except ValueError as exc:
        status = 404 if "不存在" in str(exc) else 400
        return jsonify({"success": False, "message": str(exc)}), status
    except Exception as exc:
        logger.error(f"获取智能体结果文件失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_workbench_bp.route("/profiles/<agent_id>/materials/import", methods=["POST"])
@agent_workbench_bp.route("/profiles/<agent_id>/materials/import/", methods=["POST"])
async def import_profile_materials(agent_id: str):
    try:
        files = await request.files
        result = agent_workbench_service.import_profile_materials(
            agent_id,
            files,
        )
        return jsonify(result), 200 if result.get("success") else 400
    except ValueError as exc:
        status = 404 if "不存在" in str(exc) else 400
        return jsonify({"success": False, "message": str(exc)}), status
    except Exception as exc:
        logger.error(f"导入智能体资料失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_workbench_bp.route("/profiles/<agent_id>/results/submit", methods=["POST"])
@agent_workbench_bp.route("/profiles/<agent_id>/results/submit/", methods=["POST"])
async def submit_profile_results(agent_id: str):
    try:
        payload = await request.get_json() or {}
        result = agent_workbench_service.submit_profile_results(agent_id, payload.get("paths") or payload.get("path"))
        return jsonify(result), 200 if result.get("success") else 400
    except ValueError as exc:
        status = 404 if "不存在" in str(exc) else 400
        return jsonify({"success": False, "message": str(exc)}), status
    except Exception as exc:
        logger.error(f"提交智能体结果文件失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_workbench_bp.route("/profiles/<agent_id>/results/open", methods=["POST"])
@agent_workbench_bp.route("/profiles/<agent_id>/results/open/", methods=["POST"])
async def open_profile_result(agent_id: str):
    try:
        payload = await request.get_json() or {}
        result = agent_workbench_service.open_profile_result(agent_id, str(payload.get("path") or ""))
        return jsonify(result), 200
    except ValueError as exc:
        status = 404 if "不存在" in str(exc) or "not found" in str(exc) else 400
        return jsonify({"success": False, "message": str(exc)}), status
    except Exception as exc:
        logger.error(f"打开智能体结果文件失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_workbench_bp.route("/profiles/<agent_id>/files/reveal", methods=["POST"])
@agent_workbench_bp.route("/profiles/<agent_id>/files/reveal/", methods=["POST"])
async def reveal_profile_path(agent_id: str):
    try:
        payload = await request.get_json() or {}
        result = agent_workbench_service.reveal_profile_path(
            agent_id,
            path_kind=str(payload.get("kind") or "root"),
            path=str(payload.get("path") or ""),
        )
        return jsonify(result), 200
    except ValueError as exc:
        status = 404 if "不存在" in str(exc) else 400
        return jsonify({"success": False, "message": str(exc)}), status
    except Exception as exc:
        logger.error(f"打开智能体目录失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_workbench_bp.route("/runs", methods=["GET"])
@agent_workbench_bp.route("/runs/", methods=["GET"])
async def list_runs():
    try:
        agent_id = str(request.args.get("agent_id") or "").strip()
        conversation_id = str(request.args.get("conversation_id") or "").strip()
        cli_provider = str(request.args.get("cli_provider") or "").strip()
        limit = int(request.args.get("limit") or 20)
        return (
            jsonify(
                {
                    "success": True,
                    "runs": agent_workbench_service.list_runs(
                        agent_id=agent_id,
                        conversation_id=conversation_id,
                        cli_provider=cli_provider,
                        limit=limit,
                    ),
                }
            ),
            200,
        )
    except Exception as exc:
        logger.error(f"获取智能体执行记录失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_workbench_bp.route("/statistics/roles", methods=["GET"])
async def role_invocation_statistics():
    try:
        return jsonify({"success": True, **agent_workbench_service.role_invocation_statistics()}), 200
    except Exception as exc:
        logger.error(f"获取角色调用统计失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_workbench_bp.route("/profiles/<agent_id>/work-records", methods=["GET"])
async def list_role_work_records(agent_id: str):
    try:
        limit = int(request.args.get("limit") or 80)
        return jsonify({
            "success": True,
            "records": agent_workbench_service.list_role_work_records(agent_id, limit=limit),
        }), 200
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 404
    except Exception as exc:
        logger.error(f"获取角色工作记录失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_workbench_bp.route("/conversations", methods=["GET"])
@agent_workbench_bp.route("/conversations/", methods=["GET"])
async def list_conversations():
    try:
        agent_id = str(request.args.get("agent_id") or "").strip()
        cli_provider = str(request.args.get("cli_provider") or "").strip()
        limit = int(request.args.get("limit") or 60)
        return (
            jsonify(
                {
                    "success": True,
                    "conversations": agent_workbench_service.list_conversations(
                        agent_id=agent_id,
                        cli_provider=cli_provider,
                        limit=limit,
                    ),
                }
            ),
            200,
        )
    except Exception as exc:
        logger.error(f"获取智能体会话失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_workbench_bp.route("/conversations", methods=["DELETE"])
@agent_workbench_bp.route("/conversations/", methods=["DELETE"])
async def delete_conversation():
    try:
        payload = await request.get_json() or {}
        result = agent_workbench_service.delete_conversation(
            agent_id=str(payload.get("agent_id") or request.args.get("agent_id") or "").strip(),
            conversation_id=str(payload.get("conversation_id") or request.args.get("conversation_id") or "").strip(),
        )
        return jsonify(result), 200
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        logger.error(f"删除智能体会话失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_workbench_bp.route("/cli-providers", methods=["GET"])
@agent_workbench_bp.route("/cli-providers/", methods=["GET"])
async def list_workbench_cli_providers():
    try:
        return jsonify({"success": True, **agent_workbench_service.list_workbench_cli_providers()}), 200
    except Exception as exc:
        logger.error("list workbench cli providers failed: %s", exc)
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_workbench_bp.route("/profiles/<agent_id>/cli-sessions/importable", methods=["GET"])
@agent_workbench_bp.route("/profiles/<agent_id>/cli-sessions/importable/", methods=["GET"])
async def list_importable_cli_sessions(agent_id: str):
    try:
        provider = str(request.args.get("provider") or "").strip()
        return jsonify({"success": True, **agent_workbench_service.list_importable_cli_sessions(agent_id, provider=provider)}), 200
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        logger.error("list importable cli sessions failed: %s", exc)
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_workbench_bp.route("/profiles/<agent_id>/cli-sessions/import", methods=["POST"])
@agent_workbench_bp.route("/profiles/<agent_id>/cli-sessions/import/", methods=["POST"])
async def import_cli_session(agent_id: str):
    try:
        payload = await request.get_json() or {}
        row = agent_workbench_service.import_cli_session(agent_id, payload)
        return jsonify({"success": True, "session": row}), 200
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        logger.error("import cli session failed: %s", exc)
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_workbench_bp.route("/profiles/<agent_id>/cli-thread", methods=["GET"])
@agent_workbench_bp.route("/profiles/<agent_id>/cli-thread/", methods=["GET"])
async def get_cli_thread(agent_id: str):
    try:
        conversation_id = str(request.args.get("conversation_id") or "").strip()
        provider = str(request.args.get("provider") or "").strip()
        limit = int(request.args.get("limit") or 200)
        payload = agent_workbench_service.get_cli_thread(agent_id, conversation_id, provider=provider, limit=limit)
        return jsonify({"success": True, **payload}), 200
    except ValueError as extra:
        return jsonify({"success": False, "message": str(extra)}), 400
    except Exception as exc:
        logger.error("get cli thread failed: %s", exc)
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_workbench_bp.route("/runs", methods=["POST"])
@agent_workbench_bp.route("/runs/", methods=["POST"])
async def create_run():
    try:
        payload = await request.get_json() or {}
        synchronous = bool(payload.pop("synchronous", False))
        if synchronous:
            run = await run_workbench_call(agent_workbench_service.start_run, payload, synchronous=True)
        else:
            run = agent_workbench_service.start_run(payload, synchronous=False)
        run = agent_workbench_service.get_compact_run(str(run.get("run_id") or "")) or run
        return jsonify({"success": True, "run": run}), 200 if synchronous else 202
    except RejectedExecutionError as exc:
        return jsonify(build_rejected_execution_payload(exc, message="智能体任务队列繁忙，请稍后重试。")), 503
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        logger.error(f"提交智能体执行失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_workbench_bp.route("/runs/<run_id>/stop", methods=["POST"])
@agent_workbench_bp.route("/runs/<run_id>/stop/", methods=["POST"])
async def stop_workbench_run(run_id: str):
    """Kill the CLI process tree for one workbench run."""
    from server.app.core_tool.delegate_agent.run_controller import cli_run_controller

    body = await request.get_json(silent=True) or {}
    try:
        state = cli_run_controller.request_cancel(
            run_id,
            reason=str(body.get("reason") or "user_requested"),
        )
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    if not state:
        return jsonify({"success": False, "message": "CLI run not found"}), 404
    return jsonify({"success": True, "run": state}), 200


@agent_workbench_bp.route("/runs/<run_id>", methods=["GET"])
@agent_workbench_bp.route("/runs/<run_id>/", methods=["GET"])
async def get_run(run_id: str):
    try:
        run = agent_workbench_service.get_compact_run(run_id)
        if run is None:
            return jsonify({"success": False, "message": "run not found"}), 404
        return jsonify({"success": True, "run": run}), 200
    except Exception as exc:
        logger.error(f"获取智能体执行状态失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500
