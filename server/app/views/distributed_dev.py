from __future__ import annotations

import logging

from quart import Blueprint, jsonify, request

from server.app.core_tool.distributed_dev import distributed_dev_service
from server.app.core_tool.core.execution_lanes import (
    RejectedExecutionError,
    build_rejected_execution_payload,
    run_control_call,
)


logger = logging.getLogger("DistributedDevAPI")

distributed_dev_bp = Blueprint("distributed_dev", __name__, url_prefix="/api/distributed-dev")


@distributed_dev_bp.route("/inventory", methods=["GET"])
@distributed_dev_bp.route("/inventory/", methods=["GET"])
async def get_inventory():
    try:
        return jsonify(distributed_dev_service.build_inventory()), 200
    except Exception as exc:
        logger.error(f"获取 distributed-dev inventory 失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@distributed_dev_bp.route("/jobs", methods=["GET"])
@distributed_dev_bp.route("/jobs/", methods=["GET"])
async def list_jobs():
    try:
        return jsonify({"success": True, "jobs": distributed_dev_service.list_jobs()}), 200
    except Exception as exc:
        logger.error(f"获取 distributed-dev jobs 失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@distributed_dev_bp.route("/jobs", methods=["POST"])
@distributed_dev_bp.route("/jobs/", methods=["POST"])
async def create_job():
    try:
        payload = await request.get_json() or {}
        job = distributed_dev_service.create_job(payload)
        return jsonify({"success": True, "job": job}), 201
    except Exception as exc:
        logger.error(f"创建 distributed-dev job 失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@distributed_dev_bp.route("/jobs/<job_id>", methods=["GET"])
@distributed_dev_bp.route("/jobs/<job_id>/", methods=["GET"])
async def get_job(job_id: str):
    try:
        job = distributed_dev_service.get_job(job_id)
        if job is None:
            return jsonify({"success": False, "message": "job not found"}), 404
        return jsonify({"success": True, "job": job}), 200
    except Exception as exc:
        logger.error(f"获取 distributed-dev job 失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@distributed_dev_bp.route("/jobs/<job_id>", methods=["PUT"])
@distributed_dev_bp.route("/jobs/<job_id>/", methods=["PUT"])
async def update_job(job_id: str):
    try:
        payload = await request.get_json() or {}
        job = distributed_dev_service.update_job(job_id, payload)
        if job is None:
            return jsonify({"success": False, "message": "job not found"}), 404
        return jsonify({"success": True, "job": job}), 200
    except Exception as exc:
        logger.error(f"更新 distributed-dev job 失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@distributed_dev_bp.route("/jobs/<job_id>/workspace", methods=["GET"])
@distributed_dev_bp.route("/jobs/<job_id>/workspace/", methods=["GET"])
async def get_job_workspace(job_id: str):
    try:
        workspace = distributed_dev_service.get_job_workspace(job_id)
        if workspace is None:
            return jsonify({"success": False, "message": "job not found"}), 404
        return jsonify(workspace), 200
    except Exception as exc:
        logger.error(f"获取 distributed-dev workspace 失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@distributed_dev_bp.route("/jobs/<job_id>/files/read", methods=["POST"])
@distributed_dev_bp.route("/jobs/<job_id>/files/read/", methods=["POST"])
async def read_job_file(job_id: str):
    try:
        payload = await request.get_json() or {}
        result = distributed_dev_service.read_job_file(job_id, payload.get("path") or "")
        if result is None:
            return jsonify({"success": False, "message": "job not found"}), 404
        return jsonify(result), 200
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        logger.error(f"读取 distributed-dev 文件失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@distributed_dev_bp.route("/jobs/<job_id>/files/open", methods=["POST"])
@distributed_dev_bp.route("/jobs/<job_id>/files/open/", methods=["POST"])
async def open_job_path(job_id: str):
    try:
        payload = await request.get_json() or {}
        result = distributed_dev_service.open_job_path(job_id, payload.get("path") or "")
        if result is None:
            return jsonify({"success": False, "message": "job not found"}), 404
        return jsonify(result), 200
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        logger.error(f"打开 distributed-dev 文件失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@distributed_dev_bp.route("/jobs/<job_id>/files/reveal", methods=["POST"])
@distributed_dev_bp.route("/jobs/<job_id>/files/reveal/", methods=["POST"])
async def reveal_job_path(job_id: str):
    try:
        payload = await request.get_json() or {}
        result = distributed_dev_service.reveal_job_path(job_id, payload.get("path") or "")
        if result is None:
            return jsonify({"success": False, "message": "job not found"}), 404
        return jsonify(result), 200
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        logger.error(f"定位 distributed-dev 文件失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@distributed_dev_bp.route("/jobs/<job_id>/stages/<stage>/generate", methods=["POST"])
@distributed_dev_bp.route("/jobs/<job_id>/stages/<stage>/generate/", methods=["POST"])
async def generate_stage_artifact(job_id: str, stage: str):
    try:
        payload = await request.get_json() or {}
        job, artifact = await run_control_call(distributed_dev_service.generate_stage_artifact, job_id, stage, payload)
        if job is None:
            return jsonify({"success": False, "message": "job not found"}), 404
        return jsonify({"success": True, "job": job, "artifact": artifact}), 200
    except RejectedExecutionError as exc:
        return jsonify(build_rejected_execution_payload(exc, message="distributed-dev stage generation is busy.")), 503
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        logger.error(f"生成 distributed-dev stage artifact 失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@distributed_dev_bp.route("/jobs/<job_id>/stages/<stage>/generate-async", methods=["POST"])
@distributed_dev_bp.route("/jobs/<job_id>/stages/<stage>/generate-async/", methods=["POST"])
async def generate_stage_artifact_async(job_id: str, stage: str):
    try:
        payload = await request.get_json() or {}
        task = distributed_dev_service.start_stage_artifact_task(job_id, stage, payload, mode="generate")
        if task is None:
            return jsonify({"success": False, "message": "job not found"}), 404
        return jsonify({"success": True, "task": task}), 202
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        logger.error(f"后台生成 distributed-dev stage artifact 失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@distributed_dev_bp.route("/jobs/<job_id>/stages/<stage>/revise", methods=["POST"])
@distributed_dev_bp.route("/jobs/<job_id>/stages/<stage>/revise/", methods=["POST"])
async def revise_stage_artifact(job_id: str, stage: str):
    try:
        payload = await request.get_json() or {}
        job, artifact = await run_control_call(distributed_dev_service.revise_stage_artifact, job_id, stage, payload)
        if job is None:
            return jsonify({"success": False, "message": "job not found"}), 404
        return jsonify({"success": True, "job": job, "artifact": artifact}), 200
    except RejectedExecutionError as exc:
        return jsonify(build_rejected_execution_payload(exc, message="distributed-dev stage revision is busy.")), 503
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        logger.error(f"修改 distributed-dev stage artifact 失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@distributed_dev_bp.route("/jobs/<job_id>/stages/<stage>/revise-async", methods=["POST"])
@distributed_dev_bp.route("/jobs/<job_id>/stages/<stage>/revise-async/", methods=["POST"])
async def revise_stage_artifact_async(job_id: str, stage: str):
    try:
        payload = await request.get_json() or {}
        task = distributed_dev_service.start_stage_artifact_task(job_id, stage, payload, mode="revise")
        if task is None:
            return jsonify({"success": False, "message": "job not found"}), 404
        return jsonify({"success": True, "task": task}), 202
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        logger.error(f"后台修改 distributed-dev stage artifact 失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@distributed_dev_bp.route("/jobs/<job_id>/stages/<stage>/confirm", methods=["POST"])
@distributed_dev_bp.route("/jobs/<job_id>/stages/<stage>/confirm/", methods=["POST"])
async def confirm_stage(job_id: str, stage: str):
    try:
        job = distributed_dev_service.confirm_stage(job_id, stage)
        if job is None:
            return jsonify({"success": False, "message": "job not found"}), 404
        return jsonify({"success": True, "job": job}), 200
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        logger.error(f"确认 distributed-dev stage 失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@distributed_dev_bp.route("/jobs/<job_id>/plan-drafts", methods=["POST"])
@distributed_dev_bp.route("/jobs/<job_id>/plan-drafts/", methods=["POST"])
async def create_plan_draft(job_id: str):
    try:
        payload = await request.get_json() or {}
        job, draft = await run_control_call(distributed_dev_service.create_plan_draft, job_id, payload)
        if job is None:
            return jsonify({"success": False, "message": "job not found"}), 404
        return jsonify({"success": True, "job": job, "draft": draft}), 201
    except RejectedExecutionError as exc:
        return jsonify(build_rejected_execution_payload(exc, message="distributed-dev plan draft generation is busy.")), 503
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        logger.error(f"生成 distributed-dev plan draft 失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@distributed_dev_bp.route("/jobs/<job_id>/plan-drafts/async", methods=["POST"])
@distributed_dev_bp.route("/jobs/<job_id>/plan-drafts/async/", methods=["POST"])
async def create_plan_draft_async(job_id: str):
    try:
        payload = await request.get_json() or {}
        task = distributed_dev_service.start_plan_draft_task(job_id, payload)
        if task is None:
            return jsonify({"success": False, "message": "job not found"}), 404
        return jsonify({"success": True, "task": task}), 202
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        logger.error(f"后台生成 distributed-dev plan draft 失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@distributed_dev_bp.route("/jobs/<job_id>/plan-drafts/<draft_id>", methods=["GET"])
@distributed_dev_bp.route("/jobs/<job_id>/plan-drafts/<draft_id>/", methods=["GET"])
async def get_plan_draft(job_id: str, draft_id: str):
    try:
        job, draft = distributed_dev_service.get_plan_draft(job_id, draft_id)
        if job is None:
            return jsonify({"success": False, "message": "job not found"}), 404
        if draft is None:
            return jsonify({"success": False, "message": "draft not found"}), 404
        return jsonify({"success": True, "job": job, "draft": draft}), 200
    except Exception as exc:
        logger.error(f"获取 distributed-dev plan draft 失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@distributed_dev_bp.route("/jobs/<job_id>/plan-drafts/<draft_id>/apply", methods=["POST"])
@distributed_dev_bp.route("/jobs/<job_id>/plan-drafts/<draft_id>/apply/", methods=["POST"])
async def apply_plan_draft(job_id: str, draft_id: str):
    try:
        payload = await request.get_json() or {}
        job, draft, subtasks = distributed_dev_service.apply_plan_draft(job_id, draft_id, payload)
        if job is None:
            return jsonify({"success": False, "message": "job not found"}), 404
        if draft is None:
            return jsonify({"success": False, "message": "draft not found"}), 404
        return jsonify({"success": True, "job": job, "draft": draft, "subtasks": subtasks}), 200
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        logger.error(f"应用 distributed-dev plan draft 失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@distributed_dev_bp.route("/jobs/<job_id>/subtasks", methods=["POST"])
@distributed_dev_bp.route("/jobs/<job_id>/subtasks/", methods=["POST"])
async def add_subtask(job_id: str):
    try:
        payload = await request.get_json() or {}
        job, subtask = distributed_dev_service.add_subtask(job_id, payload)
        if job is None:
            return jsonify({"success": False, "message": "job not found"}), 404
        return jsonify({"success": True, "job": job, "subtask": subtask}), 201
    except Exception as exc:
        logger.error(f"新增 distributed-dev subtask 失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@distributed_dev_bp.route("/jobs/<job_id>/subtasks/<subtask_id>", methods=["PUT"])
@distributed_dev_bp.route("/jobs/<job_id>/subtasks/<subtask_id>/", methods=["PUT"])
async def update_subtask(job_id: str, subtask_id: str):
    try:
        payload = await request.get_json() or {}
        job, subtask = distributed_dev_service.update_subtask(job_id, subtask_id, payload)
        if job is None:
            return jsonify({"success": False, "message": "job not found"}), 404
        if subtask is None:
            return jsonify({"success": False, "message": "subtask not found"}), 404
        return jsonify({"success": True, "job": job, "subtask": subtask}), 200
    except Exception as exc:
        logger.error(f"更新 distributed-dev subtask 失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@distributed_dev_bp.route("/jobs/<job_id>/subtasks/<subtask_id>/dispatch", methods=["POST"])
@distributed_dev_bp.route("/jobs/<job_id>/subtasks/<subtask_id>/dispatch/", methods=["POST"])
async def dispatch_subtask(job_id: str, subtask_id: str):
    try:
        payload = await request.get_json() or {}
        job, subtask, result = await run_control_call(distributed_dev_service.dispatch_subtask, job_id, subtask_id, payload)
        if job is None:
            return jsonify({"success": False, "message": "job not found"}), 404
        if subtask is None:
            return jsonify({"success": False, "message": "subtask not found"}), 404
        status_code = 200 if result and result.get("completion_status") == "completed" else 202
        return jsonify({"success": True, "job": job, "subtask": subtask, "result": result}), status_code
    except RejectedExecutionError as exc:
        return jsonify(build_rejected_execution_payload(exc, message="distributed-dev subtask dispatch is busy.")), 503
    except Exception as exc:
        logger.error(f"分发 distributed-dev subtask 失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@distributed_dev_bp.route("/jobs/<job_id>/subtasks/<subtask_id>/dispatch-async", methods=["POST"])
@distributed_dev_bp.route("/jobs/<job_id>/subtasks/<subtask_id>/dispatch-async/", methods=["POST"])
async def dispatch_subtask_async(job_id: str, subtask_id: str):
    try:
        payload = await request.get_json() or {}
        task = distributed_dev_service.start_subtask_dispatch_task(job_id, subtask_id, payload)
        if task is None:
            return jsonify({"success": False, "message": "job not found"}), 404
        return jsonify({"success": True, "task": task}), 202
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        logger.error(f"后台分发 distributed-dev subtask 失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@distributed_dev_bp.route("/jobs/<job_id>/subtasks/dispatch-batch", methods=["POST"])
@distributed_dev_bp.route("/jobs/<job_id>/subtasks/dispatch-batch/", methods=["POST"])
async def dispatch_subtasks_batch(job_id: str):
    try:
        payload = await request.get_json() or {}
        job, batch = await run_control_call(distributed_dev_service.dispatch_ready_subtasks, job_id, payload)
        if job is None:
            return jsonify({"success": False, "message": "job not found"}), 404
        return jsonify({"success": True, "job": job, "batch": batch}), 200
    except RejectedExecutionError as exc:
        return jsonify(build_rejected_execution_payload(exc, message="distributed-dev batch dispatch is busy.")), 503
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        logger.error(f"批量分发 distributed-dev subtasks 失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@distributed_dev_bp.route("/jobs/<job_id>/subtasks/dispatch-batch-async", methods=["POST"])
@distributed_dev_bp.route("/jobs/<job_id>/subtasks/dispatch-batch-async/", methods=["POST"])
async def dispatch_subtasks_batch_async(job_id: str):
    try:
        payload = await request.get_json() or {}
        task = distributed_dev_service.start_batch_dispatch_task(job_id, payload)
        if task is None:
            return jsonify({"success": False, "message": "job not found"}), 404
        return jsonify({"success": True, "task": task}), 202
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        logger.error(f"后台批量分发 distributed-dev subtasks 失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@distributed_dev_bp.route("/background-tasks/<task_id>", methods=["GET"])
@distributed_dev_bp.route("/background-tasks/<task_id>/", methods=["GET"])
async def get_background_task(task_id: str):
    try:
        task = distributed_dev_service.get_background_task(task_id)
        if task is None:
            return jsonify({"success": False, "message": "task not found"}), 404
        return jsonify({"success": True, "task": task}), 200
    except Exception as exc:
        logger.error(f"获取 distributed-dev background task 失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@distributed_dev_bp.route("/jobs/<job_id>/background-tasks", methods=["GET"])
@distributed_dev_bp.route("/jobs/<job_id>/background-tasks/", methods=["GET"])
async def list_job_background_tasks(job_id: str):
    try:
        return jsonify({"success": True, "tasks": distributed_dev_service.list_background_tasks(job_id)}), 200
    except Exception as exc:
        logger.error(f"获取 distributed-dev background task 列表失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500


@distributed_dev_bp.route("/jobs/<job_id>/subtasks/<subtask_id>/result", methods=["POST"])
@distributed_dev_bp.route("/jobs/<job_id>/subtasks/<subtask_id>/result/", methods=["POST"])
async def record_subtask_result(job_id: str, subtask_id: str):
    try:
        payload = await request.get_json() or {}
        job, subtask = distributed_dev_service.record_subtask_result(job_id, subtask_id, payload)
        if job is None:
            return jsonify({"success": False, "message": "job not found"}), 404
        if subtask is None:
            return jsonify({"success": False, "message": "subtask not found"}), 404
        return jsonify({"success": True, "job": job, "subtask": subtask}), 200
    except Exception as exc:
        logger.error(f"记录 distributed-dev subtask result 失败: {exc}")
        return jsonify({"success": False, "message": str(exc)}), 500
