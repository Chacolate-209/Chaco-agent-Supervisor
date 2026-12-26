from quart import Blueprint, Response, jsonify, request, stream_with_context, websocket
import asyncio
import json
import logging
import uuid
import time
from datetime import datetime
from pathlib import Path

from server.app.core_tool.agent_workbench import agent_workbench_service
from server.app.core_tool.delegate_agent.config import DelegateAgentConfigStore
from server.app.core_tool.delegate_agent.external import run_local_external
from server.app.core_tool.delegate_agent.local_provider_queue import (
    build_local_provider_cache_key,
    local_provider_dispatch_queue,
)
from server.app.core_tool.delegate_agent.local_provider_session import (
    local_provider_session_store,
    resolve_provider_session_strategy,
    session_messages_to_entries,
)
from server.app.core_tool.remote_devices import (
    build_local_device_info,
    build_workbench_inventory,
    normalize_device_config,
    resolve_local_provider,
)
from server.app.core_tool.core.execution_lanes import run_control_call
from server.app.core_tool.core.message_cache import message_cache_manager
from server.app.core_tool.core.workspace_layout import (
    bind_providers_to_workspace,
    ensure_runtime_workspace,
    same_workspace,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("AgentAPI")


agent_bp = Blueprint("agent", __name__, url_prefix="/api/agent")


def _build_remote_device_config_response(config):
    from server.app.core_tool.delegate_agent.cli_install import apply_configured_binaries, detect_cli_installs

    cfg = config if isinstance(config, dict) else {}
    return {
        "device": cfg.get("device") if isinstance(cfg.get("device"), dict) else {},
        "policy": cfg.get("policy") if isinstance(cfg.get("policy"), dict) else {},
        "providers": cfg.get("providers") if isinstance(cfg.get("providers"), dict) else {},
        "provider_installs": apply_configured_binaries(
            detect_cli_installs(),
            cfg.get("providers") if isinstance(cfg.get("providers"), dict) else {},
        ),
        "local_device": build_local_device_info(cfg).to_dict(),
        "config_path": str(DelegateAgentConfigStore().path),
    }

@agent_bp.route("", methods=["GET"])
@agent_bp.route("/", methods=["GET"])
async def list_agents():
    """Compatibility view backed by the canonical Workbench profile service."""
    try:
        return jsonify({"agents": agent_workbench_service.list_profiles()})
    except Exception as exc:
        logger.error(f"获取智能体列表失败: {exc}")
        return jsonify({"error": str(exc)}), 500


@agent_bp.route("/<agent_id>", methods=["PUT"])
async def update_agent(agent_id):
    try:
        profile = agent_workbench_service.update_profile(agent_id, await request.get_json() or {})
        if profile is None:
            return jsonify({"error": "智能体不存在"}), 404
        return jsonify({"message": f"智能体 {profile['name']} 更新成功", "agent": profile}), 200
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        logger.error(f"更新智能体失败: {exc}")
        return jsonify({"error": str(exc)}), 500


@agent_bp.route("/<agent_id>", methods=["DELETE"])
async def delete_agent(agent_id):
    try:
        profile = agent_workbench_service.delete_profile(agent_id)
        if profile is None:
            return jsonify({"error": "智能体不存在"}), 404
        return jsonify({"message": f"智能体 {profile.get('name') or agent_id} 删除成功"}), 200
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        logger.error(f"删除智能体失败: {exc}")
        return jsonify({"error": str(exc)}), 500


@agent_bp.route("/cli-runs/<run_id>/events", methods=["GET"])
@agent_bp.route("/cli-runs/<run_id>/events/", methods=["GET"])
async def stream_cli_run_events(run_id: str):
    """Scope-neutral SSE endpoint for a read-only CLI terminal transcript."""
    from server.app.core_tool.delegate_agent.cli_events import cli_run_event_store

    try:
        after = max(0, int(request.args.get("after") or 0), int(request.headers.get("Last-Event-ID") or 0))
    except (TypeError, ValueError):
        return jsonify({"success": False, "message": "invalid after sequence"}), 400

    @stream_with_context
    async def event_stream():
        nonlocal after
        yield f"event: connected\ndata: {json.dumps({'run_id': run_id, 'after': after}, ensure_ascii=False)}\n\n"
        while True:
            events = cli_run_event_store.read(run_id, after=after, limit=500)
            for event in events:
                after = max(after, int(event.get("seq") or after))
                yield f"id: {after}\nevent: cli_event\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
            if any(
                str(item.get("status") or "").lower() in {"completed", "failed", "cancelled"}
                for item in events
            ):
                yield "event: finished\ndata: {}\n\n"
                break
            yield ": heartbeat\n\n"
            await asyncio.sleep(0.35)

    response = Response(event_stream(), mimetype="text/event-stream")
    response.headers["Cache-Control"] = "no-cache"
    response.headers["Connection"] = "keep-alive"
    response.headers["X-Accel-Buffering"] = "no"
    return response


@agent_bp.route("/cli-runs/<run_id>", methods=["GET"])
@agent_bp.route("/cli-runs/<run_id>/", methods=["GET"])
async def get_cli_run_state(run_id: str):
    """Return the durable lifecycle state without exposing prompts or env."""
    from server.app.core_tool.delegate_agent.run_controller import cli_run_controller

    try:
        state = cli_run_controller.get(run_id)
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    if not state:
        return jsonify({"success": False, "message": "CLI run not found"}), 404
    return jsonify({"success": True, "run": state}), 200


@agent_bp.route("/cli-runs/<run_id>/stop", methods=["POST"])
@agent_bp.route("/cli-runs/<run_id>/stop/", methods=["POST"])
async def stop_cli_run(run_id: str):
    """Cancel the known process tree for one supervisor-owned CLI run."""
    from server.app.core_tool.delegate_agent.cli_events import cli_run_event_store
    from server.app.core_tool.delegate_agent.run_controller import cli_run_controller

    body = await request.get_json(silent=True) or {}
    try:
        state = await asyncio.to_thread(
            cli_run_controller.request_cancel,
            run_id,
            reason=str(body.get("reason") or "user_requested"),
        )
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    if not state:
        return jsonify({"success": False, "message": "CLI run not found"}), 404
    cli_run_event_store.lifecycle(
        run_id,
        "status",
        text="已请求停止当前 CLI 任务。",
        status=str(state.get("status") or "cancelling"),
    )
    return jsonify({"success": True, "run": state}), 202


@agent_bp.route("/cli-runs/<run_id>/instruction", methods=["POST"])
@agent_bp.route("/cli-runs/<run_id>/instruction/", methods=["POST"])
async def instruct_cli_run(run_id: str):
    """Queue a steer/continue note for the next safe CLI turn boundary."""
    from server.app.core_tool.delegate_agent.cli_events import cli_run_event_store
    from server.app.core_tool.delegate_agent.run_controller import cli_run_controller

    body = await request.get_json(silent=True) or {}
    try:
        state = cli_run_controller.queue_instruction(
            run_id,
            str(body.get("instruction") or body.get("text") or ""),
            kind=str(body.get("kind") or "steer"),
        )
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    if not state:
        return jsonify({"success": False, "message": "CLI run not found"}), 404
    cli_run_event_store.lifecycle(
        run_id,
        "status",
        text="已记录运行中指令，将在当前 CLI 回合结束后继续。",
        status=str(state.get("status") or "running"),
    )
    return jsonify({"success": True, "run": state}), 202


@agent_bp.route("/cli-providers", methods=["GET"])
@agent_bp.route("/cli-providers/", methods=["GET"])
async def list_cli_providers_view():
    try:
        from server.app.core_tool.delegate_agent.cli_install import (
            apply_configured_binaries,
            detect_cli_installs,
            ensure_default_providers,
        )
        from server.app.core_tool.delegate_agent.config import DEFAULT_CONFIG

        store = DelegateAgentConfigStore()
        cfg = store.load()
        providers = ensure_default_providers(
            cfg.get("providers") if isinstance(cfg.get("providers"), dict) else {},
            defaults=DEFAULT_CONFIG.get("providers"),
        )
        installs = apply_configured_binaries(detect_cli_installs(), providers)
        from server.app.core_tool.delegate_agent.cli_quick_install import list_cli_install_options

        return jsonify(
            {
                "success": True,
                "providers": providers,
                "installs": installs,
                "install_options": list_cli_install_options(),
            }
        ), 200
    except Exception as e:
        logger.error("list cli providers failed: %s", e)
        return jsonify({"success": False, "message": str(e)}), 500


@agent_bp.route("/cli-providers/install", methods=["POST"])
@agent_bp.route("/cli-providers/install/", methods=["POST"])
async def install_cli_provider_view():
    """Start one fixed, provider-specific installer in the background."""
    try:
        from server.app.core_tool.delegate_agent.cli_quick_install import cli_install_job_store

        data = await request.get_json() or {}
        job = cli_install_job_store.start(str(data.get("provider") or ""))
        return jsonify({"success": True, "job": job}), 202
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        logger.error("start cli install failed: %s", exc)
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_bp.route("/cli-providers/install/<job_id>", methods=["GET"])
@agent_bp.route("/cli-providers/install/<job_id>/", methods=["GET"])
async def get_cli_provider_install_view(job_id: str):
    try:
        from server.app.core_tool.delegate_agent.cli_quick_install import cli_install_job_store

        job = cli_install_job_store.get(job_id)
        if not job:
            return jsonify({"success": False, "message": "安装任务不存在"}), 404
        return jsonify({"success": True, "job": job}), 200
    except Exception as exc:
        logger.error("get cli install failed: %s", exc)
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_bp.route("/cli-providers/models", methods=["GET"])
@agent_bp.route("/cli-providers/models/", methods=["GET"])
async def list_cli_provider_models_view():
    try:
        from server.app.core_tool.delegate_agent.model_catalog import discover_model_catalogs

        refresh = str(request.args.get("refresh") or "").strip().lower() in {"1", "true", "yes"}
        catalogs = await asyncio.to_thread(discover_model_catalogs, refresh=refresh)
        return jsonify({"success": True, "catalogs": catalogs}), 200
    except Exception as e:
        logger.error("list cli provider models failed: %s", e)
        return jsonify({"success": False, "message": str(e)}), 500


@agent_bp.route("/cli-providers/import", methods=["POST"])
@agent_bp.route("/cli-providers/import/", methods=["POST"])
async def import_cli_providers_view():
    try:
        from server.app.core_tool.delegate_agent.cli_install import (
            apply_configured_binaries,
            detect_cli_installs,
            ensure_default_providers,
        )
        from server.app.core_tool.delegate_agent.config import DEFAULT_CONFIG

        store = DelegateAgentConfigStore()
        cfg = store.load()
        providers = ensure_default_providers(
            cfg.get("providers") if isinstance(cfg.get("providers"), dict) else {},
            defaults=DEFAULT_CONFIG.get("providers"),
        )
        installs = apply_configured_binaries(detect_cli_installs(), providers)
        imported = []
        for name, info in installs.items():
            if not info.get("callable"):
                continue
            current = providers.get(name) if isinstance(providers.get(name), dict) else {}
            merged = dict(current)
            if info.get("home_dir"):
                merged["homeDir"] = info["home_dir"]
            if info.get("binary_path") and not merged.get("binaryPath"):
                merged["binaryPath"] = info["binary_path"]
            merged["enabled"] = True
            providers[name] = merged
            imported.append(name)
        cfg["providers"] = providers
        store.save(cfg)
        return jsonify({"success": True, "imported": imported, "providers": providers, "installs": installs}), 200
    except Exception as e:
        logger.error("import cli providers failed: %s", e)
        return jsonify({"success": False, "message": str(e)}), 500


@agent_bp.route("/cli-providers/register", methods=["POST"])
@agent_bp.route("/cli-providers/register/", methods=["POST"])
async def register_cli_provider_view():
    try:
        from server.app.core_tool.delegate_agent.cli_install import ensure_default_providers, register_cli_home
        from server.app.core_tool.delegate_agent.config import DEFAULT_CONFIG

        data = await request.get_json() or {}
        from server.app.core_tool.delegate_agent.providers import normalize_provider_id

        name = normalize_provider_id(data.get("provider") or data.get("name"))
        home_dir = str(data.get("home_dir") or data.get("homeDir") or "").strip()
        binary_path = str(data.get("binary_path") or data.get("binaryPath") or "").strip()
        info = register_cli_home(name, home_dir, binary_path=binary_path)
        store = DelegateAgentConfigStore()
        cfg = store.load()
        providers = ensure_default_providers(
            cfg.get("providers") if isinstance(cfg.get("providers"), dict) else {},
            defaults=DEFAULT_CONFIG.get("providers"),
        )
        current = providers.get(name) if isinstance(providers.get(name), dict) else {}
        merged = dict(current)
        merged["homeDir"] = info.get("home_dir") or home_dir
        if binary_path:
            merged["binaryPath"] = binary_path
        merged["enabled"] = True
        providers[name] = merged
        cfg["providers"] = providers
        store.save(cfg)
        return jsonify({"success": True, "provider": name, "install": info, "providers": providers}), 200
    except ValueError as e:
        return jsonify({"success": False, "message": str(e)}), 400
    except Exception as e:
        logger.error("register cli provider failed: %s", e)
        return jsonify({"success": False, "message": str(e)}), 500


@agent_bp.route("/cli-providers", methods=["PUT"])
@agent_bp.route("/cli-providers/", methods=["PUT"])
async def save_cli_providers_view():
    try:
        from server.app.core_tool.delegate_agent.cli_install import ensure_default_providers
        from server.app.core_tool.delegate_agent.config import DEFAULT_CONFIG

        data = await request.get_json() or {}
        provider_payload = data.get("providers") if isinstance(data.get("providers"), dict) else data
        store = DelegateAgentConfigStore()
        cfg = store.load()
        current_providers = cfg.get("providers") if isinstance(cfg.get("providers"), dict) else {}
        next_providers = ensure_default_providers(current_providers, defaults=DEFAULT_CONFIG.get("providers"))
        for provider_name, provider_cfg in (provider_payload or {}).items():
            if not isinstance(provider_cfg, dict):
                continue
            base_cfg = next_providers.get(provider_name) if isinstance(next_providers.get(provider_name), dict) else {}
            merged = dict(base_cfg)
            merged.update(provider_cfg)
            next_providers[str(provider_name)] = merged
        cfg["providers"] = next_providers
        store.save(cfg)
        return jsonify({"success": True, "providers": next_providers}), 200
    except Exception as e:
        logger.error("save cli providers failed: %s", e)
        return jsonify({"success": False, "message": str(e)}), 500


@agent_bp.route("/remote-devices/config", methods=["GET"])
@agent_bp.route("/remote-devices/config/", methods=["GET"])
async def get_remote_device_config_view():
    try:
        config = DelegateAgentConfigStore().load()
        return jsonify(_build_remote_device_config_response(config)), 200
    except Exception as e:
        logger.error("get remote device config failed: %s", e)
        return jsonify({"error": str(e)}), 500


@agent_bp.route("/remote-devices/config", methods=["PUT"])
@agent_bp.route("/remote-devices/config/", methods=["PUT"])
async def save_remote_device_config_view():
    try:
        data = await request.get_json() or {}
        payload = data.get("device") if isinstance(data.get("device"), dict) else data
        provider_payload = data.get("providers") if isinstance(data.get("providers"), dict) else None
        policy_payload = data.get("policy") if isinstance(data.get("policy"), dict) else None
        store = DelegateAgentConfigStore()
        config = store.load()
        current_device = config.get("device") if isinstance(config.get("device"), dict) else {}
        config["device"] = normalize_device_config(payload, current=current_device)
        if isinstance(provider_payload, dict):
            current_providers = config.get("providers") if isinstance(config.get("providers"), dict) else {}
            next_providers = dict(current_providers)
            for provider_name, provider_cfg in provider_payload.items():
                if not isinstance(provider_cfg, dict):
                    continue
                base_cfg = next_providers.get(provider_name) if isinstance(next_providers.get(provider_name), dict) else {}
                merged_cfg = dict(base_cfg)
                merged_cfg.update(provider_cfg)
                next_providers[str(provider_name)] = merged_cfg
            config["providers"] = next_providers
        if isinstance(policy_payload, dict):
            from server.app.core_tool.delegate_agent.config import normalize_schedulable_providers
            from server.app.core_tool.delegate_agent.providers import LOCAL_CLI_PROVIDERS, normalize_provider_id

            current_policy = config.get("policy") if isinstance(config.get("policy"), dict) else {}
            next_policy = dict(current_policy)
            if "schedulableProviders" in policy_payload:
                next_policy["schedulableProviders"] = normalize_schedulable_providers(
                    policy_payload.get("schedulableProviders"),
                    fallback=current_policy.get("schedulableProviders") or ("codex",),
                )
            next_policy.pop("consultantProvider", None)
            if "roleAuthorProvider" in policy_payload:
                provider = normalize_provider_id(policy_payload["roleAuthorProvider"])
                if provider not in LOCAL_CLI_PROVIDERS:
                    return jsonify({"error": "请选择有效的角色档案起草 CLI。"}), 400
                next_policy["roleAuthorProvider"] = provider
            config["policy"] = next_policy
        saved = store.save(config)
        response = _build_remote_device_config_response(saved)
        response["message"] = "Remote device config saved successfully."
        return jsonify(response), 200
    except Exception as e:
        logger.error("save remote device config failed: %s", e)
        return jsonify({"error": str(e)}), 500


@agent_bp.route("/remote-devices/workbench", methods=["GET"])
@agent_bp.route("/remote-devices/workbench/", methods=["GET"])
async def get_remote_device_workbench():
    try:
        config = DelegateAgentConfigStore().load()
        requested_target_id = str(request.args.get("target_id") or "").strip()
        inventory = build_workbench_inventory(config, selected_target=requested_target_id)
        targets = list(inventory.get("targets") or [])
        selected_kind = next(
            (str(item.get("target_kind") or "") for item in targets if item.get("selected")),
            str((targets[0] if targets else {}).get("target_kind") or ""),
        )
        inventory.update(
            {
                "config_path": str(DelegateAgentConfigStore().path),
                "selected_target": requested_target_id,
                "selected_target_id": requested_target_id,
                "selected_target_kind": selected_kind,
                "worker_api": "/api/agent/children",
            }
        )
        return jsonify(inventory), 200
    except Exception as e:
        logger.error("get remote device workbench failed: %s", e)
        return jsonify({"error": str(e)}), 500


@agent_bp.route("/workbench/send", methods=["POST"])
@agent_bp.route("/workbench/send/", methods=["POST"])
async def workbench_send():
    """Unified send: local CLI providers or helper workers."""
    try:
        import uuid

        data = await request.get_json() or {}
        message = str(data.get("message") or data.get("goal") or data.get("prompt") or "").strip()
        if not message:
            return jsonify({"success": False, "message": "message is required"}), 400

        target_id = str(data.get("target_id") or "").strip()
        target_kind = str(data.get("target_kind") or "").strip()
        dry_run = bool(data.get("dry_run"))
        sync = bool(data.get("sync", False))

        config = DelegateAgentConfigStore().load()

        # Resolve kind from id if omitted
        if not target_kind:
            if target_id.startswith(("worker:", "child:")):
                target_kind = "remote_worker"
            elif target_id.startswith("local-"):
                target_kind = "local_provider"

        if target_kind in {"remote_worker", "child"} or target_id.startswith(("worker:", "child:")):
            from server.app.core_tool.delegate_agent.children import submit_child_job

            worker_id = target_id.split(":", 1)[1].strip() if ":" in target_id else target_id
            if not worker_id:
                return jsonify({"success": False, "message": "worker_id required"}), 400
            tools_policy = data.get("tools_policy") if isinstance(data.get("tools_policy"), dict) else {}
            result = submit_child_job(
                worker_id,
                goal=message,
                input_files=[],
                context=data.get("context") if isinstance(data.get("context"), dict) else {},
                allow_shell=bool(tools_policy.get("allow_shell", False)),
                allow_cli=list(tools_policy.get("allow_cli") or []),
                sync=sync if "sync" in data else True,
                dry_run=dry_run,
            )
            response_body = result.get("response") if isinstance(result.get("response"), dict) else {}
            run = response_body.get("run") or response_body.get("job") or {}
            request_id = str(result.get("job_id") or run.get("run_id") or "").strip()
            ok = bool(result.get("success"))
            return jsonify(
                {
                    "success": ok,
                    "target_kind": "remote_worker",
                    "target_id": f"worker:{worker_id}",
                    "request_id": request_id,
                    "status": str(run.get("status") or ("queued" if response_body.get("accepted") else ("completed" if ok else "failed"))),
                    "final_text": str(run.get("result_text") or result.get("error") or ""),
                    "artifacts": list(run.get("artifacts") or []),
                    "raw": result,
                }
            ), (200 if ok else 400)

        # local_provider
        target_resolution = resolve_local_provider(config, target_id)
        provider_name = str(target_resolution.get("provider_name") or "").strip()
        if not provider_name:
            return jsonify({"success": False, "message": "local provider target required"}), 400
        providers = config.get("providers") if isinstance(config.get("providers"), dict) else {}
        local_workspace = str(ensure_runtime_workspace("local_sessions"))
        providers = bind_providers_to_workspace(providers, local_workspace)
        request_id = str(data.get("request_id") or f"wb-{uuid.uuid4().hex[:16]}")

        if sync:
            _used, result = run_local_external(
                providers=providers,
                prompt=message,
                target=provider_name,
                session_state={
                    "workspace_dir": local_workspace,
                    "provider_workdir": local_workspace if provider_name == "deepseek_harness" else "",
                },
            )
            if not isinstance(result, dict):
                result = {"success": False, "message": "invalid local provider result"}
            ok = bool(result.get("success"))
            payload = result.get("result") if isinstance(result.get("result"), dict) else {}
            text = str(
                result.get("final_text")
                or result.get("message")
                or payload.get("final_text")
                or payload.get("stdout")
                or ""
            ).strip()
            return jsonify(
                {
                    "success": ok,
                    "target_kind": "local_provider",
                    "target_id": f"local-{provider_name}",
                    "request_id": request_id,
                    "status": "completed" if ok else "failed",
                    "final_text": text,
                    "raw": result,
                }
            ), (200 if ok else 400)

        queued = local_provider_dispatch_queue.submit(
            provider_name=provider_name,
            prompt=message,
            providers=providers,
            request_id=request_id,
            target_name=provider_name,
        )
        return jsonify(
            {
                "success": True,
                "accepted": True,
                "target_kind": "local_provider",
                "target_id": f"local-{provider_name}",
                "request_id": request_id,
                "status": "queued",
                "final_text": "",
                "queue": queued,
            }
        ), 202
    except Exception as e:
        logger.error(f"workbench send failed: {e}")
        return jsonify({"success": False, "message": str(e)}), 500


@agent_bp.route("/workbench/status", methods=["GET"])
@agent_bp.route("/workbench/status/", methods=["GET"])
async def workbench_status():
    try:
        target_kind = str(request.args.get("target_kind") or "").strip()
        target_id = str(request.args.get("target_id") or "").strip()
        request_id = str(request.args.get("request_id") or "").strip()
        if not request_id:
            return jsonify({"success": False, "message": "request_id required"}), 400

        if target_kind in {"remote_worker", "child"} or target_id.startswith(("worker:", "child:")):
            from server.app.core_tool.delegate_agent.children import get_child_job, get_child_run

            worker_id = target_id.split(":", 1)[1].strip() if ":" in target_id else target_id
            if request_id.startswith("wjob-"):
                result = get_child_job(worker_id, request_id)
                response_body = result.get("response") if isinstance(result.get("response"), dict) else {}
                run = response_body.get("job") or {}
                result_manifest = response_body.get("result_manifest") if isinstance(response_body.get("result_manifest"), dict) else {}
                artifacts = list(result_manifest.get("artifacts") or run.get("artifacts") or [])
            else:
                result = get_child_run(worker_id, request_id)
                run = ((result.get("response") or {}).get("run") or {})
                artifacts = list(run.get("artifacts") or [])
            status = str(run.get("status") or "")
            done = status in {"succeeded", "failed", "cancelled"}
            return jsonify(
                {
                    "success": bool(result.get("success")),
                    "target_kind": "remote_worker",
                    "target_id": f"worker:{worker_id}",
                    "request_id": request_id,
                    "status": status or "unknown",
                    "done": done,
                    "final_text": str(run.get("result_text") or run.get("error") or ""),
                    "artifacts": artifacts,
                    "raw": result,
                }
            ), 200

        # local provider queue via message cache
        from server.app.core_tool.delegate_agent.local_provider_queue import (
            build_local_provider_cache_key,
        )
        from server.app.core_tool.core.message_cache import message_cache_manager

        cache_key = build_local_provider_cache_key(request_id)
        messages = message_cache_manager.get_messages(cache_key) or []
        status = "running"
        final_text = ""
        for item in messages:
            if not isinstance(item, dict):
                continue
            st = str(item.get("status") or "").strip()
            if st:
                status = st
            if item.get("type") in {"final", "result", "message"} or item.get("final_text"):
                final_text = str(item.get("final_text") or item.get("message") or final_text)
            if st in {"completed", "task_completed", "task_error", "failed"}:
                if not final_text:
                    final_text = str(item.get("message") or "")
        done = status in {"completed", "task_completed", "task_error", "failed"}
        ok = status in {"completed", "task_completed"}
        return jsonify(
            {
                "success": True,
                "target_kind": "local_provider",
                "request_id": request_id,
                "status": status,
                "done": done,
                "ok": ok,
                "final_text": final_text,
                "items": messages,
            }
        ), 200
    except Exception as e:
        logger.error(f"workbench status failed: {e}")
        return jsonify({"success": False, "message": str(e)}), 500


@agent_bp.route("/remote-devices/node-info", methods=["GET"])
@agent_bp.route("/remote-devices/node-info/", methods=["GET"])
async def get_remote_device_node_info():
    try:
        config = DelegateAgentConfigStore().load()
        node_info = build_local_device_info(config)
        inventory = build_workbench_inventory(config)
        return jsonify(
            {
                "protocol": "chaco-remote-worker/v2",
                "device": node_info.to_dict(),
                "remote_worker_count": len(inventory.get("remote_workers") or []),
            }
        ), 200
    except Exception as e:
        logger.error("get remote device node info failed: %s", e)
        return jsonify({"error": str(e)}), 500


@agent_bp.route("/remote-devices/local-session/open", methods=["POST"])
@agent_bp.route("/remote-devices/local-session/open/", methods=["POST"])
async def open_local_provider_session():
    try:
        data = await request.get_json() or {}
        target_id = str(data.get("target_id") or "").strip()
        config = DelegateAgentConfigStore().load()
        target_resolution = resolve_local_provider(config, target_id)
        if str(target_resolution.get("target_kind") or "").strip() != "local_provider":
            return jsonify({"success": False, "message": "target must be a local_provider"}), 400
        provider_name = str(target_resolution.get("provider_name") or "").strip()
        providers = config.get("providers") if isinstance(config.get("providers"), dict) else {}
        provider_cfg = providers.get(provider_name) if isinstance(providers.get(provider_name), dict) else {}
        session_strategy = resolve_provider_session_strategy(provider_name, provider_cfg)
        workdir = str(ensure_runtime_workspace("local_sessions"))
        session, created = local_provider_session_store.open_session(
            target_id=str(target_resolution.get("target_id") or "").strip(),
            provider_name=provider_name,
            strategy=session_strategy,
            workdir=workdir,
            title=str(target_resolution.get("provider_name") or provider_name or "").strip(),
            reuse_existing=True,
        )
        return jsonify(
            {
                "success": True,
                "created": bool(created),
                "conversation_id": str(session.get("session_id") or ""),
                "session": {
                    "session_id": str(session.get("session_id") or ""),
                    "status": str(session.get("status") or ""),
                    "strategy": str(session.get("strategy") or ""),
                    "provider_name": str(session.get("provider_name") or ""),
                    "native_session_id": str(session.get("native_session_id") or ""),
                    "message_count": len(list(session.get("messages") or [])),
                },
                "messages": session_messages_to_entries(session),
            }
        ), 200
    except Exception as e:
        logger.error(f"open local provider session failed: {e}")
        return jsonify({"success": False, "message": str(e)}), 500


@agent_bp.route("/remote-devices/local-session/history", methods=["GET"])
@agent_bp.route("/remote-devices/local-session/history/", methods=["GET"])
async def get_local_provider_session_history():
    try:
        conversation_id = str(request.args.get("conversation_id") or "").strip()
        if not conversation_id:
            return jsonify({"success": False, "message": "conversation_id is required"}), 400
        session = local_provider_session_store.get(conversation_id)
        if session is None:
            return jsonify({"success": False, "message": "session not found"}), 404
        return jsonify(
            {
                "success": True,
                "conversation_id": conversation_id,
                "session": {
                    "session_id": str(session.get("session_id") or ""),
                    "status": str(session.get("status") or ""),
                    "strategy": str(session.get("strategy") or ""),
                    "provider_name": str(session.get("provider_name") or ""),
                    "native_session_id": str(session.get("native_session_id") or ""),
                    "message_count": len(list(session.get("messages") or [])),
                },
                "messages": session_messages_to_entries(session),
            }
        ), 200
    except Exception as e:
        logger.error(f"get local provider session history failed: {e}")
        return jsonify({"success": False, "message": str(e)}), 500


def _sync_and_fetch_native_history(
    *,
    conversation_id: str,
    agent_slot_id: str,
    thread: dict,
    limit: int = 200,
    include_native: bool = True,
):
    from server.app.core_tool.delegate_agent.agent_threads import conversation_agent_store
    from server.app.core_tool.delegate_agent.history import fetch_native_history
    from server.app.core_tool.delegate_agent.native_session import read_self_reported_session

    kind = str((thread or {}).get("kind") or "")
    provider = str((thread or {}).get("provider_name") or "")
    if not include_native or kind != "cli":
        return {"ok": True, "messages": [], "bound": False, "note": ""}
    thread_dir = conversation_agent_store.agent_dir(conversation_id, agent_slot_id)
    reported = read_self_reported_session(thread_dir=thread_dir)
    reported_id = str(reported.get("native_session_id") or "").strip()
    current_id = str((thread or {}).get("native_session_id") or "").strip()
    if reported_id and reported_id != current_id:
        conversation_agent_store.update_native_session_id(
            conversation_id,
            agent_slot_id,
            reported_id,
            source=str(reported.get("source") or "cli_self_report"),
        )
        current_id = reported_id
    if not current_id:
        return {"ok": True, "messages": [], "bound": False, "note": "等待 CLI 写入 native_session.json"}
    home_dir = ""
    if provider in {"deepseek_harness", "dsh", "deepseek", "deepseek-harness"}:
        try:
            cfg = DelegateAgentConfigStore().load()
            providers = cfg.get("providers") if isinstance(cfg.get("providers"), dict) else {}
            provider_cfg = providers.get("deepseek_harness") if isinstance(providers.get("deepseek_harness"), dict) else {}
            home_dir = str(provider_cfg.get("homeDir") or "").strip()
        except Exception:
            home_dir = ""
    return fetch_native_history(provider=provider, session_id=current_id, limit=limit, home_dir=home_dir)


def _merge_thread_and_native_messages(*, chaco_messages, native_messages, prefer_native: bool):
    chaco = [item for item in (chaco_messages or []) if isinstance(item, dict)]
    # Chaco's thread store contains the task request and the adapter's final
    # human-facing answer.  Prefer it whenever present.  Native histories are
    # a compatibility fallback only: they may contain reasoning deltas,
    # developer prompts and tool protocol records that belong in the terminal,
    # not in the conversation view.
    if chaco:
        return chaco
    native = [
        item
        for item in (native_messages or [])
        if isinstance(item, dict)
        and str(item.get("role") or "").lower() in {"user", "assistant"}
        and str(item.get("kind") or "chat").lower() == "chat"
    ]
    if prefer_native and native:
        return native
    return chaco


# ---------------------------------------------------------------------------
# Conversation-scoped scheduled agents (IntactView floating panel)
# ---------------------------------------------------------------------------

@agent_bp.route("/conversations/<conversation_id>/direct-agents", methods=["POST"])
async def create_conversation_direct_agent(conversation_id: str):
    try:
        from server.app.core_tool.delegate_agent.direct_agents import create_direct_agent

        payload = await request.get_json(silent=True) or {}
        thread = create_direct_agent(
            conversation_id,
            str(payload.get("provider") or "claude"),
            str(payload.get("display_name") or ""),
        )
        return jsonify({"success": True, "agent": thread}), 200
    except Exception as exc:
        logger.error("create direct agent failed: %s", exc)
        return jsonify({"success": False, "message": str(exc)}), 400


@agent_bp.route("/conversations/<conversation_id>/scheduled-agents", methods=["GET"])
@agent_bp.route("/conversations/<conversation_id>/scheduled-agents/", methods=["GET"])
async def list_conversation_scheduled_agents(conversation_id: str):
    try:
        from server.app.core_tool.delegate_agent.agent_threads import conversation_agent_store
        cid = str(conversation_id or "").strip()
        if not cid:
            return jsonify({"success": False, "message": "conversation_id is required"}), 400
        agents = conversation_agent_store.list_scheduled_agents(cid)
        try:
            from server.app.core_tool.delegate_agent.direct_agents import (
                direct_agent_has_history,
                is_direct_agent_slot,
            )

            agents = [
                agent
                for agent in agents
                if not is_direct_agent_slot(agent.get("agent_slot_id"))
                or direct_agent_has_history(agent)
            ]
        except Exception:
            pass
        # A persisted "interactive_*" status is only true while this server
        # still owns a live PTY for that slot.  After a restart (or a closed
        # terminal) the stale status made the rail say "手动接管" for a dead
        # session; reconcile it against the live manager.
        try:
            from server.app.core_tool.delegate_agent.interactive_terminal import (
                interactive_terminal_manager,
            )

            for agent in agents:
                if not str(agent.get("status") or "").lower().startswith("interactive"):
                    continue
                live = interactive_terminal_manager.state(
                    cid, str(agent.get("agent_slot_id") or "")
                ).get("state")
                if live and live != agent.get("status"):
                    agent["status"] = live
        except Exception:
            pass
        return jsonify({"success": True, "conversation_id": cid, "agents": agents}), 200
    except Exception as e:
        logger.error(f"list scheduled agents failed: {e}")
        return jsonify({"success": False, "message": str(e)}), 500


@agent_bp.route("/conversations/<conversation_id>/desktop-pets", methods=["GET"])
async def list_conversation_desktop_pets(conversation_id: str):
    from server.app.core_tool.delegate_agent.agent_threads import conversation_agent_store
    from server.app.core_tool.delegate_agent.cli_events import cli_run_event_store
    from server.app.core_tool.delegate_agent.providers import LOCAL_CLI_PROVIDERS, normalize_provider_id, provider_label
    from server.app.core_tool.delegate_agent.run_controller import cli_run_controller

    agents = conversation_agent_store.list_scheduled_agents(conversation_id, include_internal=True)
    running = {"running", "starting", "queued", "recovering", "continuing"}
    awaiting = {"needs_user_input", "waiting_decision"}
    failed = {"failed", "error", "interrupted"}
    attention_labels = {"needs_user_input": "input", "waiting_decision": "decision"}
    pets = {}
    completions = {}
    attention = {}
    seen_modes = set()
    now = time.time()
    since = now - 60

    def priority(row):
        if str(row["status"]).lower() not in running:
            return 2
        return 0 if str(row["agent_slot_id"] or "").startswith("cli.") else 1

    # The store already orders by recency, which breaks ties within each group.
    for agent in sorted(agents, key=priority):
        provider = normalize_provider_id(agent["provider_name"])
        slot = str(agent["agent_slot_id"] or "")
        if provider not in LOCAL_CLI_PROVIDERS:
            continue
        if agent["kind"] == "audit_transcript" and agent["cli_run_id"]:
            mode = "audit"
        elif agent["kind"] != "cli":
            continue
        elif slot.startswith("cli.") and (agent["cli_run_id"] or agent["last_task_id"]):
            mode = "execute"
        elif slot == f"consultant.{provider}" and agent["message_count"]:
            mode = "consult"
        else:
            continue
        pet = {
            "provider": provider,
            "label": provider_label(provider),
            "slot": slot,
            "mode": mode,
            "status": agent["status"],
            "taskId": agent["last_task_id"] if mode == "execute" else "",
            "runId": agent["cli_run_id"],
        }
        pets.setdefault(provider, pet)
        # A different thread for this CLI may be the pet's current click target.
        try:
            updated_at = datetime.fromisoformat(str(agent["updated_at"])).timestamp()
        except (TypeError, ValueError):
            continue
        status = str(agent["status"]).lower()
        mode_key = (provider, mode)
        if mode_key not in seen_modes:
            seen_modes.add(mode_key)
            # Thread status only records success or failure for a completed CLI
            # process. Its run state can distinguish a question from a failure.
            run = {}
            if mode == "execute" and pet["runId"] and status in failed | awaiting | {"completed"}:
                try:
                    run = cli_run_controller.get(pet["runId"])
                except ValueError:
                    pass
            outcome = str(run.get("attention_status") or run.get("failure_code") or "").lower()
            if run.get("status") == "cancelled":
                status = "cancelled"
            elif outcome in awaiting:
                status = outcome
            attention_at = run.get("finished_at") or updated_at
            kind = attention_labels.get(status, "failed")
            if status in awaiting or (status in failed and attention_at >= since):
                rank = (kind != "failed", attention_at)
                if provider not in attention or rank > attention[provider][0]:
                    attention[provider] = (rank, {
                        **pet, "status": status, "kind": kind, "timestamp": attention_at,
                    })
        if updated_at < since:
            continue
        for run_id in dict.fromkeys([agent["cli_run_id"], *agent["cli_run_ids"]]):
            if not run_id or run_id in completions or (run_id == pet["runId"] and status in awaiting):
                continue
            event = cli_run_event_store.recent_completion(run_id, since=since)
            if not event:
                continue
            excerpt = " ".join(str(event.get("text") or "").split())
            if not excerpt:
                continue
            completions[run_id] = {
                "id": run_id,
                "provider": provider,
                "timestamp": event["timestamp"],
                "text": excerpt[:96].rstrip() + ("…" if len(excerpt) > 96 else ""),
            }
    return jsonify({
        "pets": list(pets.values()),
        "completions": list(completions.values()),
        "attention": [notice for _, notice in attention.values()],
        "celebration": cli_run_event_store.recent_pet_celebration(conversation_id),
    })


@agent_bp.route("/conversations/<conversation_id>/agents/<path:agent_slot_id>/thread", methods=["GET"])
@agent_bp.route("/conversations/<conversation_id>/agents/<path:agent_slot_id>/thread/", methods=["GET"])
async def get_conversation_agent_thread(conversation_id: str, agent_slot_id: str):
    try:
        from server.app.core_tool.delegate_agent.agent_threads import conversation_agent_store

        cid = str(conversation_id or "").strip()
        slot = str(agent_slot_id or "").strip()
        if not cid or not slot:
            return jsonify({"success": False, "message": "conversation_id and agent_slot_id required"}), 400
        thread = conversation_agent_store.get_thread(cid, slot)
        if thread is None:
            return jsonify({"success": False, "message": "thread not found"}), 404
        limit = int(request.args.get("limit") or 200)
        turn_id = str(request.args.get("turn_id") or "").strip()
        task_id = str(request.args.get("task_id") or "").strip()
        attempt = conversation_agent_store.get_task_package(cid, task_id) if task_id else None
        if task_id:
            if not attempt or attempt.get("agent_slot_id") != slot:
                return jsonify({"success": False, "message": "执行记录不存在"}), 404
            turn_id = str(attempt.get("turn_id") or task_id)
        include_native = str(request.args.get("include_native") or "0").strip().lower() not in {"0", "false", "no"}
        native_payload = _sync_and_fetch_native_history(
            conversation_id=cid,
            agent_slot_id=slot,
            thread=thread,
            limit=limit,
            include_native=include_native and not turn_id,
        )
        thread = conversation_agent_store.get_thread(cid, slot) or thread
        if str(thread.get("status") or "").lower().startswith("interactive"):
            try:
                from server.app.core_tool.delegate_agent.interactive_terminal import (
                    interactive_terminal_manager,
                )

                live = interactive_terminal_manager.state(cid, slot).get("state")
                if live and live != thread.get("status"):
                    thread = {**thread, "status": live}
            except Exception:
                pass
        messages = conversation_agent_store.list_messages(
            cid, slot, limit=max(1, min(limit, 500)), turn_id=turn_id
        )
        display_messages = _merge_thread_and_native_messages(
            chaco_messages=messages,
            native_messages=list(native_payload.get("messages") or []),
            prefer_native=bool(native_payload.get("messages")),
        )
        return jsonify(
            {
                "success": True,
                "conversation_id": cid,
                "agent_slot_id": slot,
                "thread": {
                    "thread_id": thread.get("thread_id"),
                    "kind": thread.get("kind"),
                    "provider_name": thread.get("provider_name"),
                    "display_name": thread.get("display_name"),
                    "message_count": thread.get("message_count"),
                    "last_package_id": thread.get("last_package_id"),
                    "last_turn_id": thread.get("last_turn_id"),
                    "last_task_title": thread.get("last_task_title"),
                    "updated_at": thread.get("updated_at"),
                    "status": attempt.get("status") if attempt else thread.get("status"),
                    "current_attempt": bool(attempt and str(thread.get("last_task_id") or "") == task_id),
                    "native_bound": bool(str(thread.get("native_session_id") or "").strip()),
                    "native_session_source": thread.get("native_session_source") or "",
                    "native_session_generation": int(thread.get("native_session_generation") or 0),
                    "native_session_reset_reason": thread.get("native_session_reset_reason") or "",
                    "cli_run_id": (attempt.get("cli_run_id") if attempt else thread.get("cli_run_id") if not turn_id else "") or "",
                    "cli_run_ids": list(thread.get("cli_run_ids") or []) if not turn_id else [],
                },
                "messages": display_messages,
                "native": {
                    "ok": bool(native_payload.get("ok", True)),
                    "bound": bool(native_payload.get("bound")),
                    "note": native_payload.get("note") or "",
                    "path": native_payload.get("path") or "",
                    "provider": native_payload.get("provider") or thread.get("provider_name"),
                    "mtime": native_payload.get("mtime"),
                    "size": native_payload.get("size"),
                },
            }
        ), 200
    except Exception as e:
        logger.error(f"get agent thread failed: {e}")
        return jsonify({"success": False, "message": str(e)}), 500


@agent_bp.route(
    "/conversations/<conversation_id>/agents/<path:agent_slot_id>/terminal/state",
    methods=["GET"],
)
async def get_conversation_agent_terminal_state(conversation_id: str, agent_slot_id: str):
    try:
        from server.app.core_tool.delegate_agent.interactive_terminal import (
            interactive_terminal_manager,
        )

        state = interactive_terminal_manager.state(conversation_id, agent_slot_id)
        status = 404 if state.get("state") == "missing" else 200
        return jsonify({"success": status == 200, **state}), status
    except Exception as exc:
        logger.error("get interactive terminal state failed: %s", exc)
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_bp.route("/conversations/<conversation_id>/consultations", methods=["GET"])
@agent_bp.route("/conversations/<conversation_id>/consultations/", methods=["GET"])
async def list_conversation_consultations(conversation_id: str):
    """List the one durable consultation thread per CLI for this project."""
    try:
        from server.app.core_tool.delegate_agent.agent_threads import conversation_agent_store

        cid = str(conversation_id or "").strip()
        if not cid:
            return jsonify({"success": False, "message": "conversation_id is required"}), 400
        rows = []
        for agent in conversation_agent_store.list_scheduled_agents(cid, include_internal=True):
            slot = str(agent.get("agent_slot_id") or "").strip()
            if not slot.startswith("consultant."):
                continue
            rows.append(
                {
                    "provider": slot.split(".", 1)[1],
                    "agent_slot_id": slot,
                    "message_count": int(agent.get("message_count") or 0),
                    "updated_at": agent.get("updated_at") or "",
                    "status": agent.get("status") or "",
                    "native_bound": bool(agent.get("native_bound")),
                }
            )
        return jsonify({"success": True, "conversation_id": cid, "consultations": rows}), 200
    except Exception as exc:
        logger.error("list consultations failed: %s", exc)
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_bp.route("/conversations/<conversation_id>/consultations/<provider>", methods=["DELETE"])
async def clear_conversation_consultation(conversation_id: str, provider: str):
    """Explicitly clear the one persistent project consultation for a CLI."""
    try:
        from server.app.core_tool.delegate_agent.agent_threads import conversation_agent_store
        from server.app.core_tool.delegate_agent.providers import LOCAL_CLI_PROVIDERS, normalize_provider_id

        normalized = normalize_provider_id(provider)
        if normalized not in LOCAL_CLI_PROVIDERS:
            return jsonify({"success": False, "message": "unknown CLI provider"}), 400
        deleted = conversation_agent_store.delete_thread(
            conversation_id,
            f"consultant.{normalized}",
        )
        return jsonify({"success": True, "deleted": deleted, "provider": normalized}), 200
    except Exception as exc:
        logger.error("clear consultation failed: %s", exc)
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_bp.route(
    "/conversations/<conversation_id>/agents/<path:agent_slot_id>/terminal/open",
    methods=["POST"],
)
async def open_conversation_agent_terminal(conversation_id: str, agent_slot_id: str):
    """Resume a scheduled CLI thread in its native TUI.

    No command, executable or cwd is accepted from the browser.  The PTY
    manager resolves all three from the server-owned thread and provider
    configuration.
    """
    try:
        from server.app.core_tool.delegate_agent.interactive_terminal import (
            interactive_terminal_manager,
        )

        body = await request.get_json(force=True, silent=True) or {}
        expected_task_id = str(body.get("task_id") or "").strip()
        result = await interactive_terminal_manager.open(
            conversation_id=conversation_id,
            agent_slot_id=agent_slot_id,
            rows=int(body.get("rows") or 30),
            cols=int(body.get("cols") or 100),
            expected_task_id=expected_task_id,
        )
        return jsonify(result), 200
    except LookupError as exc:
        return jsonify({"success": False, "message": str(exc)}), 404
    except (ValueError, FileNotFoundError) as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        logger.exception("open interactive terminal failed")
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_bp.route(
    "/conversations/<conversation_id>/agents/<path:agent_slot_id>/terminal/close",
    methods=["POST"],
)
async def close_conversation_agent_terminal(conversation_id: str, agent_slot_id: str):
    try:
        from server.app.core_tool.delegate_agent.interactive_terminal import (
            interactive_terminal_manager,
        )

        body = await request.get_json(silent=True)
        terminal_id = str(body.get("terminal_id") or "").strip() if isinstance(body, dict) else ""
        closed = await interactive_terminal_manager.close(
            conversation_id, agent_slot_id, expected_terminal_id=terminal_id
        )
        return jsonify({"success": True, "closed": closed}), 200
    except Exception as exc:
        logger.error("close interactive terminal failed: %s", exc)
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_bp.websocket("/terminals/<terminal_id>/ws")
async def conversation_agent_terminal_socket(terminal_id: str):
    """Bidirectional PTY bridge using a one-time ticket from the open route."""
    from server.app.core_tool.delegate_agent.interactive_terminal import (
        interactive_terminal_manager,
    )

    ticket = str(websocket.args.get("ticket") or "")
    session = None
    sender = None
    receiver = None
    try:
        session = await interactive_terminal_manager.attach(terminal_id, ticket)
    except (PermissionError, LookupError, RuntimeError) as exc:
        logger.warning("terminal attach rejected: %s (%s)", exc, type(exc).__name__)
        raise
    try:

        # Discard queued pre-attach copies; the bounded backlog below already
        # contains the same ANSI stream and accurately reconstructs the TUI.
        while not session.queue.empty():
            try:
                session.queue.get_nowait()
            except asyncio.QueueEmpty:
                break
        await websocket.send(json.dumps({"type": "ready"}, ensure_ascii=False))
        if session.backlog:
            await websocket.send(
                json.dumps({"type": "output", "data": session.backlog}, ensure_ascii=False)
            )

        async def send_output():
            while True:
                payload = await session.queue.get()
                await websocket.send(json.dumps(payload, ensure_ascii=False))
                if payload.get("type") == "exit":
                    return

        async def receive_input():
            while True:
                raw = await websocket.receive()
                if isinstance(raw, bytes):
                    await interactive_terminal_manager.write(session, raw.decode("utf-8", errors="ignore"))
                    continue
                try:
                    payload = json.loads(str(raw or ""))
                except Exception:
                    payload = {"type": "input", "data": str(raw or "")}
                event_type = str(payload.get("type") or "input")
                if event_type == "input":
                    await interactive_terminal_manager.write(session, str(payload.get("data") or ""))
                elif event_type == "resize":
                    await interactive_terminal_manager.resize(
                        session,
                        int(payload.get("rows") or 30),
                        int(payload.get("cols") or 100),
                    )
                elif event_type == "close":
                    await interactive_terminal_manager.close(
                        session.conversation_id, session.agent_slot_id
                    )
                    return

        sender = asyncio.create_task(send_output())
        receiver = asyncio.create_task(receive_input())
        done, pending = await asyncio.wait(
            {sender, receiver}, return_when=asyncio.FIRST_COMPLETED
        )
        for task in pending:
            task.cancel()
        for task in done:
            try:
                await task
            except asyncio.CancelledError:
                pass
    except (PermissionError, LookupError, RuntimeError) as exc:
        try:
            await websocket.send(
                json.dumps({"type": "error", "message": str(exc)}, ensure_ascii=False)
            )
        except Exception:
            pass
    finally:
        for task in (sender, receiver):
            if task and not task.done():
                task.cancel()
        if session is not None:
            await interactive_terminal_manager.detach(session)




@agent_bp.route("/conversations/<conversation_id>/workspace", methods=["GET"])
@agent_bp.route("/conversations/<conversation_id>/workspace/", methods=["GET"])
async def get_conversation_workspace(conversation_id: str):
    try:
        from server.app.core_tool.delegate_agent.agent_threads import conversation_agent_store

        cid = str(conversation_id or "").strip()
        if not cid:
            return jsonify({"success": False, "message": "conversation_id is required"}), 400
        settings = conversation_agent_store.get_conversation_settings(cid)
        return jsonify(
            {
                "success": True,
                "conversation_id": cid,
                "workspace_dir": str(settings.get("workspace_dir") or ""),
                "workspace_source": str(settings.get("workspace_source") or ""),
            }
        ), 200
    except Exception as e:
        logger.error(f"get conversation workspace failed: {e}")
        return jsonify({"success": False, "message": str(e)}), 500


@agent_bp.route("/conversations/<conversation_id>/workspace", methods=["PUT"])
@agent_bp.route("/conversations/<conversation_id>/workspace/", methods=["PUT"])
async def set_conversation_workspace(conversation_id: str):
    try:
        from server.app.core_tool.delegate_agent.agent_threads import conversation_agent_store

        cid = str(conversation_id or "").strip()
        data = await request.get_json(silent=True) or {}
        workspace_dir = str((data or {}).get("workspace_dir") or "").strip()
        if not cid or not workspace_dir:
            return jsonify({"success": False, "message": "conversation_id and workspace_dir required"}), 400
        settings = conversation_agent_store.set_conversation_workspace(cid, workspace_dir)
        return jsonify({"success": True, "conversation_id": cid, "workspace_dir": settings["workspace_dir"]}), 200
    except ValueError as e:
        return jsonify({"success": False, "message": str(e)}), 400
    except Exception as e:
        logger.error(f"set conversation workspace failed: {e}")
        return jsonify({"success": False, "message": str(e)}), 500


@agent_bp.route("/workspace/browse", methods=["GET"])
async def browse_workspace_directories():
    """List server-side folders so a phone can pick a conversation workspace."""
    try:
        raw = str(request.args.get("path") or "").strip()
        base = Path(raw).expanduser() if raw else Path.home()
        if not base.is_absolute():
            base = (Path.home() / base).resolve()
        else:
            base = base.resolve()
        if not base.is_dir():
            return jsonify({"success": False, "message": "目录不存在"}), 400
        directories = []
        try:
            children = sorted(
                (item for item in base.iterdir() if item.is_dir()),
                key=lambda item: item.name.lower(),
            )
        except PermissionError:
            children = []
        for item in children[:500]:
            try:
                directories.append({"name": item.name, "path": str(item)})
            except OSError:
                continue
        parent = str(base.parent) if base.parent != base else ""
        return jsonify(
            {
                "success": True,
                "path": str(base),
                "parent": parent,
                "directories": directories,
            }
        ), 200
    except Exception as exc:
        logger.error("browse workspace directories failed: %s", exc)
        return jsonify({"success": False, "message": str(exc)}), 500


@agent_bp.route("/conversations/<conversation_id>/project-capture", methods=["GET"])
@agent_bp.route("/conversations/<conversation_id>/project-capture/", methods=["GET"])
async def get_conversation_project_capture(conversation_id: str):
    try:
        from server.app.core_tool.delegate_agent.agent_threads import conversation_agent_store

        cid = str(conversation_id or "").strip()
        if not cid:
            return jsonify({"success": False, "message": "conversation_id is required"}), 400
        settings = conversation_agent_store.get_conversation_settings(cid)
        enabled = (
            bool(settings.get("project_capture_enabled"))
            if "project_capture_enabled" in settings
            else conversation_agent_store.get_project_capture(cid)
        )
        return jsonify(
            {
                "success": True,
                "conversation_id": cid,
                "project_capture_enabled": enabled,
            }
        ), 200
    except Exception as e:
        logger.error(f"get conversation project capture failed: {e}")
        return jsonify({"success": False, "message": str(e)}), 500


@agent_bp.route("/conversations/<conversation_id>/project-capture", methods=["PUT"])
@agent_bp.route("/conversations/<conversation_id>/project-capture/", methods=["PUT"])
async def set_conversation_project_capture(conversation_id: str):
    try:
        from server.app.core_tool.delegate_agent.agent_threads import conversation_agent_store

        cid = str(conversation_id or "").strip()
        data = await request.get_json(silent=True) or {}
        if not cid:
            return jsonify({"success": False, "message": "conversation_id is required"}), 400
        if "enabled" not in data and "project_capture_enabled" not in data:
            return jsonify({"success": False, "message": "enabled is required"}), 400
        enabled = bool(data.get("enabled", data.get("project_capture_enabled")))
        settings = conversation_agent_store.set_project_capture(cid, enabled)
        return jsonify(
            {
                "success": True,
                "conversation_id": cid,
                "project_capture_enabled": bool(settings.get("project_capture_enabled")),
            }
        ), 200
    except ValueError as e:
        return jsonify({"success": False, "message": str(e)}), 400
    except Exception as e:
        logger.error(f"set conversation project capture failed: {e}")
        return jsonify({"success": False, "message": str(e)}), 500


@agent_bp.route("/conversations/<conversation_id>/task-packages", methods=["GET"])
@agent_bp.route("/conversations/<conversation_id>/task-packages/", methods=["GET"])
async def list_conversation_task_packages(conversation_id: str):
    try:
        from server.app.core_tool.delegate_agent.agent_threads import conversation_agent_store

        cid = str(conversation_id or "").strip()
        if not cid:
            return jsonify({"success": False, "message": "conversation_id is required"}), 400
        limit = int(request.args.get("limit") or 50)
        packages = conversation_agent_store.list_task_packages(cid, limit=max(1, min(limit, 200)))
        return jsonify({"success": True, "conversation_id": cid, "packages": packages}), 200
    except Exception as e:
        logger.error(f"list task packages failed: {e}")
        return jsonify({"success": False, "message": str(e)}), 500


@agent_bp.route("/conversations/<conversation_id>/task-packages/<package_id>", methods=["GET"])
@agent_bp.route("/conversations/<conversation_id>/task-packages/<package_id>/", methods=["GET"])
async def get_conversation_task_package(conversation_id: str, package_id: str):
    try:
        from server.app.core_tool.delegate_agent.agent_threads import conversation_agent_store

        cid = str(conversation_id or "").strip()
        pid = str(package_id or "").strip()
        if not cid or not pid:
            return jsonify({"success": False, "message": "conversation_id and package_id required"}), 400
        record = conversation_agent_store.get_stable_task_package(cid, pid)
        if record is None:
            return jsonify({"success": False, "message": "package not found"}), 404
        return jsonify({"success": True, "package": record}), 200
    except Exception as e:
        logger.error(f"get task package failed: {e}")
        return jsonify({"success": False, "message": str(e)}), 500


@agent_bp.route("/conversations/<conversation_id>/task-packages/<package_id>", methods=["DELETE"])
@agent_bp.route("/conversations/<conversation_id>/task-packages/<package_id>/", methods=["DELETE"])
async def delete_conversation_task_package(conversation_id: str, package_id: str):
    try:
        from server.app.core_tool.delegate_agent.agent_threads import conversation_agent_store
        from server.app.core_tool.delegate_agent.task_packages import stable_task_package_store

        cid = str(conversation_id or "").strip()
        pid = str(package_id or "").strip()
        if not cid or not pid:
            return jsonify({"success": False, "message": "conversation_id and package_id required"}), 400
        record = conversation_agent_store.get_stable_task_package(cid, pid)
        if record is None:
            return jsonify({"success": False, "message": "package not found"}), 404
        disk = record.get("disk") if isinstance(record.get("disk"), dict) else {}
        task_dir = Path(str(disk.get("task_dir") or "")).expanduser().resolve()
        if not task_dir.name or task_dir.parent.name != "tasks" or task_dir.parent.parent.name != ".chaco":
            return jsonify({"success": False, "message": "package workspace is invalid"}), 409
        workspace_dir = str(disk.get("workspace_dir") or "").strip()
        if not workspace_dir:
            workspace_dir = str(task_dir.parent.parent.parent)
        deleted = stable_task_package_store.delete_package(
            workspace_dir=workspace_dir,
            package_id=pid,
            conversation_id=cid,
        )
        # A running turn defers the move; the index must survive until then.
        if not deleted.get("pending"):
            conversation_agent_store.delete_task_package_records(cid, pid)
        return jsonify({"success": True, "deleted": deleted}), 200
    except FileNotFoundError:
        return jsonify({"success": False, "message": "package not found"}), 404
    except (PermissionError, RuntimeError, ValueError) as e:
        return jsonify({"success": False, "message": str(e)}), 409
    except Exception as e:
        logger.error(f"delete task package failed: {e}")
        return jsonify({"success": False, "message": str(e)}), 500


@agent_bp.route("/conversations/<conversation_id>/task-packages-trash", methods=["GET"])
@agent_bp.route("/conversations/<conversation_id>/task-packages-trash/", methods=["GET"])
async def list_deleted_conversation_task_packages(conversation_id: str):
    try:
        from server.app.core_tool.delegate_agent.task_packages import stable_task_package_store

        cid = str(conversation_id or "").strip()
        if not cid:
            return jsonify({"success": False, "message": "conversation_id is required"}), 400
        from server.app.core_tool.delegate_agent.agent_threads import conversation_agent_store

        workspace = str(
            conversation_agent_store.ensure_conversation_workspace(cid).get("workspace_dir") or ""
        )
        packages = stable_task_package_store.list_deleted_packages(
            workspace_dir=workspace,
            conversation_id=cid,
        )
        return jsonify({"success": True, "conversation_id": cid, "packages": packages}), 200
    except Exception as e:
        logger.error(f"list deleted task packages failed: {e}")
        return jsonify({"success": False, "message": str(e)}), 500


@agent_bp.route(
    "/conversations/<conversation_id>/task-packages-trash/<package_id>/restore",
    methods=["POST"],
)
async def restore_conversation_task_package(conversation_id: str, package_id: str):
    try:
        from server.app.core_tool.delegate_agent.task_packages import stable_task_package_store

        cid = str(conversation_id or "").strip()
        pid = str(package_id or "").strip()
        if not cid or not pid:
            return jsonify({"success": False, "message": "conversation_id and package_id required"}), 400
        from server.app.core_tool.delegate_agent.agent_threads import conversation_agent_store

        workspace = str(
            conversation_agent_store.ensure_conversation_workspace(cid).get("workspace_dir") or ""
        )
        restored = stable_task_package_store.restore_package(
            workspace_dir=workspace,
            package_id=pid,
            conversation_id=cid,
        )
        return jsonify({"success": True, "restored": restored}), 200
    except FileNotFoundError:
        return jsonify({"success": False, "message": "package not found in trash"}), 404
    except (PermissionError, RuntimeError, ValueError) as e:
        return jsonify({"success": False, "message": str(e)}), 409
    except Exception as e:
        logger.error(f"restore task package failed: {e}")
        return jsonify({"success": False, "message": str(e)}), 500


# ---------------------------------------------------------------------------
# Conversation meeting group chat (read-only inquiry, separate from dispatch)
# ---------------------------------------------------------------------------

@agent_bp.route("/conversations/<conversation_id>/meeting/", methods=["GET"])
@agent_bp.route("/conversations/<conversation_id>/meeting", methods=["GET"])
async def get_conversation_meeting(conversation_id: str):
    try:
        from server.app.core_tool.delegate_agent.meeting import get_meeting_state

        data = await asyncio.to_thread(get_meeting_state, conversation_id)
        return jsonify({"success": True, **data}), 200
    except Exception as exc:
        status = int(getattr(exc, "status_code", 500) or 500)
        if status >= 500:
            logger.error("get conversation meeting failed: %s", exc)
        return jsonify({"success": False, "message": str(exc)}), status


@agent_bp.route("/conversations/<conversation_id>/meeting/supervisor-draft", methods=["POST"])
@agent_bp.route("/conversations/<conversation_id>/meeting/supervisor-draft/", methods=["POST"])
async def create_conversation_meeting_draft(conversation_id: str):
    try:
        from server.app.core_tool.delegate_agent.meeting import create_supervisor_draft

        payload = await request.get_json(silent=True) or {}
        draft = await asyncio.to_thread(
            create_supervisor_draft,
            conversation_id,
            str(payload.get("topic") or ""),
        )
        return jsonify({"success": True, "draft": draft}), 200
    except Exception as exc:
        status = int(getattr(exc, "status_code", 500) or 500)
        if status >= 500:
            logger.error("create meeting draft failed: %s", exc)
        return jsonify({"success": False, "message": str(exc)}), status


@agent_bp.route("/conversations/<conversation_id>/meeting/run", methods=["POST"])
@agent_bp.route("/conversations/<conversation_id>/meeting/run/", methods=["POST"])
async def run_conversation_meeting(conversation_id: str):
    try:
        from server.app.core_tool.delegate_agent.meeting import run_meeting

        payload = await request.get_json(silent=True) or {}
        slots = payload.get("agent_slot_ids")
        if not isinstance(slots, list):
            slots = []
        meeting = await asyncio.to_thread(
            run_meeting,
            conversation_id,
            str(payload.get("topic") or ""),
            slots,
            use_draft=bool(payload.get("use_draft")),
        )
        return jsonify({"success": True, "meeting": meeting}), 200
    except Exception as exc:
        status = int(getattr(exc, "status_code", 500) or 500)
        if status >= 500:
            logger.error("run meeting failed: %s", exc)
        return jsonify({"success": False, "message": str(exc)}), status


@agent_bp.route("/conversations/<conversation_id>/meeting/new", methods=["POST"])
@agent_bp.route("/conversations/<conversation_id>/meeting/new/", methods=["POST"])
async def start_new_conversation_meeting(conversation_id: str):
    try:
        from server.app.core_tool.delegate_agent.meeting import start_new_meeting

        data = await asyncio.to_thread(start_new_meeting, conversation_id)
        return jsonify({"success": True, **data}), 200
    except Exception as exc:
        status = int(getattr(exc, "status_code", 500) or 500)
        if status >= 500:
            logger.error("new meeting failed: %s", exc)
        return jsonify({"success": False, "message": str(exc)}), status


@agent_bp.route(
    "/conversations/<conversation_id>/meeting/records/<record_id>/", methods=["GET"]
)
@agent_bp.route(
    "/conversations/<conversation_id>/meeting/records/<record_id>", methods=["GET"]
)
async def get_conversation_meeting_record(conversation_id: str, record_id: str):
    try:
        from server.app.core_tool.delegate_agent.meeting import get_record

        record = await asyncio.to_thread(get_record, conversation_id, record_id)
        return jsonify({"success": True, "record": record}), 200
    except Exception as exc:
        status = int(getattr(exc, "status_code", 500) or 500)
        if status >= 500:
            logger.error("get meeting record failed: %s", exc)
        return jsonify({"success": False, "message": str(exc)}), status


@agent_bp.route(
    "/conversations/<conversation_id>/meeting/records/<record_id>/restore/",
    methods=["POST"],
)
@agent_bp.route(
    "/conversations/<conversation_id>/meeting/records/<record_id>/restore",
    methods=["POST"],
)
async def restore_conversation_meeting_record(conversation_id: str, record_id: str):
    try:
        from server.app.core_tool.delegate_agent.meeting import restore_record

        data = await asyncio.to_thread(restore_record, conversation_id, record_id)
        return jsonify({"success": True, **data}), 200
    except Exception as exc:
        status = int(getattr(exc, "status_code", 500) or 500)
        if status >= 500:
            logger.error("restore meeting record failed: %s", exc)
        return jsonify({"success": False, "message": str(exc)}), status
