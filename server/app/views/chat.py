import asyncio
from datetime import datetime, timedelta
from pathlib import Path

from quart import request, Blueprint, jsonify, Response, stream_with_context

from server.app.core_tool.core.chat_glm import give_chat, task_processor_dispatch_queue
from server.app.core_tool.core.execution_lanes import (
    RejectedExecutionError,
    build_rejected_execution_payload,
    run_interactive_call,
)
from server.app.core_tool.core.message_cache import message_cache_manager
from server.app.core_tool.core.main_manager.history_manager import history_manager
from server.app.core_tool.core.main_manager.memory_identity import (
    SHARED_CONVERSATION_TITLE,
    get_memory_owner_session_id,
    get_shared_conversation_id,
    normalize_conversation_id,
)

mod = Blueprint('chat', __name__, url_prefix='/api/chat')
CHAT_SSE_HEARTBEAT_SECONDS = 10
_ALLOWED_CHAT_CLIENT_TYPES = {"web", "mobile", "floating_window"}


def _normalize_chat_client_type(value: object, default: str = "web") -> str:
    text = str(value or "").strip().lower()
    if text in _ALLOWED_CHAT_CLIENT_TYPES:
        return text
    return default

@mod.route('/sse', methods=['GET'])
async def sse():
    """SSE端点，用于实时推送消息"""
    client_id = request.args.get('client_id')
    client_type = request.args.get('client_type', 'web')
    
    if not client_id:
        return jsonify({"error": "Missing client_id parameter"}), 400
    
    # 组合client_id和client_type作为缓存键
    cache_key = f"{client_type}_{client_id}"
    
    @stream_with_context
    async def event_stream():
        # 发送初始连接成功消息
        yield "data: {\"type\": \"connected\", \"client_id\": \"" + client_id + "\"}\n\n"
        
        # 添加连接到缓存管理器
        connection = asyncio.Queue()
        message_cache_manager.add_connection(cache_key, connection)
        
        try:
            while True:
                # 长任务期间保持 SSE 活跃，避免浏览器/代理因空闲断开连接。
                try:
                    message = await asyncio.wait_for(
                        connection.get(),
                        timeout=CHAT_SSE_HEARTBEAT_SECONDS,
                    )
                except asyncio.TimeoutError:
                    yield "data: {\"type\": \"heartbeat\"}\n\n"
                    continue
                if message is None:  # 连接关闭信号
                    break
                yield message
        finally:
            # 移除连接
            message_cache_manager.remove_connection(cache_key, connection)
    
    response = Response(event_stream(), mimetype="text/event-stream")
    response.headers["Cache-Control"] = "no-cache"
    response.headers["Connection"] = "keep-alive"
    response.headers["X-Accel-Buffering"] = "no"
    return response


@mod.route('/', methods=['GET'])
async def chat_get():
    return "Chat Get!"


@mod.route('/messages', methods=['GET'])
async def get_cached_messages():
    """返回指定客户端当前缓存的聊天消息，供断线补拉使用。"""
    client_id = request.args.get('client_id')
    client_type = request.args.get('client_type', 'web')
    after_raw = request.args.get('after')

    if not client_id:
        return jsonify({"error": "Missing client_id parameter"}), 400

    after = None
    if after_raw not in (None, ""):
        try:
            after = float(after_raw)
        except (TypeError, ValueError):
            return jsonify({"error": "Invalid after parameter"}), 400

    cache_key = f"{client_type}_{client_id}"
    messages = []
    cid = request.args.get("conversation_id")
    request_id = request.args.get("request_id")
    # Check before taking the snapshot so a finishing worker cannot look
    # finished while its last message is missing from this response.
    pending = task_processor_dispatch_queue.is_pending(request_id, cache_key, cid) if cid and request_id else None
    for item in message_cache_manager.get_messages(cache_key):
        if cid and item.get("conversation_id") != cid:
            continue
        if request_id and item.get("request_id") != request_id:
            continue
        if item.get('role') == 'user':
            continue
        timestamp = item.get('timestamp')
        if after is not None:
            try:
                if float(timestamp or 0) <= after:
                    continue
            except (TypeError, ValueError):
                pass
        messages.append(item)

    return jsonify({
        "client_id": client_id,
        "client_type": client_type,
        "messages": messages,
        "pending": pending,
    }), 200

@mod.route('/system-state', methods=['GET'])
async def get_system_state():
    """返回当前系统状态，供前端初始化用"""
    from server.app.core_tool.core.system_state import system_state
    return jsonify({'state': system_state.current}), 200

@mod.route('/history', methods=['GET'])
async def get_today_history():
    """获取今天的历史记录（从SQLite读取）"""
    try:
        conversation_id = request.args.get('conversation_id')
        if conversation_id:
            normalized_conversation_id = normalize_conversation_id(conversation_id)
            after_id = request.args.get('after_id', type=int)
            records = history_manager.get_conversation_records(
                normalized_conversation_id,
                session_id=get_memory_owner_session_id(),
                after_id=after_id,
                limit=100 if after_id is not None else None,
            )
            history = [
                {
                    'id': r['id'],
                    'user': r['user_input'],
                    'assistant': r['assistant_response'],
                    'memory_refs': r.get('memory_refs') or [],
                    'timestamp': r['timestamp'],
                    'conversation_id': r['conversation_id'],
                    'client_type': r['client_type'],
                }
                for r in records
            ]
            title = ""
            if normalized_conversation_id == get_shared_conversation_id():
                title = SHARED_CONVERSATION_TITLE
            elif records:
                title = history_manager._build_conversation_title(
                    records[0].get('user_input'),
                    normalized_conversation_id,
                )
            return jsonify({
                'conversation_id': normalized_conversation_id,
                'title': title,
                'history': history,
            }), 200

        today = datetime.now().strftime('%Y-%m-%d')
        records = history_manager.get_daily_records_by_date(today)
        history = [
            {
                'user': r['user_input'],
                'assistant': r['assistant_response'],
                'memory_refs': r.get('memory_refs') or [],
            }
            for r in records
        ]
        return jsonify({'history': history}), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@mod.route('/conversation/<conversation_id>/clear', methods=['POST'])
async def clear_conversation(conversation_id):
    """Clear the home conversation's context; its shared note and schedules stay."""
    normalized = normalize_conversation_id(conversation_id)
    with task_processor_dispatch_queue.reserve_idle(normalized) as idle:
        if not idle:
            return jsonify({"error": "此会话仍有任务，请在结束后清空上下文。"}), 409
        return _clear_idle_conversation(normalized)


def _clear_idle_conversation(normalized):
    try:
        deleted = history_manager.clear_conversation(normalized)
        blocks_cleared = False
        try:
            from server.app.core_tool.core.recent_work_context import (
                conversation_block_state_store,
            )
            from server.app.core_tool.core.role_builder_tool import role_draft_store

            blocks_cleared = conversation_block_state_store.delete(
                conversation_id=normalized,
                session_id=get_memory_owner_session_id(),
            )
            role_draft_store.clear(normalized)
        except Exception:
            pass
        try:
            from server.app.core_tool.core.main_manager.context_compression import (
                context_compression_store,
            )

            # The dialogue the compressed context described is gone.  The
            # model-maintained shared note file is deliberately preserved.
            context_compression_store.clear(normalized)
        except Exception:
            pass
        if normalized == get_shared_conversation_id():
            try:
                from server.app.core_tool.core.library_ops import clear_pending_plan

                clear_pending_plan()
            except Exception:
                pass
        return jsonify(
            {
                'ok': True,
                'deleted': deleted,
                'blocks_cleared': blocks_cleared,
                'memory_kept': True,
            }
        ), 200
    except Exception as exc:
        return jsonify({'error': str(exc)}), 500


@mod.route('/conversations', methods=['GET'])
async def list_conversations():
    """返回最近会话列表，供前端按话题切换。"""
    try:
        client_type = str(request.args.get('client_type', 'web') or '').strip().lower()
        query_type = None if client_type in {"all", "*"} else client_type
        limit = int(request.args.get('limit', 100))
        conversations = history_manager.list_conversations(
            session_id=get_memory_owner_session_id(),
            client_type=query_type,
            limit=limit,
        )
        # The explicit topic rail names each conversation after its CLI
        # workspace folder; a conversation without a chosen workspace is
        # labelled as the default one.
        try:
            from server.app.core_tool.delegate_agent.agent_threads import conversation_agent_store
        except Exception:
            conversation_agent_store = None
        for item in conversations:
            if not isinstance(item, dict):
                continue
            cid = str(item.get("conversation_id") or "")
            settings = {}
            if conversation_agent_store is not None and cid:
                try:
                    settings = conversation_agent_store.get_conversation_settings(cid) or {}
                except Exception:
                    settings = {}
            workspace_dir = str(settings.get("workspace_dir") or "").strip()
            source = str(settings.get("workspace_source") or ("user" if workspace_dir else "default"))
            # Each conversation owns its own default folder, so the folder name
            # is the honest label even when the user never picked a workspace.
            workspace_name = (Path(workspace_dir).name if workspace_dir else "") or "默认工作区"
            item["workspace_dir"] = workspace_dir
            item["workspace_source"] = source
            item["workspace_name"] = workspace_name
        return jsonify({'conversations': conversations}), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@mod.route('/conversations/purge', methods=['POST'])
async def purge_conversations():
    """Delete throwaway conversations by id prefix (dry run unless apply=true)."""
    import shutil

    from server.app.runtime import get_data_path

    body = await request.json
    prefixes = [str(item).strip() for item in (body.get("prefixes") or []) if str(item).strip()]
    apply = bool(body.get("apply"))
    if not prefixes:
        return jsonify({"error": "prefixes is required"}), 400

    conversations = history_manager.list_conversations(
        session_id=get_memory_owner_session_id(),
        client_type="web",
        limit=500,
    )
    targets = [
        str(item.get("conversation_id") or "")
        for item in conversations
        if isinstance(item, dict)
        and any(str(item.get("conversation_id") or "").startswith(prefix) for prefix in prefixes)
    ]
    removed = []
    busy = []
    for cid in targets:
        if not cid:
            continue
        if not apply:
            removed.append(cid)
            continue
        with task_processor_dispatch_queue.reserve_idle(cid) as idle:
            if not idle:
                busy.append(cid)
                continue
            removed.append(cid)
            try:
                history_manager.clear_conversation(cid)
            except Exception:
                pass
            try:
                from server.app.core_tool.core.supervisor_library import delete_conversation_note

                delete_conversation_note(cid)
            except Exception:
                pass
            if cid == get_shared_conversation_id():
                try:
                    from server.app.core_tool.core.library_ops import clear_pending_plan

                    clear_pending_plan()
                except Exception:
                    pass
            for path in (
                get_data_path() / "conversations" / cid,
                get_data_path() / "workspaces" / cid,
            ):
                try:
                    if path.is_dir():
                        shutil.rmtree(path)
                except Exception:
                    pass
    return jsonify({"apply": apply, "matched": len(targets), "conversations": removed, "busy": busy}), 200

@mod.route('/history/older', methods=['GET'])
async def get_older_history():
    """获取指定日期之前的历史记录，用于上划加载（从SQLite读取）"""
    try:
        before = request.args.get('before')  # 格式: 2026-03-13
        limit = int(request.args.get('limit', 1))  # 加载几天的记录

        if before:
            cursor = datetime.strptime(before, '%Y-%m-%d')
        else:
            cursor = datetime.now()

        result = []
        checked = 0
        while len(result) < limit and checked < 30:
            cursor -= timedelta(days=1)
            checked += 1
            date_str = cursor.strftime('%Y-%m-%d')
            records = history_manager.get_daily_records_by_date(date_str)
            if records:
                result.append({
                    'date': date_str,
                    'history': [
                        {
                            'user': r['user_input'],
                            'assistant': r['assistant_response'],
                            'memory_refs': r.get('memory_refs') or [],
                        }
                        for r in records
                    ]
                })

        return jsonify({
            'days': result,
            'has_more': checked < 30
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@mod.route('/', methods=['POST'])
async def chat():
    """Web 端发送消息入口"""
    request_data = await request.json
    text = request_data.get('prompt') or request_data.get('message')
    client_id = request_data.get('client_id')
    conversation_id = request_data.get('conversation_id')
    client_type = _normalize_chat_client_type(request_data.get('client_type'), 'web')
    if text is None:
        return jsonify({"error": "Missing prompt or message"}), 400
    raw_skills = request_data.get('skills') or []
    skills = [str(item).strip() for item in raw_skills if str(item).strip()] if isinstance(raw_skills, list) else []
    message_meta = {
        "skills": skills,
        "skill_note": str(request_data.get('skill_note') or '').strip(),
        "skill_target": str(request_data.get('skill_target') or '').strip(),
    }

    try:
        response = await run_interactive_call(
            give_chat,
            say_text=str(text),
            client_type=client_type,
            client_id=client_id,
            conversation_id=conversation_id,
            message_meta=message_meta,
        )
        return jsonify(response), 200
    except RejectedExecutionError as exc:
        return jsonify(
            build_rejected_execution_payload(
                exc,
                message="当前聊天请求较多，请稍后再试。",
            )
        ), 503


@mod.route('/stop', methods=['POST'])
async def stop_supervisor_turn():
    data = await request.get_json(silent=True)
    if not isinstance(data, dict) or not all(data.get(k) for k in ("client_id", "conversation_id", "request_id")):
        return jsonify({"error": "缺少任务或会话标识"}), 400
    client_type = _normalize_chat_client_type(data.get("client_type"))
    accepted = task_processor_dispatch_queue.cancel(
        str(data["request_id"]), f"{client_type}_{data['client_id']}",
        normalize_conversation_id(data["conversation_id"]),
    )
    return jsonify({"accepted": accepted}), 200 if accepted else 404


@mod.route('/sendMessage', methods=['POST'])
async def send_message():
    """手机端发送消息入口"""
    try:
        data = await request.json
        client_id = data.get('client_id')
        conversation_id = data.get('conversation_id')
        response = await run_interactive_call(
            give_chat,
            say_text=data['message'],
            client_type='mobile',
            client_id=client_id,
            conversation_id=conversation_id,
        )
        return jsonify(response)
    except RejectedExecutionError as exc:
        return jsonify(
            build_rejected_execution_payload(
                exc,
                message="当前聊天请求较多，请稍后再试。",
            )
        ), 503
    except Exception as e:
        return jsonify({"response": f"发生错误: {str(e)}"}), 400


# ---------------------------------------------------------------- decisions
# A CLI that hits a decision writes ``question.json`` in its package.  These two
# routes let the UI show it as a card and post the answer back as a normal user
# turn, so the supervisor continues the same package.


def _conversation_workspace(conversation_id: str) -> str:
    from server.app.core_tool.delegate_agent.agent_threads import conversation_agent_store

    cid = str(conversation_id or "").strip()
    if not cid:
        return ""
    try:
        return str(conversation_agent_store.get_conversation_workspace(cid) or "").strip()
    except Exception:
        return ""


def _pending_questions(conversation_id: str) -> list[dict]:
    from server.app.core_tool.delegate_agent.task_packages import stable_task_package_store

    workspace = _conversation_workspace(conversation_id)
    if not workspace:
        return []
    tasks_root = Path(workspace) / ".chaco" / "tasks"
    if not tasks_root.is_dir():
        return []
    rows: list[dict] = []
    for package_dir in sorted(tasks_root.iterdir()):
        if not package_dir.is_dir():
            continue
        question = stable_task_package_store.read_package_question(workspace, package_dir.name)
        if not question:
            continue
        metadata = stable_task_package_store.load_package(workspace, package_dir.name)
        rows.append(
            {
                **question,
                "title": str((metadata or {}).get("title") or "").strip()[:80],
            }
        )
    return rows


@mod.route('/pending-questions', methods=['GET'])
async def pending_questions():
    conversation_id = request.args.get('conversation_id')
    return jsonify({"questions": _pending_questions(str(conversation_id or ""))}), 200


@mod.route('/decision', methods=['POST'])
async def post_decision():
    """Answer one package's pending question and continue it."""
    data = await request.json
    conversation_id = str(data.get('conversation_id') or '').strip()
    package_id = str(data.get('package_id') or '').strip()
    answer = str(data.get('answer') or '').strip()
    client_id = data.get('client_id')
    if not conversation_id or not package_id or not answer:
        return jsonify({"error": "Missing conversation_id / package_id / answer"}), 400

    from server.app.core_tool.delegate_agent.task_packages import stable_task_package_store

    workspace = _conversation_workspace(conversation_id)
    question = stable_task_package_store.read_package_question(workspace, package_id) if workspace else {}
    if not question:
        return jsonify({"error": "No pending question for this package"}), 404

    text = (
        f"关于任务包 {package_id} 的问题「{question.get('question')}」，我的决定：{answer}。"
        f"请据此继续这个包。"
    )
    try:
        response = await run_interactive_call(
            give_chat,
            say_text=text,
            client_type='web',
            client_id=client_id,
            conversation_id=conversation_id,
        )
        if response.get("task_status") == "rejected":
            return jsonify({"ok": False, "error": "queue_full"}), 503
        stable_task_package_store.clear_package_question(workspace, package_id)
        return jsonify({"ok": True, "response": response}), 200
    except RejectedExecutionError as exc:
        return jsonify(build_rejected_execution_payload(exc, message="当前聊天请求较多，请稍后再试。")), 503
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500
