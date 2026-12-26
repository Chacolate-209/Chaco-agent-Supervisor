"""Local desktop voice settings and a restricted bridge to the home chat."""

import asyncio
import base64
import hmac
import ipaddress
import os
import re

from quart import Blueprint, Response, abort, jsonify, request

from server.app.core_tool.file.desktop_panel_launcher import authorize
from server.app.runtime.voice_plugin import VoiceError, voice_plugin


voice_bp = Blueprint("voice_chat", __name__, url_prefix="/api/voice-chat")
PANEL_TOKEN = os.environ.pop("CHACO_VOICE_PANEL_TOKEN", "")
PANEL_ORIGINS = {"http://tauri.localhost", "https://tauri.localhost", "tauri://localhost",
                 "http://localhost:1420", "http://127.0.0.1:1420"}
SETTINGS_ORIGINS = {f"http://{host}:{port}" for host in ("localhost", "127.0.0.1")
                    for port in (5090, 5091, 5092)}


@voice_bp.before_request
async def guard():
    try:
        local = ipaddress.ip_address(request.remote_addr or "").is_loopback
    except ValueError:
        local = False
    host = request.host.split(":")[0].lower()
    if not local or host not in {"127.0.0.1", "localhost"}:
        abort(403)
    origin = request.headers.get("Origin", "")
    if request.path.startswith("/api/voice-chat/panel/"):
        if origin and origin not in PANEL_ORIGINS:
            abort(403)
        if request.method == "OPTIONS":
            return Response(status=204)
        header = request.headers.get("Authorization", "")
        desktop = PANEL_TOKEN and hmac.compare_digest(header.encode(), f"Bearer {PANEL_TOKEN}".encode())
        if not desktop and not authorize(header):
            abort(401)
    elif origin and origin not in SETTINGS_ORIGINS and origin.rstrip("/") != request.host_url.rstrip("/"):
        abort(403)


@voice_bp.after_request
async def response_headers(response):
    origin = request.headers.get("Origin")
    if request.path.startswith("/api/voice-chat/panel/") and origin in PANEL_ORIGINS:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
        response.vary.add("Origin")
    response.headers["Cache-Control"] = "no-store"
    return response


@voice_bp.errorhandler(VoiceError)
async def voice_error(error):
    return jsonify(error=str(error)), 409


@voice_bp.get("/settings")
@voice_bp.get("/panel/status")
async def status():
    refresh_gpu = request.path.endswith("/settings") and request.args.get("refresh") == "1"
    return jsonify(await asyncio.to_thread(voice_plugin.status, refresh_gpu=refresh_gpu))


@voice_bp.post("/settings")
async def configure():
    changes = await request.get_json()
    if not isinstance(changes, dict):
        abort(400)
    return jsonify(await asyncio.to_thread(voice_plugin.configure, changes))


@voice_bp.post("/install")
async def install():
    return jsonify(await asyncio.to_thread(voice_plugin.install))


@voice_bp.delete("/install")
async def uninstall():
    return jsonify(await asyncio.to_thread(voice_plugin.uninstall))


async def _require_enabled():
    state = await asyncio.to_thread(voice_plugin.status)
    if not state["enabled"]:
        raise VoiceError(state["gpu_reason"] or "语音插件未启用或 CUDA 需要重新验证")
    return state


@voice_bp.get("/panel/history")
async def history():
    from server.app.core_tool.core.main_manager.history_manager import history_manager
    from server.app.core_tool.core.main_manager.memory_identity import (
        get_memory_owner_session_id, get_shared_conversation_id,
    )

    await _require_enabled()
    conversation_id = get_shared_conversation_id()
    latest = request.args.get("latest", type=int)
    async def load(limit):
        return await asyncio.to_thread(
            history_manager.get_conversation_records, conversation_id,
            session_id=get_memory_owner_session_id(), limit=limit,
        )

    if latest is not None:
        recent = await load(1)
        if recent and recent[-1]["id"] == latest:
            return Response(status=204)
    rows = await load(15)
    return jsonify(conversation_id=conversation_id, history=[
        {"id": row["id"], "user": row["user_input"], "assistant": row["assistant_response"]}
        for row in rows
    ])


def _turn_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"voice-[a-f0-9-]{36}", value):
        abort(400)
    return value


@voice_bp.post("/panel/send")
async def send():
    from server.app.core_tool.core.chat_glm import give_chat
    from server.app.core_tool.core.execution_lanes import RejectedExecutionError, run_interactive_call
    from server.app.core_tool.core.main_manager.memory_identity import get_shared_conversation_id

    await _require_enabled()
    data = await request.get_json()
    if not isinstance(data, dict):
        abort(400)
    text = str(data.get("text") or "").strip()
    if not text or len(text) > 2000:
        abort(400)
    client_id = _turn_id(data.get("id"))
    try:
        response = await run_interactive_call(
            give_chat, say_text=text, client_type="floating_window", client_id=client_id,
            conversation_id=get_shared_conversation_id(),
        )
    except RejectedExecutionError as exc:
        raise VoiceError("聊天队列繁忙，请稍后再试") from exc
    if response.get("task_error"):
        raise VoiceError("聊天未进入队列，请稍后再试")
    return jsonify(response)


@voice_bp.get("/panel/reply/<client_id>")
async def reply(client_id):
    from server.app.core_tool.core.message_cache import message_cache_manager

    await _require_enabled()
    rows = message_cache_manager.get_messages(f"floating_window_{_turn_id(client_id)}")
    final = next((row for row in reversed(rows) if row.get("role") == "ai"
                  and row.get("type") == "message"), None)
    status = next((row.get("status") for row in reversed(rows) if row.get("type") == "status"), "")
    if status in {"task_end", "task_error"}:
        return jsonify(done=True, text=(final or {}).get("content", ""),
                       failed=status == "task_error" or final is None
                       or (final or {}).get("response_state") == "failed")
    return jsonify(done=False)


@voice_bp.post("/panel/transcribe")
async def transcribe():
    state = await _require_enabled()
    if not state["input_enabled"]:
        raise VoiceError("语音输入已关闭")
    if request.content_length is None or not 8000 <= request.content_length <= 1_920_000:
        abort(413)
    audio = await request.get_data(cache=False)
    if len(audio) % 2 or not 8000 <= len(audio) <= 1_920_000:
        abort(400)
    payload = base64.b64encode(audio).decode("ascii")
    return jsonify(text=await asyncio.to_thread(voice_plugin.infer, "asr", payload))


@voice_bp.post("/panel/speak")
async def speak():
    await _require_enabled()
    data = await request.get_json()
    if not isinstance(data, dict):
        abort(400)
    text = str(data.get("text") or "").strip()
    if not text or len(text) > 200:
        abort(400)
    audio = await asyncio.to_thread(voice_plugin.infer, "tts", text)
    return Response(base64.b64decode(audio), mimetype="audio/wav")
