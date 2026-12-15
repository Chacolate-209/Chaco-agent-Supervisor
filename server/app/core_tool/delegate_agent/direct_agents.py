"""User-created CLI agents.

A user-created agent is just an ``AgentThread`` bound to the conversation
workspace; it runs in a foreground native TUI and is not a task package.  The
thread can later be reused by the scheduler like any other idle CLI instance.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from .agent_threads import conversation_agent_store
from .providers import normalize_provider_id


def is_direct_agent_slot(slot: Any) -> bool:
    text = str(slot or "")
    return text.startswith("cli.") and ".u" in text


def direct_agent_has_history(agent: Dict[str, Any]) -> bool:
    """Whether a direct (user-opened) CLI session has anything worth keeping.

    An opened-but-empty terminal is only a transient shell; it must not show up
    as a session, count toward the three-instance limit, or survive a switch.
    """
    if not isinstance(agent, dict):
        return False
    if agent.get("native_bound") or str(agent.get("native_session_id") or "").strip():
        return True
    try:
        if int(agent.get("message_count") or 0) > 0:
            return True
    except (TypeError, ValueError):
        pass
    for key in ("last_turn_id", "last_package_id", "last_task_id", "last_turn_input", "last_task_title"):
        if str(agent.get(key) or "").strip():
            return True
    return False


def list_direct_agents(conversation_id: str) -> List[Dict[str, Any]]:
    return [
        agent
        for agent in conversation_agent_store.list_scheduled_agents(conversation_id)
        if is_direct_agent_slot(agent.get("agent_slot_id"))
        and direct_agent_has_history(agent)
    ]


def create_direct_agent(conversation_id: str, provider: str, display_name: str = "") -> Dict[str, Any]:
    provider_name = normalize_provider_id(provider or "claude")
    existing = [
        agent
        for agent in conversation_agent_store.list_scheduled_agents(conversation_id)
        if str(agent.get("agent_slot_id") or "").startswith(f"cli.{provider_name}.u")
    ]
    # Drop empty leftover slots (opened, never typed into) so they neither
    # occupy the three-session budget nor linger in the rail.  A live terminal
    # for one of them is left alone.
    try:
        from .interactive_terminal import interactive_terminal_manager
    except Exception:
        interactive_terminal_manager = None
    live = [
        agent
        for agent in existing
        if interactive_terminal_manager is not None
        and interactive_terminal_manager.is_interactive(
            conversation_id, str(agent.get("agent_slot_id") or "")
        )
    ]
    for agent in list(existing):
        slot_id = str(agent.get("agent_slot_id") or "")
        if direct_agent_has_history(agent) or any(
            str(item.get("agent_slot_id") or "") == slot_id for item in live
        ):
            continue
        conversation_agent_store.delete_thread(conversation_id, slot_id)
        existing = [item for item in existing if str(item.get("agent_slot_id") or "") != slot_id]
    if len(existing) >= 3:
        raise ValueError("本会话该类型智能体最多 3 个，请先删除一个旧会话")
    slot = f"cli.{provider_name}.u{uuid.uuid4().hex[:6]}"
    thread, _ = conversation_agent_store.get_or_create_thread(
        conversation_id=conversation_id,
        agent_slot_id=slot,
        kind="cli",
        provider_name=provider_name,
        display_name=display_name or provider_name,
    )
    workspace = str(
        conversation_agent_store.ensure_conversation_workspace(conversation_id).get("workspace_dir")
        or ""
    ).strip()
    if workspace:
        conversation_agent_store.update_workspace_dir(conversation_id, slot, workspace)
        thread = conversation_agent_store.get_thread(conversation_id, slot) or thread
    conversation_agent_store.update_thread_status(conversation_id, slot, "idle")
    return thread


def _workspace_files(workspace: Path, since_iso: str) -> list[str]:
    from datetime import datetime

    try:
        since = datetime.fromisoformat(str(since_iso).replace("Z", "+00:00")).timestamp()
    except Exception:
        since = 0
    files: list[str] = []
    for path in workspace.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(workspace).as_posix()
        if rel.startswith(".chaco/") or rel.startswith("_tasks/"):
            continue
        try:
            if path.stat().st_mtime < since - 2:
                continue
        except OSError:
            continue
        files.append(rel)
    return sorted(files)[:200]


def _session_summary(conversation_id: str, slot: str) -> str:
    from server.app.core_tool.delegate_agent.agent_threads import conversation_agent_store as _store
    from server.app.core_tool.delegate_agent.history import fetch_native_history
    from server.app.core_tool.delegate_agent.native_session import read_self_reported_session

    thread = _store.get_thread(conversation_id, slot) or {}
    provider = str(thread.get("provider_name") or "")
    thread_dir = _store.agent_dir(conversation_id, slot)
    reported = read_self_reported_session(thread_dir=thread_dir)
    if reported.get("native_session_id"):
        try:
            _store.update_native_session_id(
                conversation_id,
                slot,
                str(reported["native_session_id"]),
                source=str(reported.get("source") or "cli_self_report"),
            )
            thread = _store.get_thread(conversation_id, slot) or thread
        except Exception:
            pass
    native_id = str(thread.get("native_session_id") or "").strip()
    if not native_id:
        return ""
    try:
        payload = fetch_native_history(provider=provider, session_id=native_id, limit=40)
    except Exception:
        return ""
    rows = []
    for item in list(payload.get("messages") or [])[-10:]:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role") or "").lower()
        if role not in {"user", "assistant"}:
            continue
        text = " ".join(str(item.get("text") or item.get("content") or "").split())
        if text:
            rows.append(f"{'用户' if role == 'user' else 'CLI'}：{text[:220]}")
    return "\n".join(rows)[-1200:]


def ensure_user_session_package(conversation_id: str, slot: str) -> str:
    """Create a draft package only when the conversation has no package yet."""
    from server.app.core_tool.delegate_agent.agent_threads import conversation_agent_store as _store
    from server.app.core_tool.delegate_agent.task_packages import stable_task_package_store

    workspace = Path(str(_store.ensure_conversation_workspace(conversation_id).get("workspace_dir") or "")).resolve()
    packages = stable_task_package_store.list_packages(workspace, conversation_id=conversation_id)
    if packages:
        return str(packages[0].get("package_id") or "")
    thread = _store.get_thread(conversation_id, slot) or {}
    title = f"{str(thread.get('provider_name') or 'CLI')} 会话 {datetime.now().strftime('%m-%d %H:%M')}"
    draft = stable_task_package_store.create_draft_package(
        workspace_dir=workspace,
        conversation_id=conversation_id,
        title=title,
        origin="user_direct",
    )
    return str(draft.get("package_id") or "")


def finalize_user_session(conversation_id: str, slot: str, package_id: str) -> None:
    """Append what the TUI session actually did as a turn and clear draft."""
    from server.app.core_tool.delegate_agent.agent_threads import conversation_agent_store as _store
    from server.app.core_tool.delegate_agent.task_packages import stable_task_package_store

    pid = str(package_id or "").strip()
    if not pid:
        return
    workspace = Path(str(_store.ensure_conversation_workspace(conversation_id).get("workspace_dir") or "")).resolve()
    disk = stable_task_package_store.load_package(workspace, pid)
    if not disk:
        return
    if str(disk.get("runtime_status") or "").strip().lower() in {"running", "queued", "starting"}:
        return
    since = str(disk.get("created_at") or disk.get("updated_at") or "")
    summary = _session_summary(conversation_id, slot).strip()
    if not summary:
        summary = "用户使用 CLI 会话，没有可读取的对话内容。"
    files = _workspace_files(workspace, since)
    turn = stable_task_package_store.open_turn(
        workspace_dir=workspace,
        query=summary,
        contract={},
        conversation_id=conversation_id,
        package_id=pid,
    )
    stable_task_package_store.finalize_turn(
        package_dir=turn["task_dir"],
        turn_id=turn["turn_id"],
        status="completed",
        result_payload={"message": summary, "source": "user_tui_session"},
        files=files,
    )
    package_path = Path(turn["task_dir"]) / "package.json"
    try:
        metadata = json.loads(package_path.read_text(encoding="utf-8"))
        first = summary.splitlines()[0].strip() if summary else ""
        if first.startswith("用户："):
            first = first[3:].strip()
        if first:
            title = first[:40]
            metadata["title"] = title
            metadata["goal"] = first[:240]
            contract = metadata.get("contract") if isinstance(metadata.get("contract"), dict) else {}
            contract["title"] = title
            contract["user_goal"] = first[:240]
            metadata["contract"] = contract
            try:
                from server.app.core_tool.delegate_agent.task_packages import render_task_markdown

                (Path(turn["task_dir"]) / "TASK.md").write_text(
                    render_task_markdown(pid, contract),
                    encoding="utf-8",
                )
            except Exception:
                pass
        metadata["draft"] = False
        metadata["origin"] = "user_direct"
        metadata["updated_at"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        package_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            _store.update_thread_metadata(
                conversation_id,
                slot,
                last_package_id=pid,
                last_turn_id=str(turn.get("turn_id") or ""),
                last_turn_input=(first[:240] if first else ""),
                last_task_title=(title[:120] if first else str(metadata.get("title") or "")[:120]),
            )
        except Exception:
            pass
    except Exception:
        pass
