"""Conversation-scoped agent threads + task package index.

Product rule:
  (conversation_id, agent_slot_id) -> exactly one AgentThread instance
  one provider may own multiple agent_slot_id values in the same conversation
  each delegate run -> one TaskPackageRecord
  task package content is for the scheduled agent to read
"""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from server.app.core_tool.core.global_params import DATA_PATH
from server.app.core_tool.core.chaco_workspace import tasks_root as conversation_tasks_root
from .providers import LOCAL_CLI_PROVIDERS, normalize_provider_id, provider_label


MAX_CONCURRENT_CLI_PER_PROVIDER = 3
RECENT_PACKAGE_WINDOW = 8
RECENT_PACKAGE_LIMIT = 5


class CliProviderConcurrencyLimitError(RuntimeError):
    """Raised before launch when one supervisor chat exhausts a CLI lane."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _thread_package_seq(thread: Dict[str, Any], package_id: str) -> int:
    wanted = str(package_id or "").strip()
    if not wanted:
        return 0
    for item in thread.get("recent_packages") or []:
        if not isinstance(item, dict):
            continue
        if str(item.get("package_id") or "").strip() == wanted:
            return int(item.get("seq") or 0)
    return 0


def _remember_thread_package(thread: Dict[str, Any], package_id: str, turn_id: str) -> None:
    """Record one package execution within the recent window, keeping five packages."""
    wanted = str(package_id or "").strip()
    if not wanted:
        return
    sequence = int(thread.get("package_execution_seq") or 0) + 1
    entries: List[Dict[str, Any]] = [
        dict(item)
        for item in (thread.get("recent_packages") or [])
        if isinstance(item, dict)
        and str(item.get("package_id") or "").strip() != wanted
        and int(item.get("seq") or 0) > 0
    ]
    entries.append(
        {
            "package_id": wanted,
            "turn_id": str(turn_id or "").strip(),
            "seq": sequence,
            "executed_at": _utc_now(),
        }
    )
    # Keep packages from the last eight executions, then still cap the stored
    # package list at five unique packages.
    cutoff = sequence - RECENT_PACKAGE_WINDOW
    entries = [item for item in entries if int(item.get("seq") or 0) > cutoff]
    entries.sort(key=lambda item: int(item.get("seq") or 0), reverse=True)
    thread["recent_packages"] = entries[:RECENT_PACKAGE_LIMIT]
    thread["package_execution_seq"] = sequence


def _safe_id(value: str) -> str:
    text = str(value or "").strip()
    text = re.sub(r"[^\w.\-]+", "_", text)
    return text[:120] or "unknown"


def _workspace_snapshot(path_text: str) -> Dict[str, Dict[str, int]]:
    raw_path = str(path_text or "").strip()
    if not raw_path:
        return {}
    root = Path(raw_path).expanduser()
    if not root.is_dir():
        return {}
    root = root.resolve()
    rows: Dict[str, Dict[str, int]] = {}
    for path in root.rglob("*"):
        try:
            if not path.is_file() or path.is_symlink():
                continue
            rel = path.resolve().relative_to(root).as_posix()
            if any(part.startswith(".") for part in Path(rel).parts):
                continue
            stat = path.stat()
            rows[rel] = {"size": int(stat.st_size), "mtime_ns": int(stat.st_mtime_ns)}
        except (OSError, ValueError):
            continue
    return rows


def normalize_agent_slot(
    *,
    executor: str = "",
    target: str = "",
    kind: str = "",
) -> Tuple[str, str, str]:
    """Return (agent_slot_id, kind, provider_name)."""
    exec_k = str(executor or "").strip().lower()
    tgt = str(target or "").strip().lower()
    if exec_k == "toolkit" or tgt == "toolkit":
        return "toolkit.local", "toolkit", "toolkit"
    # CLI
    provider = normalize_provider_id(tgt or "codex")
    if provider not in LOCAL_CLI_PROVIDERS:
        provider = tgt or "codex"
    if provider in {"auto", ""}:
        provider = "codex"
    return f"cli.{provider}", "cli", provider


class ConversationAgentStore:
    def __init__(self, root: Path | None = None) -> None:
        self.root = (root or (Path(DATA_PATH).resolve() / "conversations")).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._capacity = threading.Condition(self._lock)

    @staticmethod
    def _provider_label(provider_name: str) -> str:
        return provider_label(provider_name)

    def _conv_dir(self, conversation_id: str) -> Path:
        cid = _safe_id(conversation_id)
        path = self.root / cid
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _conversation_path(self, conversation_id: str) -> Path:
        return self._conv_dir(conversation_id) / "conversation.json"

    def get_conversation_settings(self, conversation_id: str) -> Dict[str, Any]:
        try:
            data = json.loads(self._conversation_path(conversation_id).read_text(encoding="utf-8"))
        except Exception:
            return {}
        return data if isinstance(data, dict) else {}

    def get_conversation_workspace(self, conversation_id: str) -> str:
        """The one CLI workspace of this conversation ('' when not chosen yet)."""
        return str(self.get_conversation_settings(conversation_id).get("workspace_dir") or "").strip()

    @staticmethod
    def _workspace_key(workspace_dir: object) -> str:
        text = str(workspace_dir or "").strip()
        if not text:
            return ""
        try:
            return os.path.normcase(str(Path(text).expanduser().resolve()))
        except (OSError, RuntimeError, ValueError):
            return text.casefold()

    def _workspace_is_taken(self, workspace_dir: object, *, excluding: str) -> bool:
        """Whether another conversation already owns this normalized folder."""
        wanted = self._workspace_key(workspace_dir)
        if not wanted:
            return False
        excluded_dir = self.root / _safe_id(excluding)
        try:
            for conversation_dir in self.root.iterdir():
                if not conversation_dir.is_dir() or conversation_dir == excluded_dir:
                    continue
                settings_path = conversation_dir / "conversation.json"
                if not settings_path.is_file():
                    continue
                try:
                    settings = json.loads(settings_path.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if isinstance(settings, dict) and self._workspace_key(
                    settings.get("workspace_dir")
                ) == wanted:
                    return True
        except OSError:
            return False
        return False

    def set_conversation_workspace(
        self,
        conversation_id: str,
        workspace_dir: str,
        *,
        source: str = "user",
    ) -> Dict[str, Any]:
        """Pin the conversation's CLI workspace; every CLI session shares it.

        A project folder may belong to only one conversation.  Several CLI
        threads inside that conversation share it, and different conversations
        stay on different folders.
        """
        text = str(workspace_dir or "").strip()
        if not text:
            raise ValueError("workspace_dir is required")
        workspace = Path(text).expanduser()
        with self._lock:
            if self._workspace_is_taken(workspace, excluding=conversation_id):
                raise ValueError(
                    f"工作区文件夹已被其他会话使用：{workspace.resolve()}。"
                    "一个文件夹只能分配给一个会话，请选择其他目录。"
                )
            workspace.mkdir(parents=True, exist_ok=True)
            payload = {
                **self.get_conversation_settings(conversation_id),
                "schema_version": 1,
                "workspace_dir": str(workspace.resolve()),
                "workspace_source": str(source or "user"),
                "updated_at": _utc_now(),
            }
            self._write_json(self._conversation_path(conversation_id), payload)
        return payload

    def get_project_capture(self, conversation_id: str) -> bool:
        """Whether this conversation may build project graph/cards.

        Legacy conversations without the setting keep their previous behaviour
        (enabled) so existing project data is not silently frozen.  New
        conversations are created with an explicit ``False`` by the UI.
        """
        settings = self.get_conversation_settings(conversation_id)
        if "project_capture_enabled" not in settings:
            return True
        return bool(settings.get("project_capture_enabled"))

    def get_project_capture_explicit(self, conversation_id: str) -> bool:
        """Return the explicit setting only; missing means ordinary chat."""
        settings = self.get_conversation_settings(conversation_id)
        return bool(settings.get("project_capture_enabled"))

    def set_project_capture(self, conversation_id: str, enabled: bool) -> Dict[str, Any]:
        with self._lock:
            payload = {
                **self.get_conversation_settings(conversation_id),
                "schema_version": 1,
                "project_capture_enabled": bool(enabled),
                "project_capture_updated_at": _utc_now(),
                "updated_at": _utc_now(),
            }
            self._write_json(self._conversation_path(conversation_id), payload)
        return payload

    def ensure_conversation_workspace(self, conversation_id: str) -> Dict[str, Any]:
        """Return the conversation workspace, creating a per-conversation default.

        A workspace is chosen when the conversation is created; when the user
        skips the picker we fall back to ``<chaco data>/workspaces/<cid>`` so a
        dispatch never blocks on missing configuration.
        """
        cid = str(conversation_id or "").strip() or "default"
        settings = self.get_conversation_settings(cid)
        workspace = str(settings.get("workspace_dir") or "").strip()
        if workspace:
            return {
                "workspace_dir": workspace,
                "source": str(settings.get("workspace_source") or "user"),
            }
        # Deliberately outside the Chaco warehouse: conversation (CLI)
        # workspaces are user project folders and must not show up in the
        # supervisor/panel file browser.
        default_dir = Path(DATA_PATH).resolve() / "workspaces" / _safe_id(cid)
        if self._workspace_is_taken(default_dir, excluding=cid):
            default_dir = default_dir.with_name(
                f"{default_dir.name}-{uuid.uuid4().hex[:8]}"
            )
        payload = self.set_conversation_workspace(cid, str(default_dir), source="default")
        return {"workspace_dir": payload["workspace_dir"], "source": "default"}

    def clear_conversation_workspace(self, conversation_id: str) -> Dict[str, Any]:
        with self._lock:
            payload = dict(self.get_conversation_settings(conversation_id))
            payload.pop("workspace_dir", None)
            payload["updated_at"] = _utc_now()
            self._write_json(self._conversation_path(conversation_id), payload)
        return payload

    def agent_dir(self, conversation_id: str, agent_slot_id: str) -> Path:
        path = self._conv_dir(conversation_id) / "agents" / _safe_id(agent_slot_id)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def delete_thread(self, conversation_id: str, agent_slot_id: str) -> bool:
        """Delete one exact logical thread; used only by explicit user actions."""
        conv_dir = self._conv_dir(conversation_id).resolve()
        target = (conv_dir / "agents" / _safe_id(agent_slot_id)).resolve()
        target.relative_to(conv_dir / "agents")
        if not target.exists():
            return False
        with self._lock:
            shutil.rmtree(target)
            self._capacity.notify_all()
        return True

    def _agent_dir(self, conversation_id: str, agent_slot_id: str) -> Path:
        return self.agent_dir(conversation_id, agent_slot_id)

    def _packages_dir(self, conversation_id: str) -> Path:
        path = self._conv_dir(conversation_id) / "task_packages"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _thread_path(self, conversation_id: str, agent_slot_id: str) -> Path:
        return self._agent_dir(conversation_id, agent_slot_id) / "thread.json"

    def _messages_path(self, conversation_id: str, agent_slot_id: str) -> Path:
        return self._agent_dir(conversation_id, agent_slot_id) / "messages.jsonl"

    def _index_path(self, conversation_id: str) -> Path:
        return self._packages_dir(conversation_id) / "index.jsonl"

    def get_thread(self, conversation_id: str, agent_slot_id: str) -> Optional[Dict[str, Any]]:
        path = self._thread_path(conversation_id, agent_slot_id)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None
        return data if isinstance(data, dict) else None

    def get_or_create_thread(
        self,
        *,
        conversation_id: str,
        agent_slot_id: str,
        kind: str = "cli",
        provider_name: str = "",
        display_name: str = "",
    ) -> Tuple[Dict[str, Any], bool]:
        cid = str(conversation_id or "").strip() or "default"
        slot = str(agent_slot_id or "").strip() or "cli.codex"
        with self._lock:
            existing = self.get_thread(cid, slot)
            if existing is not None:
                existing["updated_at"] = _utc_now()
                self._write_json(self._thread_path(cid, slot), existing)
                return existing, False
            thread = {
                "thread_id": f"thr-{_safe_id(cid)}-{_safe_id(slot)}-{uuid.uuid4().hex[:8]}",
                "conversation_id": cid,
                "agent_slot_id": slot,
                "kind": str(kind or "cli").strip() or "cli",
                "provider_name": str(provider_name or "").strip(),
                "display_name": str(display_name or provider_name or slot).strip(),
                "native_session_id": "",
                "native_session_generation": 0,
                "native_session_history": [],
                "native_session_reset_reason": "",
                "status": "active",
                "created_at": _utc_now(),
                "updated_at": _utc_now(),
                "message_count": 0,
                "last_package_id": "",
                "recent_packages": [],
                "package_execution_seq": 0,
                "last_turn_id": "",
                "last_task_title": "",
                "cli_run_id": "",
                "cli_run_ids": [],
                "workspace_dir": "",
            }
            self._write_json(self._thread_path(cid, slot), thread)
            return thread, True

    def acquire_cli_thread(
        self,
        *,
        conversation_id: str,
        provider_name: str,
        display_name: str = "",
        max_concurrent: int = MAX_CONCURRENT_CLI_PER_PROVIDER,
        initial_status: str = "running",
        package_id: str = "",
    ) -> Tuple[Dict[str, Any], bool]:
        """Pick a CLI instance for a new task package.

        If a package is given and an idle instance executed that package within
        its recent execution window, prefer it and keep its native session.  Below
        the concurrency limit a fresh instance is created (sessions stay
        isolated).  At the limit an idle instance is shared instead of failing:
        the package files carry the durable context, and the second package is
        queued on that thread.  Returns ``(thread, reused)``.
        """
        cid = str(conversation_id or "").strip() or "default"
        provider = normalize_provider_id(provider_name or "codex") or "codex"
        limit = max(0, int(max_concurrent or 0))
        deadline = time.monotonic() + max(
            1.0, float(os.getenv("CHACO_CLI_CAPACITY_WAIT_SECONDS", "1800") or 1800)
        )
        with self._capacity:
            while True:
                # Selection and reservation are one atomic operation.  This API is
                # also used outside the supervisor loop, so callers cannot rely on
                # a higher-level process lock to protect an instance reservation.
                existing = [
                    item
                    for item in self.list_scheduled_agents(cid, include_internal=True)
                    if str(item.get("kind") or "").lower() == "cli"
                    and str(item.get("provider_name") or "").lower() == provider
                ]
                wanted_package = str(package_id or "").strip()
                if wanted_package:
                    matched = []
                    for item in existing:
                        slot = str(item.get("agent_slot_id") or "").strip()
                        current = self.get_thread(cid, slot) or item
                        current_status = str(current.get("status") or "").strip().lower()
                        if current_status == "running" or current_status.startswith("interactive"):
                            continue
                        seq = _thread_package_seq(current, wanted_package)
                        if seq:
                            matched.append(
                                (seq, str(current.get("updated_at") or ""), current)
                            )
                    if matched:
                        matched.sort(key=lambda row: (row[0], row[1]), reverse=True)
                        thread = dict(matched[0][2])
                        slot = str(thread.get("agent_slot_id") or "").strip()
                        thread["status"] = str(initial_status or "running").strip() or "running"
                        thread["shared_across_packages"] = True
                        thread["updated_at"] = _utc_now()
                        self._write_json(self._thread_path(cid, slot), thread)
                        return thread, True
                # Prefer an idle user-created TUI session before opening a new
                # instance; the user opened it precisely so it can be reused.
                user_idle = [
                    item
                    for item in existing
                    if ".u" in str(item.get("agent_slot_id") or "")
                    and str(item.get("status") or "").strip().lower() not in {"running"}
                    and not str(item.get("status") or "").strip().lower().startswith("interactive")
                ]
                if user_idle:
                    user_idle.sort(key=lambda item: str(item.get("updated_at") or ""), reverse=True)
                    chosen_slot = str(user_idle[0].get("agent_slot_id") or "").strip()
                    thread = dict(self.get_thread(cid, chosen_slot) or user_idle[0])
                    slot = str(thread.get("agent_slot_id") or chosen_slot).strip()
                    thread["status"] = str(initial_status or "running").strip() or "running"
                    thread["shared_across_packages"] = True
                    thread["updated_at"] = _utc_now()
                    self._write_json(self._thread_path(cid, slot), thread)
                    return thread, True
                if not limit or len(existing) < limit:
                    thread = self.create_cli_thread_instance(
                        conversation_id=cid,
                        provider_name=provider,
                        display_name=display_name,
                        max_concurrent=limit,
                        initial_status=initial_status,
                    )
                    return thread, False

                refreshed = []
                for item in existing:
                    slot = str(item.get("agent_slot_id") or "").strip()
                    current = self.get_thread(cid, slot) if slot else None
                    if isinstance(current, dict):
                        refreshed.append(current)
                idle = [
                    item
                    for item in refreshed
                    if str(item.get("status") or "").strip().lower() not in {"running"}
                    and not str(item.get("status") or "").strip().lower().startswith("interactive")
                ]
                if idle:
                    idle.sort(key=lambda item: str(item.get("updated_at") or ""))
                    thread = dict(idle[0])
                    slot = str(thread.get("agent_slot_id") or "").strip()
                    # A package gets a fresh native session when it is handed a
                    # previously used slot; package files are the task state.
                    thread["native_session_id"] = ""
                    thread["native_session_generation"] = int(thread.get("native_session_generation") or 0) + 1
                    thread["native_session_history"] = []
                    thread["native_session_reset_reason"] = "package_isolation"
                    thread["native_session_source"] = ""
                    thread["status"] = str(initial_status or "running").strip() or "running"
                    thread["shared_across_packages"] = True
                    thread["updated_at"] = _utc_now()
                    self._write_json(self._thread_path(cid, slot), thread)
                    return thread, True

                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise CliProviderConcurrencyLimitError(
                        f"同一主管会话中 {self._provider_label(provider)} 最多并发 {limit} 个任务，"
                        "等待空闲实例超时"
                    )
                # Capacity is a queue, not a failure.  ``update_thread_status``
                # notifies this condition when a package finishes.
                self._capacity.wait(timeout=min(5.0, remaining))

    def create_cli_thread_instance(
        self,
        *,
        conversation_id: str,
        provider_name: str,
        display_name: str = "",
        max_concurrent: int = 0,
        initial_status: str = "active",
    ) -> Dict[str, Any]:
        """Create a new CLI instance even when the provider already has one.

        ``provider_name`` describes the CLI source; ``agent_slot_id`` identifies
        one independent product/native conversation.  Keeping those concepts
        separate lets one supervisor conversation own Codex 1, Codex 2, etc.
        """
        cid = str(conversation_id or "").strip() or "default"
        provider = normalize_provider_id(provider_name or "codex") or "codex"
        with self._lock:
            existing = [
                item
                for item in self.list_scheduled_agents(cid, include_internal=True)
                if str(item.get("kind") or "").lower() == "cli"
                and str(item.get("provider_name") or "").lower() == provider
            ]
            running = [
                item
                for item in existing
                if str(item.get("status") or "").strip().lower() == "running"
            ]
            limit = max(0, int(max_concurrent or 0))
            if limit and len(running) >= limit:
                raise CliProviderConcurrencyLimitError(
                    f"同一主管会话中 {self._provider_label(provider)} 最多并发 {limit} 个任务"
                )
            ordinal = len(existing) + 1
            slot = f"cli.{_safe_id(provider)}.{uuid.uuid4().hex[:8]}"
            thread, _ = self.get_or_create_thread(
                conversation_id=cid,
                agent_slot_id=slot,
                kind="cli",
                provider_name=provider,
                display_name=(
                    str(display_name or "").strip()
                    or f"{self._provider_label(provider)} {ordinal}"
                ),
            )
            thread["instance_ordinal"] = ordinal
            thread["instance_scope"] = "supervisor_conversation"
            thread["status"] = str(initial_status or "active").strip() or "active"
            self._write_json(self._thread_path(cid, slot), thread)
            return thread

    def reserve_cli_thread(
        self,
        conversation_id: str,
        agent_slot_id: str,
        *,
        max_concurrent: int = MAX_CONCURRENT_CLI_PER_PROVIDER,
    ) -> Dict[str, Any]:
        """Atomically reserve one existing CLI instance for background work."""
        cid = str(conversation_id or "").strip() or "default"
        slot = str(agent_slot_id or "").strip()
        with self._lock:
            thread = self.get_thread(cid, slot)
            if thread is None:
                raise FileNotFoundError(f"agent thread not found: {cid}/{slot}")
            if str(thread.get("kind") or "").strip().lower() != "cli":
                raise ValueError("only CLI threads use provider concurrency reservations")
            current_status = str(thread.get("status") or "").strip().lower()
            if current_status == "running" or current_status.startswith("interactive"):
                raise RuntimeError("该智能体正在被后台任务或用户终端占用，请结束后再继续")

            provider = str(thread.get("provider_name") or "").strip().lower()
            running = [
                item
                for item in self.list_scheduled_agents(cid, include_internal=True)
                if str(item.get("kind") or "").strip().lower() == "cli"
                and str(item.get("provider_name") or "").strip().lower() == provider
                and str(item.get("status") or "").strip().lower() == "running"
                and str(item.get("agent_slot_id") or "").strip() != slot
            ]
            limit = max(1, int(max_concurrent or MAX_CONCURRENT_CLI_PER_PROVIDER))
            if len(running) >= limit:
                raise CliProviderConcurrencyLimitError(
                    f"同一主管会话中 {self._provider_label(provider)} 最多并发 {limit} 个任务"
                )
            thread["status"] = "running"
            thread["updated_at"] = _utc_now()
            self._write_json(self._thread_path(cid, slot), thread)
            return thread

    def _native_session_owner(
        self,
        native_session_id: str,
        *,
        exclude_conversation_id: str = "",
        exclude_agent_slot_id: str = "",
    ) -> Optional[Dict[str, str]]:
        wanted = str(native_session_id or "").strip()
        if not wanted or not self.root.is_dir():
            return None
        excluded = (
            str(exclude_conversation_id or "").strip(),
            str(exclude_agent_slot_id or "").strip(),
        )
        for path in self.root.glob("*/agents/*/thread.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(data, dict):
                continue
            owner = (
                str(data.get("conversation_id") or "").strip(),
                str(data.get("agent_slot_id") or "").strip(),
            )
            if owner == excluded:
                continue
            if str(data.get("native_session_id") or "").strip() == wanted:
                return {
                    "conversation_id": owner[0],
                    "agent_slot_id": owner[1],
                    "thread_id": str(data.get("thread_id") or ""),
                }
        return None

    def update_native_session_id(
        self,
        conversation_id: str,
        agent_slot_id: str,
        native_session_id: str,
        *,
        source: str = "",
    ) -> Optional[Dict[str, Any]]:
        nid = str(native_session_id or "").strip()
        if not nid:
            return self.get_thread(conversation_id, agent_slot_id)
        with self._lock:
            thread = self.get_thread(conversation_id, agent_slot_id)
            if thread is None:
                return None
            owner = self._native_session_owner(
                nid,
                exclude_conversation_id=conversation_id,
                exclude_agent_slot_id=agent_slot_id,
            )
            if owner is not None:
                raise ValueError(
                    "native CLI session is already bound to another agent instance: "
                    f"{owner.get('conversation_id')}/{owner.get('agent_slot_id')}"
                )
            previous = str(thread.get("native_session_id") or "").strip()
            if previous != nid:
                thread["native_session_generation"] = int(thread.get("native_session_generation") or 0) + 1
            thread["native_session_id"] = nid
            if source:
                thread["native_session_source"] = str(source)
            thread["updated_at"] = _utc_now()
            self._write_json(self._thread_path(conversation_id, agent_slot_id), thread)
            return thread

    def invalidate_native_session(
        self,
        conversation_id: str,
        agent_slot_id: str,
        *,
        reason: str,
    ) -> Optional[Dict[str, Any]]:
        """Invalidate only after a provider explicitly rejects its session id."""
        with self._lock:
            thread = self.get_thread(conversation_id, agent_slot_id)
            if thread is None:
                return None
            native_id = str(thread.get("native_session_id") or "").strip()
            history = [dict(item) for item in list(thread.get("native_session_history") or []) if isinstance(item, dict)]
            if native_id:
                history.append(
                    {
                        "native_session_id": native_id,
                        "status": "invalid",
                        "reason": str(reason or "provider_rejected_session"),
                        "invalidated_at": _utc_now(),
                    }
                )
            thread["native_session_history"] = history[-20:]
            thread["native_session_id"] = ""
            thread["native_session_reset_reason"] = str(reason or "provider_rejected_session")
            thread["native_session_reset_at"] = _utc_now()
            thread["updated_at"] = _utc_now()
            self._write_json(self._thread_path(conversation_id, agent_slot_id), thread)
            return thread

    def update_thread_status(
        self,
        conversation_id: str,
        agent_slot_id: str,
        status: str,
    ) -> Optional[Dict[str, Any]]:
        next_status = str(status or "").strip() or "active"
        with self._lock:
            thread = self.get_thread(conversation_id, agent_slot_id)
            if thread is None:
                return None
            thread["status"] = next_status
            thread["updated_at"] = _utc_now()
            self._write_json(self._thread_path(conversation_id, agent_slot_id), thread)
            self._capacity.notify_all()
            return thread

    def update_cli_run_id(
        self,
        conversation_id: str,
        agent_slot_id: str,
        cli_run_id: str,
        *,
        task_id: str = "",
    ) -> Optional[Dict[str, Any]]:
        run_id = str(cli_run_id or "").strip()
        with self._lock:
            thread = self.get_thread(conversation_id, agent_slot_id)
            if thread is None:
                return None
            thread["cli_run_id"] = run_id
            history = [str(item or "").strip() for item in thread.get("cli_run_ids", []) if str(item or "").strip()]
            if run_id:
                history = [item for item in history if item != run_id]
                history.append(run_id)
            # Keep enough terminal history for an Intact thread reload without
            # letting metadata grow without bounds.
            thread["cli_run_ids"] = history[-24:]
            thread["updated_at"] = _utc_now()
            self._write_json(self._thread_path(conversation_id, agent_slot_id), thread)
            if task_id:
                record = self.get_task_package(conversation_id, task_id)
                if record and record.get("agent_slot_id") == agent_slot_id:
                    record["cli_run_id"] = run_id
                    self._write_json(self._packages_dir(conversation_id) / f"{_safe_id(task_id)}.json", record)
            return thread

    def update_workspace_dir(
        self,
        conversation_id: str,
        agent_slot_id: str,
        workspace_dir: str,
    ) -> Optional[Dict[str, Any]]:
        workspace = str(workspace_dir or "").strip()
        with self._lock:
            thread = self.get_thread(conversation_id, agent_slot_id)
            if thread is None:
                return None
            if workspace:
                thread["workspace_dir"] = workspace
            thread["updated_at"] = _utc_now()
            self._write_json(self._thread_path(conversation_id, agent_slot_id), thread)
            return thread

    def update_thread_metadata(
        self,
        conversation_id: str,
        agent_slot_id: str,
        **metadata: Any,
    ) -> Optional[Dict[str, Any]]:
        with self._lock:
            thread = self.get_thread(conversation_id, agent_slot_id)
            if thread is None:
                return None
            for key, value in metadata.items():
                if key in {"thread_id", "conversation_id", "agent_slot_id", "native_session_id"}:
                    continue
                thread[str(key)] = value
            thread["updated_at"] = _utc_now()
            self._write_json(self._thread_path(conversation_id, agent_slot_id), thread)
            return thread

    def append_message(
        self,
        *,
        conversation_id: str,
        agent_slot_id: str,
        role: str,
        text: str,
        turn_id: str = "",
        source: str = "scheduler",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        role_n = str(role or "").strip()
        text_n = str(text or "").strip()
        if role_n not in {"user", "assistant", "system"} or not text_n:
            return None
        msg = {
            "id": f"msg-{uuid.uuid4().hex[:12]}",
            "role": role_n,
            "text": text_n,
            "turn_id": str(turn_id or "").strip() or None,
            "source": str(source or "scheduler").strip() or "scheduler",
            "timestamp": _utc_now(),
            "metadata": dict(metadata or {}),
        }
        with self._lock:
            path = self._messages_path(conversation_id, agent_slot_id)
            with path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(msg, ensure_ascii=False) + "\n")
            thread = self.get_thread(conversation_id, agent_slot_id)
            if thread is not None:
                thread["message_count"] = int(thread.get("message_count") or 0) + 1
                thread["updated_at"] = _utc_now()
                if turn_id:
                    thread["last_turn_id"] = str(turn_id)
                if role_n == "user":
                    thread["last_turn_input"] = text_n[:240]
                self._write_json(self._thread_path(conversation_id, agent_slot_id), thread)
            return msg

    def list_messages(
        self,
        conversation_id: str,
        agent_slot_id: str,
        *,
        limit: int = 200,
        turn_id: str = "",
    ) -> List[Dict[str, Any]]:
        path = self._messages_path(conversation_id, agent_slot_id)
        if not path.exists():
            return []
        rows: List[Dict[str, Any]] = []
        wanted_turn = str(turn_id or "").strip()
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                except Exception:
                    continue
                if not isinstance(item, dict):
                    continue
                if wanted_turn and str(item.get("turn_id") or "") != wanted_turn:
                    continue
                rows.append(item)
        except Exception:
            return []
        if limit > 0:
            return rows[-limit:]
        return rows

    def create_task_package_record(
        self,
        *,
        conversation_id: str,
        task_id: str,
        agent_slot_id: str,
        thread_id: str,
        package_id: str = "",
        turn_id: str = "",
        confirmed_task_package: Optional[Dict[str, Any]] = None,
        disk_package: Optional[Dict[str, Any]] = None,
        selection_meta: Optional[Dict[str, Any]] = None,
        status: str = "running",
    ) -> Dict[str, Any]:
        cid = str(conversation_id or "").strip() or "default"
        tid = str(task_id or "").strip() or f"task-{uuid.uuid4().hex[:10]}"
        stable_package_id = str(package_id or "").strip() or tid
        stable_turn_id = str(turn_id or "").strip() or tid
        pkg = confirmed_task_package if isinstance(confirmed_task_package, dict) else {}
        disk = disk_package if isinstance(disk_package, dict) else {}
        selection = selection_meta if isinstance(selection_meta, dict) else {}
        thread_snapshot = self.get_thread(cid, str(agent_slot_id or "").strip()) or {}
        title = str(pkg.get("title") or pkg.get("user_goal") or tid).strip()
        record = {
            "schema_version": 1,
            "task_id": tid,
            "package_id": stable_package_id,
            "turn_id": stable_turn_id,
            "conversation_id": cid,
            "agent_slot_id": str(agent_slot_id or "").strip(),
            "thread_id": str(thread_id or "").strip(),
            "title": title,
            "user_goal": str(pkg.get("user_goal") or "").strip(),
            "confirmed_task_package": dict(pkg),
            "disk": {
                "task_dir": str(disk.get("task_dir") or ""),
                "task_path": str(disk.get("task_path") or ""),
                "current_turn_path": str(disk.get("current_turn_path") or ""),
                "workspace_dir": str(disk.get("workspace_dir") or ""),
                "request_json_path": str(disk.get("request_json_path") or ""),
                "result_path": str(disk.get("result_path") or ""),
                "artifacts_path": str(disk.get("artifacts_path") or ""),
                "node_review_path": str(disk.get("node_review_path") or ""),
                "work_notes_path": str(disk.get("work_notes_path") or ""),
                "protocol_skill_path": str(disk.get("protocol_skill_path") or ""),
            },
            "selection": {
                "executor": selection.get("executor"),
                "selected_target": selection.get("selected_target"),
                "source": selection.get("source"),
                "selection_reason": selection.get("selection_reason"),
            },
            "log_slice": {"from_msg_id": None, "to_msg_id": None},
            "native_session_id_at_run": "",
            "native_session_generation_at_run": int(thread_snapshot.get("native_session_generation") or 0),
            "status": str(status or "running").strip() or "running",
            "created_at": _utc_now(),
            "updated_at": _utc_now(),
            "artifacts": {"file_names": []},
            # Anything already present is input/context.  Only files created or
            # changed after this snapshot become reviewable deliverables.
            "initial_workspace_files": _workspace_snapshot(str(disk.get("workspace_dir") or "")),
            # Agent-facing note: package body is the contract the executor should read.
            "audience": "scheduled_agent",
        }
        with self._lock:
            path = self._packages_dir(cid) / f"{_safe_id(tid)}.json"
            self._write_json(path, record)
            index_row = {
                "schema_version": 1,
                "task_id": tid,
                "package_id": stable_package_id,
                "turn_id": stable_turn_id,
                "title": title,
                "agent_slot_id": record["agent_slot_id"],
                "thread_id": record["thread_id"],
                "status": record["status"],
                "created_at": record["created_at"],
            }
            idx = self._index_path(cid)
            with idx.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(index_row, ensure_ascii=False) + "\n")
            thread = self.get_thread(cid, record["agent_slot_id"])
            if thread is not None:
                thread["last_package_id"] = stable_package_id
                thread["last_task_id"] = tid
                thread["last_turn_id"] = stable_turn_id
                thread["last_task_title"] = title
                thread["last_turn_input"] = ""
                thread["cli_run_id"] = ""
                _remember_thread_package(thread, stable_package_id, stable_turn_id)
                thread["updated_at"] = _utc_now()
                self._write_json(self._thread_path(cid, record["agent_slot_id"]), thread)
        if conversation_agent_store.get_project_capture(cid):
            try:
                from server.app.core_tool.project_memory import project_memory_service

                project_memory_service.sync_task_record_or_queue(record)
            except Exception:
                # Project history is an enrichment layer; dispatch must remain usable
                # if its local index is temporarily unavailable.
                pass
        return record

    def finalize_task_package(
        self,
        *,
        conversation_id: str,
        task_id: str,
        status: str = "completed",
        from_msg_id: str = "",
        to_msg_id: str = "",
        native_session_id: str = "",
        file_names: Optional[List[str]] = None,
        result_payload: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        cid = str(conversation_id or "").strip() or "default"
        path = self._packages_dir(cid) / f"{_safe_id(task_id)}.json"
        if not path.exists():
            return None
        with self._lock:
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                return None
            if not isinstance(record, dict):
                return None
            record["status"] = str(status or "completed")
            record["updated_at"] = _utc_now()
            if from_msg_id or to_msg_id:
                record["log_slice"] = {
                    "from_msg_id": from_msg_id or None,
                    "to_msg_id": to_msg_id or None,
                }
            if native_session_id:
                record["native_session_id_at_run"] = str(native_session_id)
            if file_names:
                arts = record.get("artifacts") if isinstance(record.get("artifacts"), dict) else {}
                arts["file_names"] = list(file_names)
                record["artifacts"] = arts
            self._write_json(path, record)
            # Keep the lightweight list index consistent with the package
            # record.  Older code only updated the JSON file, so IntactView
            # showed completed work as permanently `running`.
            idx = self._index_path(cid)
            if idx.exists():
                updated_rows: List[str] = []
                for line in idx.read_text(encoding="utf-8").splitlines():
                    raw_line = line.strip()
                    if not raw_line:
                        continue
                    try:
                        item = json.loads(raw_line)
                    except Exception:
                        updated_rows.append(raw_line)
                        continue
                    if isinstance(item, dict) and str(item.get("task_id") or "") == str(task_id):
                        item["status"] = record["status"]
                        item["updated_at"] = record["updated_at"]
                    updated_rows.append(json.dumps(item, ensure_ascii=False))
                idx.write_text(
                    ("\n".join(updated_rows) + "\n") if updated_rows else "",
                    encoding="utf-8",
                )
        if conversation_agent_store.get_project_capture(cid):
            try:
                from server.app.core_tool.project_memory import project_memory_service

                project_memory_service.sync_task_record_or_queue(record, result=result_payload)
            except Exception:
                pass
        return record

    def list_scheduled_agents(
        self,
        conversation_id: str,
        *,
        include_internal: bool = False,
    ) -> List[Dict[str, Any]]:
        agents_root = self._conv_dir(conversation_id) / "agents"
        if not agents_root.exists():
            return []
        out: List[Dict[str, Any]] = []
        for path in sorted(agents_root.glob("*/thread.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(data, dict):
                continue
            if not include_internal and str(data.get("visibility") or "").lower() == "internal":
                continue
            out.append(
                {
                    "agent_slot_id": data.get("agent_slot_id"),
                    "agent_instance_id": data.get("agent_slot_id"),
                    "thread_id": data.get("thread_id"),
                    "kind": data.get("kind"),
                    "provider_name": data.get("provider_name"),
                    "display_name": data.get("display_name") or data.get("agent_slot_id"),
                    "message_count": int(data.get("message_count") or 0),
                    "last_package_id": data.get("last_package_id") or "",
                    "last_task_id": data.get("last_task_id") or "",
                    "last_turn_id": data.get("last_turn_id") or "",
                    "last_task_title": data.get("last_task_title") or "",
                    "last_turn_input": data.get("last_turn_input") or "",
                    "updated_at": data.get("updated_at") or "",
                    "status": data.get("status") or "active",
                    "native_bound": bool(str(data.get("native_session_id") or "").strip()),
                    "native_session_source": data.get("native_session_source") or "",
                    "native_session_generation": int(data.get("native_session_generation") or 0),
                    "native_session_reset_reason": data.get("native_session_reset_reason") or "",
                    "cli_run_id": data.get("cli_run_id") or "",
                    "cli_run_ids": list(data.get("cli_run_ids") or []),
                }
            )
        out.sort(key=lambda x: str(x.get("updated_at") or ""), reverse=True)
        return out

    def list_task_packages(self, conversation_id: str, *, limit: int = 50) -> List[Dict[str, Any]]:
        idx = self._index_path(conversation_id)
        grouped: Dict[str, Dict[str, Any]] = {}
        try:
            lines = idx.read_text(encoding="utf-8").splitlines() if idx.exists() else []
            for line in lines:
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                except Exception:
                    continue
                if isinstance(item, dict):
                    if str(item.get("schema_version") or "") != "1":
                        continue
                    turn_record = self.get_task_package(
                        conversation_id,
                        str(item.get("task_id") or ""),
                    )
                    if isinstance(turn_record, dict):
                        item["updated_at"] = turn_record.get("updated_at") or item.get("updated_at")
                        item["package_id"] = turn_record.get("package_id") or item.get("package_id")
                        item["turn_id"] = turn_record.get("turn_id") or item.get("turn_id")
                    package_id = str(item.get("package_id") or "").strip()
                    if not package_id:
                        continue
                    current = grouped.get(package_id)
                    if current is None:
                        current = {
                            **item,
                            "package_id": package_id,
                            "latest_turn_id": str(item.get("turn_id") or item.get("task_id") or ""),
                            "turn_count": 0,
                        }
                        grouped[package_id] = current
                    current["turn_count"] = int(current.get("turn_count") or 0) + 1
                    if str(item.get("updated_at") or item.get("created_at") or "") >= str(
                        current.get("updated_at") or current.get("created_at") or ""
                    ):
                        current.update(item)
                        current["latest_turn_id"] = str(item.get("turn_id") or item.get("task_id") or "")
        except Exception:
            return []
        # Draft/user-session packages may exist without a legacy turn index
        # entry; include them by scanning the conversation workspace.
        try:
            workspace = self.get_conversation_workspace(conversation_id)
            packages_root = conversation_tasks_root(workspace) if workspace else None
            if packages_root and packages_root.is_dir():
                for package_dir in packages_root.iterdir():
                    if not package_dir.is_dir() or package_dir.name.startswith("."):
                        continue
                    metadata_path = package_dir / "package.json"
                    try:
                        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
                    except Exception:
                        continue
                    if not isinstance(metadata, dict):
                        continue
                    package_id = str(metadata.get("package_id") or package_dir.name).strip()
                    if not package_id or package_id in grouped:
                        continue
                    grouped[package_id] = {
                        "package_id": package_id,
                        "title": metadata.get("title") or package_id,
                        "status": metadata.get("runtime_status") or metadata.get("status") or "idle",
                        "updated_at": metadata.get("updated_at") or metadata.get("created_at") or "",
                        "created_at": metadata.get("created_at") or "",
                        "turn_count": int(metadata.get("turn_count") or 0),
                        "latest_turn_id": "",
                        "disk": {"task_dir": str(package_dir)},
                    }
        except Exception:
            pass
        enriched: List[Dict[str, Any]] = []
        for current in grouped.values():
            disk = current.get("disk") if isinstance(current.get("disk"), dict) else {}
            task_dir = Path(str(disk.get("task_dir") or ""))
            metadata_path = task_dir / "package.json"
            try:
                metadata = (
                    json.loads(metadata_path.read_text(encoding="utf-8"))
                    if metadata_path.is_file()
                    else {}
                )
            except Exception:
                metadata = {}
            if not isinstance(metadata, dict):
                metadata = {}
            history = [item for item in (metadata.get("executor_history") or []) if isinstance(item, dict)]
            participants: List[str] = []
            for item in history:
                provider = str(item.get("provider_name") or item.get("kind") or "").strip()
                if provider and provider not in participants:
                    participants.append(provider)
            current_binding = metadata.get("current_binding") if isinstance(metadata.get("current_binding"), dict) else {}
            current.update(
                {
                    "title": metadata.get("title") or current.get("title"),
                    "functional_scope": metadata.get("functional_scope") or "",
                    "lifecycle_status": metadata.get("lifecycle_status") or "active",
                    "runtime_status": metadata.get("runtime_status") or metadata.get("status") or current.get("status") or "idle",
                    "status": metadata.get("runtime_status") or metadata.get("status") or current.get("status") or "idle",
                    "last_turn_result": metadata.get("last_turn_result") or {},
                    "queue_depth": int(metadata.get("queue_depth") or 0),
                    "participant_agents": participants,
                    "current_agent": current_binding.get("provider_name") or current_binding.get("kind") or "",
                    "agent_slot_id": current_binding.get("agent_slot_id") or current.get("agent_slot_id") or "",
                    "updated_at": metadata.get("updated_at") or current.get("updated_at"),
                }
            )
            enriched.append(current)
        rows = sorted(
            enriched,
            key=lambda item: str(item.get("updated_at") or item.get("created_at") or ""),
            reverse=True,
        )
        if limit > 0:
            return rows[:limit]
        return rows

    def get_stable_task_package(self, conversation_id: str, package_id: str) -> Optional[Dict[str, Any]]:
        wanted = str(package_id or "").strip()
        if not wanted:
            return None
        turns: List[Dict[str, Any]] = []
        idx = self._index_path(conversation_id)
        if idx.exists():
            for raw in idx.read_text(encoding="utf-8").splitlines():
                try:
                    item = json.loads(raw)
                except Exception:
                    continue
                if not isinstance(item, dict) or str(item.get("package_id") or "") != wanted:
                    continue
                if str(item.get("schema_version") or "") != "1":
                    continue
                record = self.get_task_package(conversation_id, str(item.get("task_id") or ""))
                if isinstance(record, dict):
                    turns.append(record)
        if not turns:
            return None
        turns.sort(key=lambda item: str(item.get("created_at") or ""))
        latest = turns[-1]
        disk = latest.get("disk") if isinstance(latest.get("disk"), dict) else {}
        metadata: Dict[str, Any] = {}
        task_dir = Path(str(disk.get("task_dir") or ""))
        metadata_path = task_dir / "package.json"
        if metadata_path.is_file():
            try:
                loaded = json.loads(metadata_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    metadata = loaded
            except Exception:
                metadata = {}
        return {
            "package_id": wanted,
            "conversation_id": str(conversation_id or ""),
            "title": latest.get("title") or metadata.get("title") or wanted,
            "status": metadata.get("runtime_status") or metadata.get("status") or "idle",
            "lifecycle_status": metadata.get("lifecycle_status") or "active",
            "runtime_status": metadata.get("runtime_status") or metadata.get("status") or "idle",
            "last_turn_result": metadata.get("last_turn_result") or {},
            "queue_depth": int(metadata.get("queue_depth") or 0),
            "executor_history": list(metadata.get("executor_history") or []),
            "current_binding": metadata.get("current_binding") or {},
            "contract": metadata.get("contract") or latest.get("confirmed_task_package") or {},
            "disk": disk,
            "turn_count": len(turns),
            "turns": turns,
            "created_at": metadata.get("created_at") or turns[0].get("created_at"),
            "updated_at": metadata.get("updated_at") or latest.get("updated_at"),
        }

    def delete_task_package_records(self, conversation_id: str, package_id: str) -> None:
        """Remove active scheduler projections after the stable package is trashed."""
        cid = str(conversation_id or "").strip()
        wanted = str(package_id or "").strip()
        if not cid or not wanted:
            return
        with self._lock:
            idx = self._index_path(cid)
            keep: List[str] = []
            task_ids: List[str] = []
            if idx.is_file():
                for raw in idx.read_text(encoding="utf-8").splitlines():
                    try:
                        item = json.loads(raw)
                    except Exception:
                        keep.append(raw)
                        continue
                    if isinstance(item, dict) and str(item.get("package_id") or "") == wanted:
                        task_id = str(item.get("task_id") or "").strip()
                        if task_id:
                            task_ids.append(task_id)
                        continue
                    keep.append(raw)
                idx.write_text(("\n".join(keep) + "\n") if keep else "", encoding="utf-8")
            packages_dir = self._packages_dir(cid).resolve()
            for task_id in task_ids:
                path = (packages_dir / f"{_safe_id(task_id)}.json").resolve()
                try:
                    path.relative_to(packages_dir)
                except ValueError:
                    continue
                if path.is_file():
                    path.unlink()

    def get_task_package(self, conversation_id: str, task_id: str) -> Optional[Dict[str, Any]]:
        path = self._packages_dir(conversation_id) / f"{_safe_id(task_id)}.json"
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None
        if not isinstance(data, dict) or str(data.get("schema_version") or "") != "1":
            return None
        return data

    @staticmethod
    def _write_json(path: Path, payload: Dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


conversation_agent_store = ConversationAgentStore()
