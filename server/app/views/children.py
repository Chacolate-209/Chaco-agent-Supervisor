from __future__ import annotations

import asyncio
import json
import shutil
import tempfile
from pathlib import Path

from inspect import isawaitable

from quart import Blueprint, jsonify, request, send_file, websocket

from server.app.core_tool.delegate_agent import children as children_api

children_bp = Blueprint("children", __name__, url_prefix="/api/agent/children")


def _panel_authorized(child_id: str):
    if children_api.verify_child_panel_token(child_id, request.headers.get("Authorization") or ""):
        return None
    return jsonify({"success": False, "error": "unauthorized"}), 401


@children_bp.route("/pairing/resolve", methods=["POST"])
async def resolve_panel_pairing_route():
    """Resolve a stable Worker identity for the minimal desktop pair flow.

    This is intentionally token-authenticated rather than JWT-authenticated:
    it is called by the Worker service itself before it knows its own child
    registry id.  It returns no registry data or secret.
    """
    payload = await request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify({"success": False, "error": "payload must be object"}), 400
    result = children_api.resolve_child_panel_pairing(
        str(payload.get("worker_id") or ""),
        request.headers.get("Authorization") or "",
    )
    return jsonify(result), (200 if result.get("success") else 401)


@children_bp.route("/<child_id>/panel", methods=["GET"])
async def child_panel_snapshot_route(child_id: str):
    """Narrow read-only endpoint used by the paired Worker floating panel."""
    denied = _panel_authorized(child_id)
    if denied is not None:
        return denied
    # This request is the Worker-side heartbeat.  It is authenticated before
    # writing anything, so an arbitrary browser request cannot make a Worker
    # appear online in the main-system registry.
    children_api.record_child_panel_heartbeat(child_id)
    try:
        hours = int(request.args.get("hours") or 36)
    except (TypeError, ValueError):
        hours = 36
    result = children_api.build_child_panel_snapshot(child_id, hours=hours)
    return jsonify(result), (200 if result.get("success") else 400)


@children_bp.route("/<child_id>/panel/roles/<role_id>/messages", methods=["POST"])
async def child_role_message_route(child_id: str, role_id: str):
    """Let a paired Worker send one message to a master-side workbench role."""
    denied = _panel_authorized(child_id)
    if denied is not None:
        return denied
    payload = await request.get_json(silent=True) or {}
    result = children_api.submit_child_role_message(
        child_id,
        role_id,
        str(payload.get("message") or ""),
        conversation_id=str(payload.get("conversation_id") or ""),
    )
    if result.get("success"):
        return jsonify(result), 200
    return jsonify(result), 400


@children_bp.route("/<child_id>/panel/runtime-profile", methods=["GET"])
async def child_panel_runtime_profile_route(child_id: str):
    """Private model profile endpoint for the paired Worker process.

    It deliberately does not appear in the floating-panel snapshot.  A Worker
    obtains it only when starting a native Agent task and keeps the secret in
    memory while building that task's LLM adapter.
    """
    denied = _panel_authorized(child_id)
    if denied is not None:
        return denied
    result = children_api.build_child_agent_runtime_profile(child_id)
    response = jsonify(result)
    response.headers["Cache-Control"] = "no-store"
    return response, (200 if result.get("success") else 400)


async def _panel_capture_bytes():
    files = await request.files
    upload = files.get("image")
    if upload is None:
        raise ValueError("image is required")
    payload = upload.read()
    content = await payload if isawaitable(payload) else payload
    if not isinstance(content, bytes):
        content = bytes(content or b"")
    return content


@children_bp.route("/<child_id>/panel/capture/ask", methods=["POST"])
async def child_panel_capture_ask_route(child_id: str):
    """Answer one desktop capture without exposing host vision credentials."""
    denied = _panel_authorized(child_id)
    if denied is not None:
        return denied
    try:
        content = await _panel_capture_bytes()
        prompt = str((await request.form).get("prompt") or "")
        from server.app.core_tool.services.desktop_capture import ask_capture

        answer = await asyncio.to_thread(ask_capture, content, prompt)
        return jsonify({"success": True, "answer": answer})
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception:
        return jsonify({"success": False, "error": "截图问图执行失败"}), 500


@children_bp.route("/<child_id>/panel/capture/translate", methods=["POST"])
async def child_panel_capture_translate_route(child_id: str):
    """OCR then translate a capture on the host text model (not vision)."""
    denied = _panel_authorized(child_id)
    if denied is not None:
        return denied
    try:
        content = await _panel_capture_bytes()
        from server.app.core_tool.services.desktop_capture import translate_capture

        result = await asyncio.to_thread(translate_capture, content)
        return jsonify({"success": True, **result})
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception:
        return jsonify({"success": False, "error": "截图翻译执行失败"}), 500


@children_bp.route("/<child_id>/panel/files", methods=["GET"])
async def child_panel_files_route(child_id: str):
    """Read-only warehouse browser for one paired Worker."""
    denied = _panel_authorized(child_id)
    if denied is not None:
        return denied
    result = await asyncio.to_thread(
        children_api.list_child_warehouse_files,
        child_id,
        str(request.args.get("path") or ""),
    )
    return jsonify(result), (200 if result.get("success") else 400)


@children_bp.route("/<child_id>/panel/upload", methods=["POST"])
async def child_panel_upload_route(child_id: str):
    """Receive one owner-selected Worker file into the warehouse review queue."""
    denied = _panel_authorized(child_id)
    if denied is not None:
        return denied
    upload = (await request.files).get("file")
    if upload is None:
        return jsonify({"success": False, "error": "file is required"}), 400
    result = await asyncio.to_thread(
        children_api.receive_worker_panel_upload_stream,
        child_id,
        filename=str(upload.filename or "upload.bin"),
        source=upload.stream,
    )
    if result.get("success"):
        return jsonify(result)
    status = 413 if str(result.get("error") or "") == "file too large" else 400
    return jsonify(result), status


@children_bp.route("/<child_id>/panel/exchange/copy", methods=["POST"])
async def child_panel_exchange_copy_route(child_id: str):
    denied = _panel_authorized(child_id)
    if denied is not None:
        return denied
    from server.app.security.download_auth import verify_login_password_attempt

    payload = await request.get_json(silent=True) or {}
    valid, retry_after = verify_login_password_attempt(
        str(payload.get("password") or ""),
        f"worker:{child_id}:exchange_copy",
    )
    if not valid:
        return jsonify({"success": False, "error": "invalid_password", "retry_after": retry_after}), 403
    result = await asyncio.to_thread(
        children_api.copy_child_file_to_exchange,
        child_id,
        str(payload.get("path") or ""),
    )
    return jsonify(result), (200 if result.get("success") else 400)


@children_bp.route("/<child_id>/panel/exchange/download", methods=["POST"])
async def child_panel_exchange_download_route(child_id: str):
    denied = _panel_authorized(child_id)
    if denied is not None:
        return denied
    payload = await request.get_json(silent=True) or {}
    from server.app.security.download_auth import verify_login_password_attempt

    valid, retry_after = verify_login_password_attempt(
        str(payload.get("password") or ""),
        f"worker:{child_id}:exchange_download:{request.remote_addr or 'unknown'}",
    )
    if retry_after:
        response = jsonify({"success": False, "error": "尝试次数过多，请稍后再试", "retry_after": retry_after})
        response.headers["Retry-After"] = str(retry_after)
        return response, 429
    if not valid:
        return jsonify({"success": False, "error": "主系统登录密码错误"}), 401
    try:
        target = children_api.resolve_child_exchange_file(
            child_id,
            str(payload.get("path") or ""),
        )
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 404
    return await send_file(str(target), as_attachment=True, attachment_filename=target.name)


@children_bp.route("/<child_id>/panel/pull", methods=["POST"])
async def child_panel_pull_route(child_id: str):
    denied = _panel_authorized(child_id)
    if denied is not None:
        return denied
    payload = await request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify({"success": False, "error": "payload must be object"}), 400
    from server.app.security.download_auth import verify_login_password_attempt

    valid, retry_after = verify_login_password_attempt(
        str(payload.get("password") or ""),
        f"worker:{child_id}:{request.remote_addr or 'unknown'}",
    )
    if retry_after:
        response = jsonify({"success": False, "error": "尝试次数过多，请稍后再试", "retry_after": retry_after})
        response.headers["Retry-After"] = str(retry_after)
        return response, 429
    if not valid:
        return jsonify({"success": False, "error": "主系统登录密码错误"}), 401
    source = children_api.resolve_host_transfer_source(str(payload.get("source_id") or ""))
    if source is None:
        return jsonify({"success": False, "error": "source_not_found_or_not_allowed"}), 404
    result = children_api.send_host_file_to_child(
        child_id,
        source_path=str(source),
        zone=str(payload.get("zone") or "temp"),
        dest_path=source.name,
        overwrite=False,
    )
    return jsonify(result), (200 if result.get("success") else int(result.get("status_code") or 400))


@children_bp.route("", methods=["GET"])
async def list_children():
    return jsonify({"success": True, **children_api.public_registry()})


@children_bp.route("", methods=["POST"])
async def upsert_child_route():
    payload = await request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify({"success": False, "error": "payload must be object"}), 400
    try:
        # The normal UI sends only a Tailscale address and its pairing token.
        # Keep the generic upsert path for scripts and advanced migrations.
        if "address" in payload:
            result = children_api.register_child_from_pairing_target(
                address=str(payload.get("address") or ""),
                token=str(payload.get("token") or ""),
            )
            status = 200 if result.get("success") else 400
            if not result.get("success"):
                return jsonify(result), status
            registry = result.get("registry") if isinstance(result.get("registry"), dict) else {}
            return jsonify({"success": True, **children_api.public_registry(registry), "child": result.get("child")})
        registry = children_api.upsert_child(payload)
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    return jsonify({"success": True, **children_api.public_registry(registry)})


@children_bp.route("/<child_id>", methods=["DELETE"])
async def delete_child_route(child_id: str):
    registry = children_api.delete_child(child_id)
    return jsonify({"success": True, **children_api.public_registry(registry)})


@children_bp.route("/<child_id>/probe", methods=["POST"])
async def probe_child_route(child_id: str):
    result = children_api.probe_child(child_id)
    status = 200 if result.get("success") else 400
    return jsonify(result), status


@children_bp.route("/<child_id>/runs", methods=["POST"])
async def run_child_route(child_id: str):
    payload = await request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify({"success": False, "error": "payload must be object"}), 400
    goal = str(payload.get("goal") or payload.get("task") or "").strip()
    sync = bool(payload.get("sync", True))
    result = children_api.run_on_child(child_id, goal=goal, payload=payload, sync=sync)
    status = 200 if result.get("success") else int(result.get("status_code") or 400)
    if status == 200 and result.get("response", {}).get("accepted"):
        status = 202
    return jsonify(result), status


@children_bp.route("/<child_id>/terminal/open", methods=["POST"])
async def open_child_terminal_route(child_id: str):
    """Open a streamed PTY on a remote Worker for one of its local CLIs."""
    payload = await request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify({"success": False, "error": "payload must be object"}), 400
    result = children_api.open_child_terminal(
        child_id,
        cli_id=str(payload.get("cli_id") or ""),
        rows=int(payload.get("rows") or 30),
        cols=int(payload.get("cols") or 100),
    )
    status = 200 if result.get("success") else int(result.get("status_code") or 400)
    return jsonify(result), status


@children_bp.route("/<child_id>/terminal/<terminal_id>/files", methods=["GET"])
async def list_child_terminal_files_route(child_id: str, terminal_id: str):
    result = children_api.list_child_terminal_files(child_id, terminal_id)
    status = 200 if result.get("success") else int(result.get("status_code") or 400)
    return jsonify(result), status


@children_bp.route("/<child_id>/workspace/browse", methods=["GET"])
async def list_child_workspace_files_route(child_id: str):
    path = str(request.args.get("path") or "")
    internal = str(request.args.get("internal") or "").strip().lower() in {"1", "true", "yes"}
    result = await asyncio.to_thread(children_api.list_child_workspace_files, child_id, path, internal)
    return jsonify(result), (200 if result.get("success") else int(result.get("status_code") or 400))


@children_bp.route("/<child_id>/workspace/browse/download", methods=["GET"])
async def download_child_workspace_file_route(child_id: str):
    from quart import Response

    path = str(request.args.get("path") or "")
    result = await asyncio.to_thread(children_api.download_child_workspace_file, child_id, path)
    if not result.get("success"):
        return jsonify(result), 404
    response = Response(result["content"], mimetype="application/octet-stream")
    response.headers["Content-Disposition"] = f'attachment; filename="{result["filename"]}"'
    return response


@children_bp.route("/<child_id>/workspace/browse", methods=["POST"])
async def upload_child_workspace_file_route(child_id: str):
    files = await request.files
    upload = files.get("file")
    if upload is None:
        return jsonify({"success": False, "error": "file is required"}), 400
    form = await request.form
    payload = upload.read()
    if hasattr(payload, "__await__"):
        payload = await payload
    result = await asyncio.to_thread(
        children_api.upload_child_workspace_file,
        child_id,
        str(form.get("path") or ""),
        str(upload.filename or "upload.bin"),
        payload,
        str(form.get("conflict") or "error"),
    )
    return jsonify(result), (200 if result.get("success") else int(result.get("status_code") or 400))


@children_bp.route("/<child_id>/workspace/browse/mkdir", methods=["POST"])
async def create_child_workspace_dir_route(child_id: str):
    body = await request.get_json(silent=True) or {}
    result = await asyncio.to_thread(
        children_api.create_child_workspace_dir, child_id, str((body or {}).get("path") or "")
    )
    return jsonify(result), (200 if result.get("success") else int(result.get("status_code") or 400))


@children_bp.route("/<child_id>/workspace/browse/move", methods=["POST"])
async def move_child_workspace_entry_route(child_id: str):
    body = await request.get_json(silent=True) or {}
    result = await asyncio.to_thread(
        children_api.move_child_workspace_entry,
        child_id,
        str((body or {}).get("from") or ""),
        str((body or {}).get("to") or ""),
        overwrite=bool((body or {}).get("overwrite")),
    )
    return jsonify(result), (200 if result.get("success") else int(result.get("status_code") or 400))


@children_bp.route("/<child_id>/workspace/browse/delete", methods=["POST"])
async def delete_child_workspace_entry_route(child_id: str):
    body = await request.get_json(silent=True) or {}
    result = await asyncio.to_thread(
        children_api.delete_child_workspace_entry, child_id, str((body or {}).get("path") or "")
    )
    return jsonify(result), (200 if result.get("success") else int(result.get("status_code") or 400))


@children_bp.route("/<child_id>/terminal/history", methods=["GET"])
async def list_child_terminal_history_route(child_id: str):
    result = children_api.list_child_terminal_history(child_id)
    return jsonify(result), (200 if result.get("success") else 400)


@children_bp.route("/<child_id>/terminal/<terminal_id>/files/download", methods=["GET"])
async def download_child_terminal_file_route(child_id: str, terminal_id: str):
    path = str(request.args.get("path") or "")
    result = await asyncio.to_thread(children_api.download_child_terminal_file, child_id, terminal_id, path)
    if not result.get("success"):
        return jsonify(result), 404
    from quart import Response

    response = Response(result["content"], mimetype="application/octet-stream")
    response.headers["Content-Disposition"] = f'attachment; filename="{result["filename"]}"'
    return response


@children_bp.route("/<child_id>/terminal/<terminal_id>/files", methods=["POST"])
async def push_child_terminal_file_route(child_id: str, terminal_id: str):
    form = await request.form
    upload = (await request.files).get("file")
    if upload is None:
        return jsonify({"success": False, "error": "file is required"}), 400
    payload = upload.read()
    if hasattr(payload, "__await__"):
        payload = await payload
    result = await asyncio.to_thread(
        children_api.push_child_terminal_file,
        child_id,
        terminal_id,
        filename=str(upload.filename or "upload.bin"),
        data=payload,
        subdir=str(form.get("subdir") or ""),
    )
    status = 200 if result.get("success") else int(result.get("status_code") or 400)
    return jsonify(result), status


@children_bp.websocket("/<child_id>/terminal/<terminal_id>/ws")
async def child_terminal_socket(child_id: str, terminal_id: str):
    """Relay the browser to the Worker's PTY socket."""
    import websockets

    ticket = str(websocket.args.get("ticket") or "")
    upstream_url = children_api.child_terminal_ws_url(child_id, terminal_id, ticket)
    if not upstream_url:
        return
    try:
        # proxy=None: the WebSocket client must not read the Windows system
        # proxy (Clash and friends) — Tailscale peers are reached directly.
        upstream = await websockets.connect(upstream_url, open_timeout=15, max_size=None, proxy=None)
    except Exception:
        return
    try:
        async def downstream():
            async for message in upstream:
                await websocket.send(message if isinstance(message, str) else message.decode("utf-8", "replace"))

        async def upstream_input():
            while True:
                raw = await websocket.receive()
                await upstream.send(raw if isinstance(raw, str) else raw.decode("utf-8", "replace"))

        sender = asyncio.create_task(downstream())
        receiver = asyncio.create_task(upstream_input())
        done, pending = await asyncio.wait({sender, receiver}, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
    finally:
        try:
            await upstream.close()
        except Exception:
            pass


@children_bp.route("/<child_id>/runs/<run_id>", methods=["GET"])
async def get_child_run_route(child_id: str, run_id: str):
    result = children_api.get_child_run(child_id, run_id)
    status = 200 if result.get("success") else int(result.get("status_code") or 400)
    return jsonify(result), status


@children_bp.route("/<child_id>/runs/<run_id>/artifacts/import", methods=["POST"])
async def import_child_artifact_route(child_id: str, run_id: str):
    payload = await request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify({"success": False, "error": "payload must be object"}), 400
    rel_path = str(payload.get("path") or payload.get("rel_path") or "").strip()
    if not rel_path:
        return jsonify({"success": False, "error": "path is required"}), 400
    # Workbench now issues signed v2 jobs. Keep the old artifact endpoint
    # compatible while importing those outputs through manifest/hash checks.
    if str(run_id).startswith("wjob-"):
        result = children_api.download_child_job_output(child_id, run_id, rel_path)
    else:
        result = children_api.download_child_artifact(child_id, run_id, rel_path)
    status = 200 if result.get("success") else 400
    return jsonify(result), status


@children_bp.route("/<child_id>/jobs", methods=["POST"])
async def submit_child_job_route(child_id: str):
    payload = await request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify({"success": False, "error": "payload must be object"}), 400
    result = children_api.submit_child_job(
        child_id,
        goal=str(payload.get("goal") or payload.get("task") or "").strip(),
        input_files=list(payload.get("input_files") or []),
        context=payload.get("context") if isinstance(payload.get("context"), dict) else {},
        # These requests are authenticated as master UI operations.  The
        # Worker still performs its own local double-consent check.
        allow_shell=bool(payload.get("allow_shell", False)),
        allow_cli=list(payload.get("allow_cli") or []),
        expires_in_minutes=int(payload.get("expires_in_minutes") or 60),
        sync=bool(payload.get("sync", False)),
        dry_run=bool(payload.get("dry_run", False)),
    )
    status = 200 if result.get("success") else int(result.get("status_code") or 400)
    if status == 200 and (result.get("response") or {}).get("accepted"):
        status = 202
    return jsonify(result), status


@children_bp.route("/<child_id>/jobs/claim", methods=["POST"])
async def child_job_claim_route(child_id: str):
    """Worker-initiated pull: claim the next queued job over an outbound link."""
    denied = _panel_authorized(child_id)
    if denied is not None:
        return denied
    payload = await request.get_json(silent=True) or {}
    lease_seconds = payload.get("lease_seconds") if isinstance(payload, dict) else 120
    result = children_api.claim_child_job(child_id, lease_seconds=int(lease_seconds or 120))
    return jsonify(result), (200 if result.get("success") else 400)


@children_bp.route("/<child_id>/jobs/<job_id>/inputs/<field>", methods=["GET"])
async def child_job_input_route(child_id: str, job_id: str, field: str):
    denied = _panel_authorized(child_id)
    if denied is not None:
        return denied
    path = children_api.child_job_input_file(child_id, job_id, field)
    if path is None:
        return jsonify({"success": False, "error": "input_not_found"}), 404
    return await send_file(path, as_attachment=True, attachment_filename=path.name)


@children_bp.route("/<child_id>/jobs/<job_id>/result", methods=["POST"])
async def child_job_result_route(child_id: str, job_id: str):
    """Worker uploads its signed result manifest and declared artifacts."""
    denied = _panel_authorized(child_id)
    if denied is not None:
        return denied
    form = await request.form
    files = await request.files
    try:
        manifest = json.loads(str(form.get("manifest") or "{}"))
        signature = str(form.get("signature") or "")
    except Exception:
        return jsonify({"success": False, "error": "invalid_manifest"}), 400
    if not isinstance(manifest, dict) or not signature:
        return jsonify({"success": False, "error": "invalid_manifest"}), 400
    artifacts = []
    work = Path(tempfile.mkdtemp(prefix="worker-result-"))
    try:
        for index, item in enumerate(manifest.get("artifacts") or []):
            if not isinstance(item, dict):
                continue
            upload = files.get(f"artifact_{index}")
            if upload is None:
                continue
            target = work / str(index)
            await upload.save(str(target))
            artifacts.append(
                {
                    "field": f"artifact_{index}",
                    "path": str(item.get("path") or ""),
                    "size": target.stat().st_size,
                    "source": target,
                }
            )
        result = children_api.record_child_job_result(
            child_id,
            job_id,
            result_manifest=manifest,
            result_signature=signature,
            artifacts=artifacts,
        )
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return jsonify(result), (200 if result.get("success") else 400)


@children_bp.route("/<child_id>/jobs/<job_id>/release", methods=["POST"])
async def child_job_release_route(child_id: str, job_id: str):
    denied = _panel_authorized(child_id)
    if denied is not None:
        return denied
    payload = await request.get_json(silent=True) or {}
    result = children_api.release_child_job(
        child_id,
        job_id,
        reason=str(payload.get("reason") or "") if isinstance(payload, dict) else "",
    )
    return jsonify(result), (200 if result.get("success") else 400)


@children_bp.route("/<child_id>/jobs/<job_id>", methods=["GET"])
async def get_child_job_route(child_id: str, job_id: str):
    result = children_api.get_child_job(child_id, job_id)
    return jsonify(result), (200 if result.get("success") else int(result.get("status_code") or 400))


@children_bp.route("/<child_id>/workspace/files", methods=["GET"])
async def list_child_workspace_route(child_id: str):
    zone = str(request.args.get("zone") or "storage")
    path = str(request.args.get("path") or "")
    recursive_raw = str(request.args.get("recursive") or "1").strip().lower()
    recursive = recursive_raw not in {"0", "false", "no"}
    result = children_api.list_child_workspace(child_id, zone=zone, path=path, recursive=recursive)
    status = 200 if result.get("success") else int(result.get("status_code") or 400)
    return jsonify(result), status


@children_bp.route("/<child_id>/workspace/send", methods=["POST"])
async def send_child_workspace_route(child_id: str):
    content_type = str(request.content_type or "")
    if "multipart/form-data" in content_type:
        form = await request.form
        files = await request.files
        zone = str(form.get("zone") or "storage")
        dest_path = str(form.get("path") or form.get("dest_path") or "")
        overwrite = str(form.get("overwrite") or "1").strip().lower() not in {"0", "false", "no"}
        source_path = str(form.get("source_path") or "")
        source_id = str(form.get("source_id") or "")
        upload = files.get("file")
        if upload is not None:
            result = await asyncio.to_thread(
                children_api.upload_to_child_workspace,
                child_id,
                zone=zone,
                dest_path=dest_path or str(upload.filename or "upload.bin"),
                filename=str(upload.filename or "upload.bin"),
                source=upload.stream,
                overwrite=overwrite,
            )
        elif source_id:
            source = children_api.resolve_host_transfer_source(source_id)
            if source is None:
                return jsonify({"success": False, "error": "source_not_found_or_not_allowed"}), 404
            result = children_api.send_host_file_to_child(
                child_id,
                source_path=str(source),
                zone=zone,
                dest_path=dest_path or source.name,
                overwrite=overwrite,
            )
        elif source_path:
            result = children_api.send_host_file_to_child(
                child_id,
                source_path=source_path,
                zone=zone,
                dest_path=dest_path,
                overwrite=overwrite,
            )
        else:
            return jsonify({"success": False, "error": "file or source_path is required"}), 400
    else:
        payload = await request.get_json(silent=True) or {}
        if not isinstance(payload, dict):
            return jsonify({"success": False, "error": "payload must be object"}), 400
        zone = str(payload.get("zone") or "storage")
        dest_path = str(payload.get("path") or payload.get("dest_path") or "")
        source_path = str(payload.get("source_path") or "")
        source_id = str(payload.get("source_id") or "")
        overwrite = bool(payload.get("overwrite", True))
        if source_id:
            source = children_api.resolve_host_transfer_source(source_id)
            if source is None:
                return jsonify({"success": False, "error": "source_not_found_or_not_allowed"}), 404
            result = children_api.send_host_file_to_child(
                child_id,
                source_path=str(source),
                zone=zone,
                dest_path=dest_path or source.name,
                overwrite=overwrite,
            )
        elif source_path:
            result = children_api.send_host_file_to_child(
                child_id,
                source_path=source_path,
                zone=zone,
                dest_path=dest_path,
                overwrite=overwrite,
            )
        elif payload.get("content") is not None or payload.get("content_base64"):
            import base64

            raw = payload.get("content_base64")
            data = base64.b64decode(str(raw)) if raw else str(payload.get("content") or "").encode("utf-8")
            result = children_api.upload_to_child_workspace(
                child_id,
                zone=zone,
                dest_path=dest_path or str(payload.get("name") or "upload.bin"),
                filename=str(payload.get("name") or "upload.bin"),
                data=data,
                overwrite=overwrite,
            )
        else:
            return jsonify({"success": False, "error": "source_path or content is required"}), 400
    status = 200 if result.get("success") else int(result.get("status_code") or 400)
    return jsonify(result), status


@children_bp.route("/<child_id>/workspace/sources", methods=["GET"])
async def list_child_workspace_sources_route(child_id: str):
    """List master-managed files that the selected Worker may receive.

    The returned ids are scoped relative paths, not host paths.  The matching
    send route resolves them again under the same allowlisted source roots.
    """
    if not children_api.get_child(child_id):
        return jsonify({"success": False, "error": "child_not_found"}), 404
    try:
        limit = int(request.args.get("limit") or 120)
    except (TypeError, ValueError):
        limit = 120
    return jsonify({"success": True, "sources": children_api.list_host_transfer_sources(limit=max(1, min(limit, 200)))})


@children_bp.route("/<child_id>/workspace/import", methods=["POST"])
async def import_child_workspace_route(child_id: str):
    payload = await request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify({"success": False, "error": "payload must be object"}), 400
    zone = str(payload.get("zone") or "storage")
    path = str(payload.get("path") or payload.get("rel_path") or "").strip()
    if not path:
        return jsonify({"success": False, "error": "path is required"}), 400
    result = children_api.import_child_workspace_file(child_id, zone=zone, path=path)
    status = 200 if result.get("success") else int(result.get("status_code") or 400)
    return jsonify(result), status
