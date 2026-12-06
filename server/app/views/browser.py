from __future__ import annotations

import logging
from typing import Any, Dict

from quart import Blueprint, jsonify, request

logger = logging.getLogger(__name__)

browser_bp = Blueprint("browser", __name__, url_prefix="/api/browser")


def _get_task_manager():
    from server.app.extend_util.browser.task_manager import browser_use_task_manager
    return browser_use_task_manager


@browser_bp.route("/run", methods=["POST"])
async def browser_run():
    """同步执行浏览器任务"""
    body = await request.get_json(silent=True) or {}
    instruction = str(body.get("instruction") or body.get("task") or "").strip()
    if not instruction:
        return jsonify({"success": False, "message": "instruction is required"}), 400

    from server.app.extend_util.browser.browser_agent import BrowserUseAgent

    task: Dict[str, Any] = {
        "task": instruction,
        "headless": bool(body.get("headless", False)),
        "max_steps": int(body.get("max_steps") or 20),
        "browser_type": str(body.get("browser_type") or "chromium"),
    }
    start_url = str(body.get("start_url") or "").strip()
    if start_url:
        task["task"] = f"打开 {start_url}，然后执行: {instruction}"

    try:
        agent = BrowserUseAgent()
        result = agent.run(task, data_manager=None, data_lock=None)
        return jsonify(result)
    except Exception as e:
        logger.exception("browser run failed")
        return jsonify({"success": False, "message": str(e)}), 500


@browser_bp.route("/submit", methods=["POST"])
async def browser_submit():
    """异步提交浏览器任务，返回 task_id"""
    body = await request.get_json(silent=True) or {}
    instruction = str(body.get("instruction") or body.get("task") or "").strip()
    if not instruction:
        return jsonify({"success": False, "message": "instruction is required"}), 400

    task: Dict[str, Any] = {
        "task": instruction,
        "headless": bool(body.get("headless", False)),
        "max_steps": int(body.get("max_steps") or 20),
        "browser_type": str(body.get("browser_type") or "chromium"),
    }
    start_url = str(body.get("start_url") or "").strip()
    if start_url:
        task["task"] = f"打开 {start_url}，然后执行: {instruction}"

    try:
        manager = _get_task_manager()
        task_id = manager.submit_task(task, data_manager=None)
        return jsonify({"success": True, "task_id": task_id})
    except Exception as e:
        logger.exception("browser submit failed")
        return jsonify({"success": False, "message": str(e)}), 500


@browser_bp.route("/status/<task_id>", methods=["GET"])
async def browser_status(task_id: str):
    """查询异步任务状态"""
    manager = _get_task_manager()
    status = manager.get_status(task_id)
    return jsonify(status)


@browser_bp.route("/sites", methods=["GET"])
async def browser_sites_list():
    """获取站点记忆列表"""
    from server.app.extend_util.browser.site_memory import site_memory
    sites = site_memory.list_all()
    return jsonify({"success": True, "sites": sites})


@browser_bp.route("/sites/<site_id>", methods=["PUT"])
async def browser_sites_update(site_id: str):
    """更新站点信息"""
    body = await request.get_json(silent=True) or {}
    from server.app.extend_util.browser.site_memory import site_memory
    updated = site_memory.update(site_id, body)
    if updated:
        return jsonify({"success": True, "message": "site updated"})
    return jsonify({"success": False, "message": "site not found"}), 404


@browser_bp.route("/sites", methods=["POST"])
async def browser_sites_add():
    """手动添加站点"""
    body = await request.get_json(silent=True) or {}
    url = str(body.get("url") or "").strip()
    name = str(body.get("name") or "").strip()
    if not url:
        return jsonify({"success": False, "message": "url is required"}), 400
    from server.app.extend_util.browser.site_memory import site_memory
    site = site_memory.add_site(url=url, name=name, tags=body.get("tags") or [])
    return jsonify({"success": True, "site": site})


@browser_bp.route("/sites/<site_id>", methods=["DELETE"])
async def browser_sites_delete(site_id: str):
    """删除站点记忆"""
    from server.app.extend_util.browser.site_memory import site_memory
    deleted = site_memory.delete(site_id)
    if deleted:
        return jsonify({"success": True, "message": "site deleted"})
    return jsonify({"success": False, "message": "site not found"}), 404
