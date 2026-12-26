# coding=utf-8
from __future__ import annotations

import os
from pathlib import Path

apps = None


def _sanitize_proxy_env() -> None:
    """Drop bracketed IPv6 entries that httpx cannot parse.

    A ``NO_PROXY`` containing ``[::1]`` makes every outbound LLM request fail
    with ``Invalid port: ':1]'``.  Keep the plain host entries and move on.
    """
    for key in ("NO_PROXY", "no_proxy"):
        raw = str(os.getenv(key) or "").strip()
        if not raw:
            continue
        cleaned = [
            part.strip()
            for part in raw.split(",")
            if part.strip() and not part.strip().startswith("[")
        ]
        os.environ[key] = ",".join(cleaned)


_CORS_ALLOWED_ORIGINS = {
    "http://localhost:5090",
    "http://localhost:5091",
    "http://localhost:5092",
    "http://127.0.0.1:5090",
    "http://127.0.0.1:5091",
    "http://127.0.0.1:5092",
}


def _apply_cors_headers(response, origin: str) -> None:
    allowed = str(origin or "").strip()
    if not allowed or allowed not in _CORS_ALLOWED_ORIGINS:
        return
    response.headers["Access-Control-Allow-Origin"] = allowed
    response.headers["Access-Control-Allow-Credentials"] = "true"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS, DELETE, PUT, PATCH"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
    response.headers["Vary"] = "Origin"


def create_app():
    global apps
    if apps is not None:
        return apps

    _sanitize_proxy_env()

    from quart import Quart, Response, abort, jsonify, request, send_from_directory
    from quart_cors import cors

    from server.app.runtime import (
        get_data_path,
        get_log_dir,
        get_frontend_dist_path,
        get_project_root,
        get_runtime_root,
        is_browser_automation_enabled,
        is_desktop_mode,
        is_knowledge_base_enabled,
    )
    from server.app.views import charts, chat, connect, public, user
    from server.app.views.life import life_bp
    from server.app.views.agent import agent_bp
    from server.app.views.agent_workbench import agent_workbench_bp
    from server.app.core_tool.agent_workbench import agent_workbench_service
    from server.app.views.distributed_dev import distributed_dev_bp
    from server.app.views.home import home_bp
    from server.app.views.kb import mod as kb_mod, pending_mod
    from server.app.views.multi_agent import multi_agent_bp
    from server.app.views.capability_registry import capability_registry_bp
    from server.app.views.semantic_memory import semantic_memory_bp
    from server.app.views.project_memory import project_memory_bp
    from server.app.views.skills import skills_bp
    from server.app.views.task_trigger import task_trigger_bp
    from server.app.extend_util.task_trigger import task_trigger_service
    from server.app.views.source_hub import source_hub_bp
    from server.app.views.topic_news import topic_news_bp
    from server.app.views.workspace import workspace_bp
    from server.app.views.voice_chat import voice_bp
    from server.app.views.children import children_bp
    from server.app.core_tool.delegate_agent.children import (
        start_worker_upload_cleanup_scheduler,
        stop_worker_upload_cleanup_scheduler,
    )

    desktop_mode = is_desktop_mode()
    frontend_dist = get_frontend_dist_path()

    app = Quart(__name__)
    if not desktop_mode:
        # CORS is applied with response hooks instead of wrapper middleware:
        # wrapping the ASGI app with quart-cors breaks WebSocket upgrades
        # (the terminal bridge then fails with HTTP 400).

        @app.before_request
        async def handle_preflight():
            if request.method == "OPTIONS" and not request.path.startswith("/api/voice-chat/panel/"):
                response = Response()
                _apply_cors_headers(response, request.headers.get("Origin", ""))
                return response

        @app.after_request
        async def apply_cors_headers(response):
            _apply_cors_headers(response, request.headers.get("Origin", ""))
            return response

    @app.before_serving
    async def start_background_services():
        if str(os.getenv("CHACO_DISABLE_BACKGROUND_SERVICES", "")).strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }:
            return
        task_trigger_service.start_scheduler(interval_seconds=30)
        agent_workbench_service.start_inbox_cleanup_scheduler()
        agent_workbench_service.start_role_schedule_scheduler()
        start_worker_upload_cleanup_scheduler()
        from server.app.core_tool.core.main_manager.schedule_scheduler import start_schedule_scheduler

        start_schedule_scheduler()
        try:
            from server.app.core_tool.core.main_manager.memory_vector_warmup import (
                memory_vector_warmup_service,
            )

            memory_vector_warmup_service.start()
        except Exception as warmup_exc:
            import logging

            logging.getLogger(__name__).warning(
                "memory vector warmup failed to start: %s", warmup_exc
            )
        try:
            from server.app.core_tool.services.life_events.scheduler import (
                start_life_structure_scheduler,
            )

            start_life_structure_scheduler()
        except Exception as life_sched_exc:
            import logging

            logging.getLogger(__name__).warning(
                "life structure scheduler failed to start: %s", life_sched_exc
            )
        # A package queue that survived a restart is resumed here.  This only
        # starts worker threads, so it must not block the serving hook.
        try:
            import threading

            from server.app.core_tool.delegate_agent.service import delegate_agent_service

            threading.Thread(
                target=delegate_agent_service.resume_pending_queues,
                name="chaco-queue-startup-recovery",
                daemon=True,
            ).start()
            # Unanswered question.json falls back to its default after the
            # timeout; the watchdog only starts a thread.
            threading.Thread(
                target=delegate_agent_service.start_question_watchdog,
                name="chaco-question-watchdog-start",
                daemon=True,
            ).start()
        except Exception:
            import logging

            logging.getLogger(__name__).warning(
                "task package queue recovery failed to start", exc_info=True
            )

    @app.after_serving
    async def stop_background_services():
        from server.app.runtime.voice_plugin import voice_plugin

        voice_plugin.stop()
        task_trigger_service.stop_scheduler()
        agent_workbench_service.stop_inbox_cleanup_scheduler()
        agent_workbench_service.stop_role_schedule_scheduler()
        try:
            from server.app.core_tool.delegate_agent.run_controller import cli_run_controller

            cli_run_controller.cancel_all(scope="workbench")
        except Exception:
            pass
        stop_worker_upload_cleanup_scheduler()
        try:
            from server.app.core_tool.core.main_manager.schedule_scheduler import stop_schedule_scheduler

            stop_schedule_scheduler()
        except Exception:
            pass
        try:
            from server.app.core_tool.delegate_agent.interactive_terminal import (
                interactive_terminal_manager,
            )

            await interactive_terminal_manager.close_all()
        except Exception:
            pass
        try:
            from server.app.core_tool.services.life_events.scheduler import (
                stop_life_structure_scheduler,
            )

            stop_life_structure_scheduler()
        except Exception:
            pass

    app.register_blueprint(chat.mod)
    app.register_blueprint(connect.mod)
    app.register_blueprint(life_bp)
    app.register_blueprint(user.mod)
    app.register_blueprint(charts.mod)
    app.register_blueprint(public.mod)
    app.register_blueprint(agent_bp)
    app.register_blueprint(children_bp)
    app.register_blueprint(agent_workbench_bp)
    app.register_blueprint(task_trigger_bp)
    app.register_blueprint(multi_agent_bp)
    app.register_blueprint(capability_registry_bp)
    app.register_blueprint(skills_bp)
    app.register_blueprint(home_bp)
    app.register_blueprint(semantic_memory_bp)
    app.register_blueprint(project_memory_bp)
    app.register_blueprint(workspace_bp)
    app.register_blueprint(voice_bp)
    app.register_blueprint(source_hub_bp)
    app.register_blueprint(topic_news_bp)
    if is_knowledge_base_enabled():
        app.register_blueprint(kb_mod)
    app.register_blueprint(pending_mod)
    if is_browser_automation_enabled():
        from server.app.views.browser import browser_bp

        app.register_blueprint(browser_bp)
    app.register_blueprint(distributed_dev_bp)
    @app.route("/api/system/directories", methods=["GET"])
    async def system_directories():
        """Minimal folder browser used by the workspace picker.

        The desktop app prefers its native dialog; browsers fall back here so a
        role workspace can still be chosen without typing an absolute path.
        """
        from pathlib import Path as _Path

        raw = str(request.args.get("path") or "").strip()
        base = _Path(raw).expanduser() if raw else _Path.home()
        try:
            base = base.resolve()
        except OSError:
            return jsonify({"success": False, "error": "路径无法解析"}), 400
        if not base.is_dir():
            return jsonify({"success": False, "error": "目录不存在"}), 400
        items = []
        try:
            for child in sorted(base.iterdir(), key=lambda item: item.name.lower()):
                if child.name.startswith("."):
                    continue
                try:
                    if child.is_dir():
                        items.append({"name": child.name, "path": str(child)})
                except OSError:
                    continue
        except OSError as exc:
            return jsonify({"success": False, "error": str(exc)}), 400
        parent = str(base.parent) if base.parent != base else ""
        return jsonify({"success": True, "path": str(base), "parent": parent, "directories": items[:500]})

    @app.route("/api/system/health", methods=["GET"])
    async def system_health():
        try:
            from server.app.core_tool.core.main_manager.memory_vector_warmup import (
                memory_vector_warmup_service,
            )

            memory_vector_status = memory_vector_warmup_service.get_status()
        except Exception as warmup_exc:
            memory_vector_status = {"state": "unknown", "error": str(warmup_exc)}
        try:
            from server.app.core_tool.core.main_manager.vector_store import local_search_index

            local_index_backend = local_search_index.vector_backend
        except Exception as search_exc:
            local_index_backend = "unavailable"
        return jsonify(
            {
                "status": "ok",
                "desktop_mode": desktop_mode,
                "frontend_ready": bool(frontend_dist and frontend_dist.exists()),
                "pid": os.getpid(),
                "project_root": str(get_project_root()),
                "runtime_root": str(get_runtime_root()),
                "data_path": str(get_data_path()),
                "log_dir": str(get_log_dir()),
                "chaco_root": str(get_data_path() / "chaco"),
                "memory_vector_warmup": memory_vector_status,
                "local_index_backend": local_index_backend,
            }
        )

    @app.route("/", defaults={"path": ""}, methods=["GET"])
    @app.route("/<path:path>", methods=["GET"])
    async def route_index(path: str):
        if not frontend_dist or not frontend_dist.exists() or path.startswith("api/"):
            if not path:
                return jsonify({"message": "You Got It!"})
            return jsonify({"message": "DEBUG: 404 Not Found"}), 404

        dist_root = Path(frontend_dist).resolve()
        requested = (dist_root / path).resolve() if path else (dist_root / "index.html").resolve()
        try:
            requested.relative_to(dist_root)
        except ValueError:
            abort(403)

        if path and requested.is_file():
            return await send_from_directory(str(dist_root), path)
        if path and "." in Path(path).name:
            abort(404)
        return await send_from_directory(str(dist_root), "index.html")

    @app.errorhandler(404)
    def page_not_found(e):
        return jsonify({"message": "DEBUG: " + str(e)}), 404

    @app.errorhandler(403)
    def forbidden(e):
        return jsonify({"message": str(e)}), 403

    # Worker shared-file routes stream directly to disk and accept up to 2 GiB.
    # Other routes retain their own, narrower application-level validation.
    app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024 * 1024 + 1024 * 1024

    apps = app
    return app
