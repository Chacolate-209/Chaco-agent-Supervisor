"""Shared project chat with optional sequential CLI question rounds."""

from __future__ import annotations

import copy
import json
import logging
import shutil
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .agent_threads import _safe_id, conversation_agent_store
from .config import DelegateAgentConfigStore
from .consultation import _consultation_config, _normalize_opinion
from .external import run_local_external
from .local_provider_session import resolve_provider_session_strategy
from .providers import normalize_provider_id

MAX_INVITEES = 8
MAX_TOPIC_CHARS = 4000
MAX_DRAFT_CHARS = 2000
MAX_AGENT_REPLY_CHARS = 4000
MAX_RECORDS = 30
logger = logging.getLogger(__name__)

_LOCKS_GUARD = threading.Lock()
_LOCKS: Dict[str, threading.Lock] = {}
_RUNNING_GUARD = threading.Lock()
_RUNNING: set[str] = set()


class MeetingError(ValueError):
    """User-facing meeting validation/business error."""

    def __init__(self, message: str, *, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _utc_now() -> str:
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _text(value: Any, limit: int = 0) -> str:
    text = str(value or "").strip()
    if limit and len(text) > limit:
        return text[:limit]
    return text


def _conversation_id(conversation_id: Any) -> str:
    cid = _text(conversation_id)
    if not cid:
        raise MeetingError("conversation_id is required")
    if _safe_id(cid) != cid or cid in {".", ".."}:
        raise MeetingError("无效的话题 ID")
    return cid


def _meeting_dir(conversation_id: str) -> Path:
    workspace = Path(conversation_agent_store.ensure_conversation_workspace(conversation_id)["workspace_dir"]).resolve()
    parent = (workspace / ".chaco" / "meeting").resolve()
    parent.relative_to(workspace)
    path = (parent / f"topic-{_safe_id(conversation_id)}").resolve()
    path.relative_to(parent)
    path.mkdir(parents=True, exist_ok=True)
    return path


def collaboration_paths(conversation_id: str, agent_slot_id: str = "") -> Dict[str, Path]:
    root = _meeting_dir(conversation_id)
    shared = (root / "shared").resolve()
    shared.relative_to(root)
    shared.mkdir(exist_ok=True)
    paths = {"board": root / "messages.jsonl", "shared": shared, "participants": root / "participants.json"}
    if agent_slot_id:
        outbox = (root / "outbox" / f"agent-{_safe_id(agent_slot_id)}").resolve()
        outbox.relative_to(root)
        outbox.mkdir(parents=True, exist_ok=True)
        paths["outbox"] = outbox
    return paths


def _active_path(conversation_id: str) -> Path:
    return _meeting_dir(conversation_id) / "active.json"


def _records_path(conversation_id: str) -> Path:
    return _meeting_dir(conversation_id) / "records.json"


def _conv_lock(conversation_id: str) -> threading.Lock:
    with _LOCKS_GUARD:
        lock = _LOCKS.get(conversation_id)
        if lock is None:
            lock = threading.Lock()
            _LOCKS[conversation_id] = lock
        return lock


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + f".{uuid.uuid4().hex[:8]}.tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)


def _read_json(path: Path, default: Any) -> Any:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return payload if isinstance(payload, type(default)) else default
    except Exception:
        return default


def _new_meeting(conversation_id: str) -> Dict[str, Any]:
    now = _utc_now()
    return {
        "meeting_id": f"mt-{uuid.uuid4().hex[:12]}",
        "conversation_id": conversation_id,
        "title": "",
        "created_at": now,
        "updated_at": now,
        "running": False,
        "current_speaker": "",
        "queue": [],
        "round": 0,
        "invitees": [],
        "draft": None,
        "messages": [],
    }


def _is_running_in_process(meeting_id: str) -> bool:
    with _RUNNING_GUARD:
        return bool(meeting_id) and meeting_id in _RUNNING


def _mark_running(meeting_id: str) -> None:
    with _RUNNING_GUARD:
        _RUNNING.add(meeting_id)


def _clear_running(meeting_id: str) -> None:
    with _RUNNING_GUARD:
        _RUNNING.discard(meeting_id)


def _reconcile_stale(state: Dict[str, Any]) -> bool:
    """Turn a persisted running flag left by a dead process into an error."""
    if not state.get("running"):
        return False
    if _is_running_in_process(str(state.get("meeting_id") or "")):
        return False
    queued = [str(item) for item in list(state.get("queue") or []) if str(item).strip()]
    state["running"] = False
    state["current_speaker"] = ""
    state["queue"] = []
    if queued:
        state.setdefault("messages", []).append(
            {
                "id": f"msg-{uuid.uuid4().hex[:10]}",
                "round": int(state.get("round") or 0),
                "role": "system",
                "text": "上次会议发言在服务中断时停止，请重新发布话题继续。",
                "status": "failed",
                "created_at": _utc_now(),
            }
        )
    state["updated_at"] = _utc_now()
    return True


def _load_active_raw(conversation_id: str) -> Dict[str, Any]:
    path = _active_path(conversation_id)
    legacy = conversation_agent_store._conv_dir(conversation_id) / "meeting" / "active.json"
    payload = _read_json(path if path.exists() else legacy, {})
    migrate = not path.exists() or "messages" in payload
    if not isinstance(payload, dict) or not str(payload.get("meeting_id") or "").strip():
        payload = _new_meeting(conversation_id)
    payload.setdefault("conversation_id", conversation_id)
    payload.setdefault("title", "")
    payload.setdefault("round", 0)
    payload.setdefault("invitees", [])
    payload.setdefault("messages", [])
    payload.setdefault("queue", [])
    payload.setdefault("current_speaker", "")
    payload.setdefault("running", False)
    payload.setdefault("draft", None)
    board = collaboration_paths(conversation_id)["board"]
    if board.is_file() and not payload["messages"]:
        try:
            with board.open(encoding="utf-8") as stream:
                header = json.loads(stream.readline())
                if isinstance(header, dict) and header.get("meeting_id") == payload["meeting_id"]:
                    payload["messages"] = [
                        row for line in stream if line.strip() and isinstance(row := json.loads(line), dict)
                    ]
        except (OSError, ValueError) as exc:
            raise MeetingError("会议聊天板无法读取", status_code=500) from exc
    if migrate:
        _save_active(conversation_id, payload)
    _collect_outbox(conversation_id, payload)
    return payload


def _save_active(conversation_id: str, state: Dict[str, Any]) -> None:
    state["updated_at"] = _utc_now()
    board = collaboration_paths(conversation_id)["board"]
    rows = [{"meeting_id": state["meeting_id"]}, *state["messages"]]
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    if not board.exists() or board.read_text(encoding="utf-8") != text:
        temp = board.with_suffix(".tmp")
        temp.write_text(text, encoding="utf-8")
        temp.replace(board)
    _write_json(_active_path(conversation_id), {key: value for key, value in state.items() if key != "messages"})


def _collect_outbox(conversation_id: str, state: Dict[str, Any]) -> None:
    root = _meeting_dir(conversation_id)
    outbox = root / "outbox"
    pending = sorted(outbox.glob("*/*.json"))
    if not pending:
        return
    agents = {f"agent-{_safe_id(item['agent_slot_id'])}": item for item in selectable_agents(conversation_id)}
    messages = state["messages"]
    known = {item["id"] for item in messages if item.get("id")}
    imported = []
    for path in pending:
        agent = agents.get(path.parent.name)
        if not agent or not path.resolve().is_relative_to(root):
            continue
        try:
            info = path.stat()
        except FileNotFoundError:
            continue
        if info.st_size > 24000:
            continue
        data = _read_json(path, {})
        text = _text(data.get("text"), MAX_AGENT_REPLY_CHARS)
        if not text:
            continue
        slot = agent["agent_slot_id"]
        message_id = f"outbox:{slot}:{path.stem}"
        if message_id in known:
            imported.append((path, info.st_mtime_ns))
            continue
        recipient = _text(data.get("to"))
        attachment = _text(data.get("file"), 500)
        shared = (root / "shared").resolve()
        if attachment:
            target = (shared / attachment).resolve()
            attachment = target.relative_to(shared).as_posix() if target.is_relative_to(shared) and target.is_file() else ""
        messages.append({
            "id": message_id, "round": int(state.get("round") or 0),
            "role": "agent", "agent_slot_id": slot, "speaker_name": agent["display_name"],
            "provider_name": agent["provider_name"], "to": recipient if any(
                item["agent_slot_id"] == recipient for item in agents.values()
            ) else "",
            "reply_to": _text(data.get("reply_to"), 160),
            "file": attachment, "text": text, "status": "done", "created_at": _utc_now(),
        })
        imported.append((path, info.st_mtime_ns))
        known.add(message_id)
    if imported:
        _save_active(conversation_id, state)
        for path, file_time in imported:
            try:
                if path.stat().st_mtime_ns == file_time:
                    path.unlink(missing_ok=True)
            except FileNotFoundError:
                pass


def agent_channel_prompt(conversation_id: str, slot: str) -> str:
    paths = collaboration_paths(conversation_id, slot)
    with _conv_lock(conversation_id):
        state = _load_active_raw(conversation_id)
        _save_participants(conversation_id)
        answered = {
            row.get("reply_to") for row in state["messages"] if row.get("agent_slot_id") == slot
        }
        pending = [row["id"] for row in state["messages"] if row.get("to") == slot and row["id"] not in answered]
    return (
        f"协作频道 · 你的 ID {slot}\n"
        f"聊天板 {paths['board']}\n共享文件 {paths['shared']}\n发件目录 {paths['outbox']}\n"
        f"点名时查参与者 ID：{paths['participants']}\n"
        + (f"待回复消息 ID：{', '.join(pending[-5:])}。按 ID 查阅原消息。" if pending else "")
    ).strip()


def _save_participants(conversation_id: str) -> None:
    path = collaboration_paths(conversation_id)["participants"]
    participants = [
        {"id": row["agent_slot_id"], "name": row["display_name"]}
        for row in selectable_agents(conversation_id)
    ]
    if _read_json(path, []) != participants or not path.exists():
        _write_json(path, participants)


def sync_agent_messages(conversation_id: str) -> None:
    """Collect submitted messages when an execution ends, with or without a UI."""
    with _conv_lock(conversation_id):
        _load_active_raw(conversation_id)


@contextmanager
def collect_during_execution(conversation_id: str):
    stop = threading.Event()

    def collect() -> None:
        try:
            root = _meeting_dir(conversation_id) / "outbox"
            if next(root.glob("*/*.json"), None) is not None:
                sync_agent_messages(conversation_id)
        except (OSError, ValueError):
            logger.warning("Unable to collect meeting messages", exc_info=True)

    def watch_outbox() -> None:
        while not stop.wait(1.5):
            collect()

    worker = threading.Thread(target=watch_outbox, name="chaco-meeting-outbox", daemon=True)
    worker.start()
    try:
        yield
    finally:
        stop.set()
        collect()


def supervisor_channel(conversation_id: str, text: str = "") -> str:
    cid = _conversation_id(conversation_id)
    with _conv_lock(cid):
        state = _load_active_raw(cid)
        if text:
            state["messages"].append({
                "id": f"msg-{uuid.uuid4().hex[:10]}", "round": int(state.get("round") or 0),
                "role": "supervisor", "speaker_name": "主管", "text": _text(text, MAX_TOPIC_CHARS),
                "status": "done", "created_at": _utc_now(),
            })
            _save_active(cid, state)
            return "已向协作频道发言。"
        return "\n".join(
            f"[{row.get('id', '')}] {row.get('speaker_name') or ('用户' if row.get('role') == 'user' else row.get('role'))}："
            f"{_text(row.get('text'), 520)}" + (f"（共享文件 {row['file']}）" if row.get("file") else "")
            for row in state["messages"][-6:]
        ) or "协作频道暂无消息。"


def _load_active(conversation_id: str) -> Dict[str, Any]:
    with _conv_lock(conversation_id):
        state = _load_active_raw(conversation_id)
        if _reconcile_stale(state):
            _save_active(conversation_id, state)
        return state


def _load_records(conversation_id: str) -> List[Dict[str, Any]]:
    path = _records_path(conversation_id)
    legacy = conversation_agent_store._conv_dir(conversation_id) / "meeting" / "records.json"
    payload = _read_json(path if path.exists() else legacy, [])
    return [item for item in payload if isinstance(item, dict)]


def _save_records(conversation_id: str, records: List[Dict[str, Any]]) -> None:
    _write_json(_records_path(conversation_id), records[:MAX_RECORDS])


def _record_summary(record: Dict[str, Any]) -> Dict[str, Any]:
    messages = [item for item in list(record.get("messages") or []) if isinstance(item, dict)]
    return {
        "record_id": record.get("record_id") or record.get("meeting_id") or "",
        "title": record.get("title") or "会议记录",
        "created_at": record.get("created_at") or "",
        "archived_at": record.get("archived_at") or "",
        "round": int(record.get("round") or 0),
        "message_count": len(messages),
        "invitees": [
            {
                "agent_slot_id": item.get("agent_slot_id") or "",
                "display_name": item.get("display_name") or "",
                "provider_name": item.get("provider_name") or "",
            }
            for item in list(record.get("invitees") or [])
            if isinstance(item, dict)
        ],
    }


def _meeting_title(state: Dict[str, Any]) -> str:
    title = _text(state.get("title"))
    if title:
        return title[:80]
    for message in list(state.get("messages") or []):
        if isinstance(message, dict) and message.get("role") == "user":
            first = " ".join(_text(message.get("text")).split())[:40]
            if first:
                return first
    return "会议群聊"


def _public_state(state: Dict[str, Any]) -> Dict[str, Any]:
    payload = copy.deepcopy(state)
    payload["title"] = _meeting_title(state)
    return payload


# ---------------------------------------------------------------------------
# Participants
# ---------------------------------------------------------------------------

def selectable_agents(conversation_id: str) -> List[Dict[str, Any]]:
    """CLI agents assigned to this conversation."""
    cid = _conversation_id(conversation_id)
    agents = conversation_agent_store.list_scheduled_agents(cid)
    out: List[Dict[str, Any]] = []
    for agent in agents:
        if not isinstance(agent, dict):
            continue
        slot = _text(agent.get("agent_slot_id"))
        if not slot:
            continue
        if _text(agent.get("kind")).lower() != "cli":
            continue
        out.append(
            {
                "agent_slot_id": slot,
                "display_name": _text(agent.get("display_name")) or slot,
                "provider_name": normalize_provider_id(agent.get("provider_name")),
                "status": _text(agent.get("status")) or "idle",
                "last_task_title": _text(agent.get("last_task_title")),
                "last_turn_input": _text(agent.get("last_turn_input")),
                "last_task_id": _text(agent.get("last_task_id")),
                "last_package_id": _text(agent.get("last_package_id")),
                "native_bound": bool(agent.get("native_bound")),
                "message_count": int(agent.get("message_count") or 0),
            }
        )
    return out


def _package_title_map(conversation_id: str) -> Dict[str, str]:
    try:
        packages = conversation_agent_store.list_task_packages(conversation_id, limit=80)
    except Exception:
        packages = []
    result: Dict[str, str] = {}
    for item in packages:
        if not isinstance(item, dict):
            continue
        pid = _text(item.get("package_id"))
        if pid:
            result[pid] = _text(item.get("title")) or pid
    return result


def _agent_roster(conversation_id: str) -> List[Dict[str, Any]]:
    agents = selectable_agents(conversation_id)
    titles = _package_title_map(conversation_id)
    for agent in agents:
        pid = agent.get("last_package_id") or ""
        agent["last_package_title"] = titles.get(pid, pid)
    return agents


# ---------------------------------------------------------------------------
# Supervisor draft
# ---------------------------------------------------------------------------

def _recent_conversation_context(conversation_id: str, limit: int = 12) -> str:
    try:
        from server.app.core_tool.core.main_manager.history_manager import history_manager

        records = history_manager.get_conversation_records(conversation_id, limit=limit)
    except Exception:
        records = []
    lines: List[str] = []
    for record in records:
        if not isinstance(record, dict):
            continue
        user_input = _text(record.get("user_input"), 600)
        assistant = _text(record.get("assistant_response"), 600)
        if user_input:
            lines.append(f"用户：{user_input}")
        if assistant:
            lines.append(f"助手：{assistant}")
    return "\n".join(lines)[-7000:]


def _recent_meeting_context(state: Dict[str, Any], limit: int = 8) -> str:
    lines: List[str] = []
    for message in list(state.get("messages") or [])[-limit:]:
        if not isinstance(message, dict):
            continue
        role = _text(message.get("role"))
        text = _text(message.get("text"), 500)
        if not text:
            continue
        if role == "user":
            lines.append(f"用户：{text}")
        elif role in {"agent", "supervisor"}:
            lines.append(f"{_text(message.get('speaker_name')) or '智能体'}：{text}")
    return "\n".join(lines)[-4000:]


def _parse_json_object(value: Any) -> Dict[str, Any]:
    if isinstance(value, dict):
        return value
    text = _text(value)
    if not text:
        return {}
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return {}
    try:
        parsed = json.loads(text[start : end + 1])
    except Exception:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _supervisor_prompt(
    *,
    topic: str,
    context_text: str,
    meeting_text: str,
    roster: List[Dict[str, Any]],
) -> str:
    candidates = [
        {
            "agent_slot_id": item["agent_slot_id"],
            "name": item["display_name"],
            "provider": item["provider_name"],
            "status": item["status"],
            "last_task": item["last_task_title"] or item["last_turn_input"],
            "last_package": item["last_package_title"],
        }
        for item in roster
    ]
    return "\n".join(
        [
            "你是当前 Chaco 会话的主管。用户想发起一次“会议群聊”，请你起草这次会议，并自动选择相关的已有智能体。",
            "会议只做问询与交流，不执行任务、不写代码、不改文件。你只负责起草会议，不需要代表任何 CLI 发言。",
            "",
            "请基于用户话题、当前会话最近对话和候选智能体名单，判断邀请哪些智能体、按什么顺序发言最合适。",
            "只能从候选名单的 agent_slot_id 中选择 1-6 个，不能编造；按建议的发言先后顺序排列。",
            "给每个人写一句简短的邀请理由。",
            "",
            "只返回一个 JSON 对象，不要 Markdown、不要代码块、不要额外说明：",
            '{"title":"会议标题(40字内)","background":"会议背景/讨论目标(300字内)","agenda":"本轮希望他们讨论的具体议程(500字内)","invitees":[{"agent_slot_id":"候选里的id","reason":"邀请理由"}]}',
            "",
            f"用户要讨论的话题：{topic}",
            "",
            "当前会话最近对话（可能为空）：",
            context_text or "（无）",
            "",
            "本会议已有的历史发言（如果之前已经聊过）：",
            meeting_text or "（无）",
            "",
            "候选智能体：",
            json.dumps(candidates, ensure_ascii=False),
        ]
    )


def create_supervisor_draft(conversation_id: str, topic: str) -> Dict[str, Any]:
    cid = _conversation_id(conversation_id)
    topic_text = _text(topic, MAX_TOPIC_CHARS)
    if not topic_text:
        raise MeetingError("请先输入要讨论的话题")
    state = _load_active(cid)
    if state.get("running"):
        raise MeetingError("会议正在发言中，请等本轮结束再起草", status_code=409)
    roster = _agent_roster(cid)
    if not roster:
        raise MeetingError("本会话还没有有历史的智能体，无法邀请开会")

    prompt = _supervisor_prompt(
        topic=topic_text,
        context_text=_recent_conversation_context(cid),
        meeting_text=_recent_meeting_context(state),
        roster=roster,
    )
    try:
        from server.app.core_tool.core.chat_llm import Chat_llm_json

        raw = Chat_llm_json(
            message=json.dumps({"topic": topic_text}, ensure_ascii=False),
            prompt=prompt,
            flag=0,
        )
    except Exception as exc:
        raise MeetingError(f"主管起草会议失败：{exc}", status_code=502)
    parsed = _parse_json_object(raw)
    if not parsed:
        raise MeetingError("主管没有返回可用的会议草稿，请稍后再试", status_code=502)

    roster_by_slot = {item["agent_slot_id"]: item for item in roster}
    invitees: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for entry in list(parsed.get("invitees") or []):
        if isinstance(entry, dict):
            slot = _text(entry.get("agent_slot_id"))
            reason = _text(entry.get("reason"), 240)
        else:
            slot = _text(entry)
            reason = ""
        if not slot or slot in seen or slot not in roster_by_slot:
            continue
        seen.add(slot)
        agent = roster_by_slot[slot]
        invitees.append(
            {
                "agent_slot_id": slot,
                "display_name": agent["display_name"],
                "provider_name": agent["provider_name"],
                "reason": reason,
            }
        )
        if len(invitees) >= MAX_INVITEES:
            break
    if not invitees:
        raise MeetingError("主管没有选出有效的受邀智能体，请换个说法再试", status_code=502)

    now = _utc_now()
    draft = {
        "draft_id": f"md-{uuid.uuid4().hex[:10]}",
        "title": _text(parsed.get("title"), 80) or _text(topic_text.splitlines()[0], 40) or "会议群聊",
        "background": _text(parsed.get("background"), MAX_DRAFT_CHARS),
        "agenda": _text(parsed.get("agenda"), MAX_DRAFT_CHARS),
        "invitees": invitees,
        "created_at": now,
        "source": "supervisor",
    }
    with _conv_lock(cid):
        state = _load_active_raw(cid)
        if state.get("running"):
            raise MeetingError("会议正在发言中，请等本轮结束再起草", status_code=409)
        _reconcile_stale(state)
        state["draft"] = draft
        _save_active(cid, state)
    return draft


# ---------------------------------------------------------------------------
# Running a round
# ---------------------------------------------------------------------------

def _provider_configs() -> Dict[str, Dict[str, Any]]:
    try:
        config = DelegateAgentConfigStore().load()
    except Exception:
        return {}
    raw = config.get("providers") if isinstance(config.get("providers"), dict) else {}
    out: Dict[str, Dict[str, Any]] = {}
    for name, value in raw.items():
        if isinstance(value, dict):
            out[normalize_provider_id(name)] = dict(value)
            out[str(name)] = dict(value)
    return out


def _truncate_mid(text: str, limit: int) -> str:
    value = str(text or "")
    if len(value) <= limit:
        return value
    return value[: max(1, limit - 12)].rstrip() + "…（截断）"


def _transcript_for_prompt(
    messages: List[Dict[str, Any]],
    *,
    round_no: int,
    current_index: int,
) -> str:
    """Latest user round + earlier context, labelling other agents clearly."""
    earlier = [m for m in messages if int(m.get("round") or 0) < round_no]
    current_round = [m for m in messages if int(m.get("round") or 0) == round_no]
    # For the current round keep every prior speaker (required for the chain).
    prior_current = [
        m
        for m in current_round
        if m.get("role") == "user"
        or (
            m.get("role") == "agent"
            and int(m.get("speaker_index") if m.get("speaker_index") is not None else -1) < current_index
        )
    ]
    selected = earlier[-4:] + [m for m in prior_current if m.get("role") != "user"]
    lines: List[str] = []
    for message in selected:
        role = _text(message.get("role"))
        if role == "user":
            header = "【用户】"
            text = _text(message.get("text"), 600)
            if text:
                lines.append(f"{header}{text}")
        elif role in {"agent", "supervisor"}:
            name = _text(message.get("speaker_name")) or _text(message.get("provider_name")) or "其他智能体"
            if message.get("status") == "failed":
                body = f"（发言失败：{_text(message.get('error') or message.get('text')) or '无回复'}）"
            else:
                body = _text(message.get("text"), 650)
            file_ref = _text(message.get("file"))
            lines.append(f"【{name}】{body}" + (f"（共享文件 {file_ref}）" if file_ref else ""))
        elif role == "system":
            lines.append(f"【系统】{_text(message.get('text'), 500)}")
    return "\n".join(lines)[-6000:]


def _speaker_prompt(
    *,
    entry: Dict[str, Any],
    topic: str,
    draft_context: Dict[str, Any],
    transcript: str,
) -> str:
    name = entry.get("display_name") or entry.get("agent_slot_id") or "智能体"
    provider = entry.get("provider_name") or ""
    lines = [
        f"你是 Chaco 会议群聊中的受邀智能体「{name}」（{provider or 'CLI'}）。",
        "回应本条问题，简短说明结论、依据或需要谁协助。频道内容用于沟通，正式工作按任务授权推进。",
    ]
    if draft_context.get("title"):
        lines.append(f"会议标题：{_text(draft_context.get('title'), 80)}")
    if draft_context.get("background"):
        lines.append(f"会议背景：{_text(draft_context.get('background'), 1400)}")
    if draft_context.get("agenda"):
        lines.append(f"会议议程：{_text(draft_context.get('agenda'), 1400)}")
    lines.extend(
        [
            "相关发言：",
            transcript or "（此前没有发言）",
            "",
            f"当前用户话题：{topic}",
        ]
    )
    return "\n".join(lines)


def _invoke_meeting_agent(
    *,
    conversation_id: str,
    meeting_id: str,
    round_no: int,
    speaker_index: int,
    entry: Dict[str, Any],
    prompt: str,
) -> Dict[str, Any]:
    slot = _text(entry.get("agent_slot_id"))
    provider = normalize_provider_id(entry.get("provider_name"))
    provider_configs = _provider_configs()
    raw_cfg = provider_configs.get(provider) or provider_configs.get(entry.get("provider_name") or "") or {}
    config = _consultation_config(provider, raw_cfg, ephemeral=True)
    call_root = (
        _meeting_dir(conversation_id)
        / "assets"
        / meeting_id
        / f"r{round_no}-{speaker_index}-{_text(slot).replace('.', '_').replace('/', '_')}-{uuid.uuid4().hex[:6]}"
    )
    thread_dir = call_root / "thread"
    paths = collaboration_paths(conversation_id)
    assets_dir = paths["shared"]
    try:
        thread_dir.mkdir(parents=True, exist_ok=True)
        assets_dir.mkdir(parents=True, exist_ok=True)
        template_vars = config.get("templateVars") if isinstance(config.get("templateVars"), dict) else {}
        config["templateVars"] = {
            **template_vars,
            "THREAD_DIR": str(thread_dir),
            "WORKSPACE_DIR": str(assets_dir),
            "NATIVE_SESSION_FILE": str(thread_dir / "native_session.json"),
        }
        strategy = resolve_provider_session_strategy(provider, config)
        session_state = {
            "workspace_dir": str(assets_dir),
            "thread_dir": str(thread_dir),
            "native_session_id": "",
            "thread_id": f"meeting-{meeting_id}",
            "conversation_id": conversation_id,
            "agent_slot_id": slot,
            "strategy": strategy,
            "provider_workdir": str(assets_dir) if provider == "deepseek_harness" else "",
        }
        resolved, raw = run_local_external(
            target=provider,
            prompt=f"{prompt}\n需要时读取共享文件：{assets_dir}",
            providers={provider: config},
            session_state=session_state,
        )
        raw = dict(raw or {})
        opinion = _normalize_opinion(resolved or provider, raw)
        content = _text(opinion.get("content") or raw.get("message"), MAX_AGENT_REPLY_CHARS)
        success = bool(opinion.get("success")) and bool(content)
        # Some CLIs exit 0 with a login prompt as their "answer".  Do not show
        # that as an idea from the agent; treat it as a failed turn instead.
        lowered = content.lower()
        auth_failure = (
            "not logged in" in lowered
            or "please run /login" in lowered
            or "请先登录" in content
        )
        if auth_failure:
            success = False
        if not success:
            content = content or _text(raw.get("message")) or "调用失败，没有返回内容。"
        return {
            "success": success,
            "text": content[:MAX_AGENT_REPLY_CHARS],
            "error": "" if success else content[:400],
        }
    except Exception as exc:
        return {"success": False, "text": "", "error": _text(exc, 500) or "调用失败"}
    finally:
        shutil.rmtree(call_root, ignore_errors=True)


def _run_round_thread(
    *,
    conversation_id: str,
    meeting_id: str,
    round_no: int,
    entries: List[Dict[str, Any]],
    topic: str,
    draft_context: Dict[str, Any],
) -> None:
    slots = [entry["agent_slot_id"] for entry in entries]
    try:
        for index, entry in enumerate(entries):
            slot = entry["agent_slot_id"]
            with _conv_lock(conversation_id):
                state = _load_active_raw(conversation_id)
                if state.get("meeting_id") != meeting_id:
                    return
                state["current_speaker"] = slot
                state["queue"] = slots[index:]
                _save_active(conversation_id, state)
                messages_so_far = list(state.get("messages") or [])
            # messages_so_far includes the new user message and replies saved so far.
            transcript = _transcript_for_prompt(
                messages_so_far, round_no=round_no, current_index=index
            )
            prompt = _speaker_prompt(
                entry=entry,
                topic=topic,
                draft_context=draft_context,
                transcript=transcript,
            )
            result = _invoke_meeting_agent(
                conversation_id=conversation_id,
                meeting_id=meeting_id,
                round_no=round_no,
                speaker_index=index,
                entry=entry,
                prompt=prompt,
            )
            now = _utc_now()
            message = {
                "id": f"msg-{uuid.uuid4().hex[:10]}",
                "round": round_no,
                "role": "agent",
                "agent_slot_id": slot,
                "speaker_name": entry.get("display_name") or slot,
                "provider_name": entry.get("provider_name") or "",
                "speaker_index": index,
                "text": result.get("text") or result.get("error") or "",
                "status": "done" if result.get("success") else "failed",
                "error": result.get("error") or "",
                "created_at": now,
            }
            with _conv_lock(conversation_id):
                state = _load_active_raw(conversation_id)
                if state.get("meeting_id") != meeting_id:
                    return
                state.setdefault("messages", []).append(message)
                state["queue"] = slots[index + 1 :]
                state["current_speaker"] = slots[index + 1] if index + 1 < len(slots) else ""
                _save_active(conversation_id, state)
    except Exception as exc:
        with _conv_lock(conversation_id):
            state = _load_active_raw(conversation_id)
            if state.get("meeting_id") == meeting_id:
                state.setdefault("messages", []).append(
                    {
                        "id": f"msg-{uuid.uuid4().hex[:10]}",
                        "round": round_no,
                        "role": "system",
                        "text": f"会议发言中断：{_text(exc, 300) or '未知错误'}",
                        "status": "failed",
                        "created_at": _utc_now(),
                    }
                )
                _save_active(conversation_id, state)
    finally:
        with _conv_lock(conversation_id):
            state = _load_active_raw(conversation_id)
            if state.get("meeting_id") == meeting_id:
                state["running"] = False
                state["current_speaker"] = ""
                state["queue"] = []
                _save_active(conversation_id, state)
        _clear_running(meeting_id)


def run_meeting(
    conversation_id: str,
    topic: str,
    agent_slot_ids: List[Any],
    *,
    use_draft: bool = False,
) -> Dict[str, Any]:
    cid = _conversation_id(conversation_id)
    topic_text = _text(topic, MAX_TOPIC_CHARS)
    if not topic_text:
        raise MeetingError("请先输入要讨论的话题")
    wanted: List[str] = []
    for raw_slot in list(agent_slot_ids or []):
        slot = _text(raw_slot)
        if slot and slot not in wanted:
            wanted.append(slot)
    if not wanted:
        with _conv_lock(cid):
            state = _load_active_raw(cid)
            state["messages"].append({
                "id": f"msg-{uuid.uuid4().hex[:10]}", "round": int(state.get("round") or 0),
                "role": "user", "text": topic_text, "status": "done", "created_at": _utc_now(),
            })
            _save_active(cid, state)
        return _public_state(state)
    if len(wanted) > MAX_INVITEES:
        raise MeetingError(f"一次会议最多邀请 {MAX_INVITEES} 个智能体")

    roster = _agent_roster(cid)
    roster_by_slot = {item["agent_slot_id"]: item for item in roster}
    missing = [slot for slot in wanted if slot not in roster_by_slot]
    if missing:
        raise MeetingError("所选智能体不在本会话的可邀请名单中，请刷新后重试")
    entries = [dict(roster_by_slot[slot]) for slot in wanted]

    with _conv_lock(cid):
        state = _load_active_raw(cid)
        _reconcile_stale(state)
        if state.get("running"):
            raise MeetingError("会议正在发言中，请等本轮结束", status_code=409)
        draft = state.get("draft") if isinstance(state.get("draft"), dict) else None
        draft_context: Dict[str, Any] = {}
        title = ""
        if use_draft and draft is not None:
            draft_context = {
                "title": _text(draft.get("title"), 80),
                "background": _text(draft.get("background"), MAX_DRAFT_CHARS),
                "agenda": _text(draft.get("agenda"), MAX_DRAFT_CHARS),
            }
            title = draft_context.get("title") or ""
        round_no = int(state.get("round") or 0) + 1
        now = _utc_now()
        user_message = {
            "id": f"msg-{uuid.uuid4().hex[:10]}",
            "round": round_no,
            "role": "user",
            "text": topic_text,
            "status": "done",
            "title": title,
            "background": draft_context.get("background") or "",
            "agenda": draft_context.get("agenda") or "",
            "created_at": now,
        }
        if not state.get("title"):
            state["title"] = title or _text(topic_text.splitlines()[0], 40) or "会议群聊"
        state.setdefault("messages", []).append(user_message)
        state["round"] = round_no
        state["invitees"] = [
            {
                "agent_slot_id": item["agent_slot_id"],
                "display_name": item["display_name"],
                "provider_name": item["provider_name"],
                "order": index,
            }
            for index, item in enumerate(entries)
        ]
        state["draft"] = None
        state["running"] = True
        state["current_speaker"] = wanted[0]
        state["queue"] = list(wanted)
        meeting_id = str(state.get("meeting_id") or "")
        _save_active(cid, state)
        _mark_running(meeting_id)

    thread = threading.Thread(
        target=_run_round_thread,
        kwargs={
            "conversation_id": cid,
            "meeting_id": meeting_id,
            "round_no": round_no,
            "entries": entries,
            "topic": topic_text,
            "draft_context": draft_context,
        },
        name=f"chaco-meeting-{meeting_id}",
        daemon=True,
    )
    thread.start()
    return get_meeting_state(cid)["meeting"]


def get_meeting_state(conversation_id: str) -> Dict[str, Any]:
    cid = _conversation_id(conversation_id)
    state = _load_active(cid)
    records = [_record_summary(item) for item in _load_records(cid)]
    agents = _agent_roster(cid)
    return {"meeting": _public_state(state), "records": records, "agents": agents}


# ---------------------------------------------------------------------------
# Records (new meeting archives the previous one; restore brings it back)
# ---------------------------------------------------------------------------

def _archive_active_locked(conversation_id: str, state: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    messages = [item for item in list(state.get("messages") or []) if isinstance(item, dict)]
    if not messages:
        return None
    now = _utc_now()
    record = {
        "record_id": f"mr-{uuid.uuid4().hex[:10]}",
        "meeting_id": state.get("meeting_id") or "",
        "title": _meeting_title(state),
        "created_at": state.get("created_at") or now,
        "archived_at": now,
        "round": int(state.get("round") or 0),
        "invitees": copy.deepcopy(list(state.get("invitees") or [])),
        "messages": copy.deepcopy(messages),
    }
    records = _load_records(conversation_id)
    records.insert(0, record)
    _save_records(conversation_id, records)
    return record


def start_new_meeting(conversation_id: str) -> Dict[str, Any]:
    cid = _conversation_id(conversation_id)
    with _conv_lock(cid):
        state = _load_active_raw(cid)
        _reconcile_stale(state)
        if state.get("running"):
            raise MeetingError("会议正在发言中，请等本轮结束", status_code=409)
        _archive_active_locked(cid, state)
        fresh = _new_meeting(cid)
        _save_active(cid, fresh)
    return get_meeting_state(cid)


def list_records(conversation_id: str) -> List[Dict[str, Any]]:
    cid = _conversation_id(conversation_id)
    return [_record_summary(item) for item in _load_records(cid)]


def get_record(conversation_id: str, record_id: str) -> Dict[str, Any]:
    cid = _conversation_id(conversation_id)
    rid = _text(record_id)
    for item in _load_records(cid):
        if _text(item.get("record_id")) == rid:
            return copy.deepcopy(item)
    raise MeetingError("找不到这条会议记录", status_code=404)


def restore_record(conversation_id: str, record_id: str) -> Dict[str, Any]:
    cid = _conversation_id(conversation_id)
    rid = _text(record_id)
    with _conv_lock(cid):
        state = _load_active_raw(cid)
        _reconcile_stale(state)
        if state.get("running"):
            raise MeetingError("会议正在发言中，请等本轮结束", status_code=409)
        records = _load_records(cid)
        target_index = next(
            (idx for idx, item in enumerate(records) if _text(item.get("record_id")) == rid),
            -1,
        )
        if target_index < 0:
            raise MeetingError("找不到这条会议记录", status_code=404)
        record = records[target_index]
        _archive_active_locked(conversation_id=cid, state=state)
        records = _load_records(cid)
        # The restore removed one old record but may have inserted the active
        # meeting at index 0; drop the restored record by id again.
        records = [item for item in records if _text(item.get("record_id")) != rid]
        _save_records(cid, records)
        now = _utc_now()
        restored = _new_meeting(cid)
        restored.update(
            {
                "title": _text(record.get("title"), 80) or "会议群聊",
                "created_at": record.get("created_at") or now,
                "round": int(record.get("round") or 0),
                "invitees": copy.deepcopy(list(record.get("invitees") or [])),
                "messages": copy.deepcopy(list(record.get("messages") or [])),
                "restored_from": rid,
                "updated_at": now,
            }
        )
        _save_active(cid, restored)
    return get_meeting_state(cid)
