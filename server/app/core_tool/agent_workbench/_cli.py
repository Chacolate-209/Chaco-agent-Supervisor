"""Workbench CLI processor: bind a vendor CLI, run it, list/import sessions."""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from contextlib import nullcontext as _nullcontext
from pathlib import Path
from typing import Any, Dict, List, Optional

from server.app.core_tool.core.task_io import merge_confirmed_task_package
from server.app.core_tool.agent_workbench._role_context import build_role_context_block

logger = logging.getLogger("AgentWorkbenchService")

WORKBENCH_CLI_PROVIDERS = ("codex", "claude", "opencode", "antigravity", "deepseek_harness")


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def normalize_cli_provider(value: Any) -> str:
    key = str(value or "").strip().lower()
    return key if key in WORKBENCH_CLI_PROVIDERS else ""


def normalize_allowed_cli_providers(
    value: Any,
    *,
    default_provider: Any = "",
) -> List[str]:
    """Normalize one explicit role CLI allow-list while preserving order."""
    if isinstance(value, str):
        raw_items = re.split(r"[,，\s]+", value)
    elif isinstance(value, (list, tuple, set)):
        raw_items = list(value)
    else:
        raw_items = []
    out: List[str] = []
    for raw in raw_items:
        provider = normalize_cli_provider(raw)
        if provider and provider not in out:
            out.append(provider)
    default_key = normalize_cli_provider(default_provider)
    if not out and default_key:
        out.append(default_key)
    return out


def allowed_cli_providers_for_profile(profile: Dict[str, Any]) -> List[str]:
    default_provider = normalize_cli_provider(profile.get("cli_provider"))
    return normalize_allowed_cli_providers(
        profile.get("allowed_cli_providers"),
        default_provider=default_provider,
    )


def resolve_profile_cli_provider(profile: Dict[str, Any], requested: Any = "") -> str:
    """Resolve a CLI for a role and reject attempts outside its allow-list."""
    requested_text = str(requested or "").strip()
    requested_provider = normalize_cli_provider(requested_text)
    if requested_text and not requested_provider:
        raise ValueError(f"不支持的 CLI：{requested_text}")
    allowed = allowed_cli_providers_for_profile(profile)
    if not allowed:
        raise ValueError("该角色没有配置可用 CLI，请先在角色配置中授权")
    selected = requested_provider or normalize_cli_provider(profile.get("cli_provider")) or allowed[0]
    if selected not in allowed:
        raise ValueError(f"角色未授权使用 CLI「{selected}」")
    return selected


def _configured_provider_home(provider: str) -> str:
    try:
        from server.app.core_tool.delegate_agent.config import DelegateAgentConfigStore

        cfg = DelegateAgentConfigStore().load()
        providers = cfg.get("providers") if isinstance(cfg.get("providers"), dict) else {}
        item = providers.get(provider) if isinstance(providers.get(provider), dict) else {}
        return str(item.get("homeDir") or "").strip()
    except Exception:
        return ""


def _normalize_cli_session(raw: Any, *, default_provider: str = "") -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    conversation_id = str(raw.get("conversation_id") or "").strip()
    native_id = str(raw.get("native_session_id") or raw.get("session_id") or "").strip()
    if not conversation_id:
        return None
    return {
        "provider": normalize_cli_provider(raw.get("provider") or raw.get("cli_provider") or default_provider),
        "conversation_id": conversation_id,
        "native_session_id": native_id,
        "title": str(raw.get("title") or "").strip() or (native_id[:12] if native_id else conversation_id[-12:]),
        "imported": bool(raw.get("imported")),
        "contract_version": int(raw.get("contract_version") or 0),
        "created_at": str(raw.get("created_at") or "").strip() or _utc_now(),
        "updated_at": str(raw.get("updated_at") or raw.get("created_at") or "").strip() or _utc_now(),
    }


def normalize_cli_sessions(value: Any, *, default_provider: str = "") -> List[Dict[str, Any]]:
    if not isinstance(value, list):
        return []
    out: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for item in value:
        row = _normalize_cli_session(item, default_provider=default_provider)
        if not row:
            continue
        # A role may reuse the same Chaco conversation name with multiple
        # providers.  Native histories must remain isolated by provider.
        key = f"{row.get('provider') or ''}:{row['conversation_id']}"
        if key in seen:
            continue
        seen.add(key)
        out.append(row)
    return out


class CliMixin:
    def list_workbench_cli_providers(self) -> Dict[str, Any]:
        from server.app.core_tool.delegate_agent.cli_install import (
            detect_cli_installs,
            ensure_default_providers,
        )
        from server.app.core_tool.delegate_agent.config import DEFAULT_CONFIG, DelegateAgentConfigStore

        installs = detect_cli_installs()
        cfg = DelegateAgentConfigStore().load()
        providers = ensure_default_providers(
            cfg.get("providers") if isinstance(cfg.get("providers"), dict) else {},
            defaults=DEFAULT_CONFIG.get("providers"),
        )
        items: List[Dict[str, Any]] = []
        for name in WORKBENCH_CLI_PROVIDERS:
            inst = installs.get(name) if isinstance(installs.get(name), dict) else {}
            pcfg = providers.get(name) if isinstance(providers.get(name), dict) else {}
            items.append(
                {
                    "id": name,
                    "label": {
                        "codex": "Codex",
                        "claude": "Claude",
                        "opencode": "OpenCode",
                        "antigravity": "Antigravity",
                        "deepseek_harness": "DeepSeek Harness",
                    }.get(name, name),
                    "enabled": pcfg.get("enabled") is not False,
                    "detected": bool(inst.get("detected")),
                    "callable": bool(inst.get("callable") or pcfg.get("enabled") is not False),
                    "home_dir": str(inst.get("home_dir") or pcfg.get("homeDir") or ""),
                    "sessions_dir": str(inst.get("sessions_dir") or ""),
                    "binary_path": str(inst.get("binary_path") or ""),
                }
            )
        return {"providers": items}

    def list_cli_conversations(self, agent_id: str, *, provider: str = "") -> List[Dict[str, Any]]:
        profile = self._get_profile(agent_id)
        if not profile:
            return []
        selected = resolve_profile_cli_provider(profile, provider)
        rows = []
        for item in normalize_cli_sessions(profile.get("cli_sessions")):
            item_provider = normalize_cli_provider(item.get("provider") or profile.get("cli_provider"))
            if selected and item_provider and item_provider != selected:
                continue
            rows.append(
                {
                    "agent_id": profile.get("id"),
                    "agent_name": profile.get("name"),
                    "conversation_id": item["conversation_id"],
                    "title": item["title"],
                    "native_session_id": item["native_session_id"],
                    "imported": item["imported"],
                    "cli_provider": item_provider or selected,
                    "run_count": 0,
                    "active_count": 0,
                    "created_at": item["created_at"],
                    "updated_at": item["updated_at"],
                    "last_at": item["updated_at"],
                    "is_cli_session": True,
                }
            )
        return rows

    def list_importable_cli_sessions(self, agent_id: str, *, provider: str = "", limit: int = 40) -> Dict[str, Any]:
        profile = self._get_profile(agent_id)
        if not profile:
            raise ValueError("智能体不存在")
        provider = resolve_profile_cli_provider(profile, provider)
        from server.app.core_tool.delegate_agent.history.service import list_native_sessions

        bound = {
            str(item.get("native_session_id") or "")
            for item in normalize_cli_sessions(profile.get("cli_sessions"))
            if normalize_cli_provider(item.get("provider") or profile.get("cli_provider")) == provider
        }
        sessions = list_native_sessions(
            provider,
            limit=max(1, min(int(limit or 40), 80)),
            home_dir=_configured_provider_home(provider),
        )
        for item in sessions:
            item["already_imported"] = str(item.get("session_id") or "") in bound
        return {"provider": provider, "sessions": sessions}

    def import_cli_session(self, agent_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        native_id = str(payload.get("native_session_id") or payload.get("session_id") or "").strip()
        title = str(payload.get("title") or "").strip()
        if not native_id:
            raise ValueError("缺少 session_id")
        profile = self._get_profile(agent_id)
        if not profile:
            raise ValueError("智能体不存在")
        conversation_id = str(payload.get("conversation_id") or "").strip() or f"imported:{native_id[:16]}"
        provider = resolve_profile_cli_provider(profile, payload.get("provider"))
        sessions = normalize_cli_sessions(profile.get("cli_sessions"))
        existing = next((item for item in sessions if item["native_session_id"] == native_id and normalize_cli_provider(item.get("provider") or profile.get("cli_provider")) == provider), None)
        now = _utc_now()
        if existing:
            existing["updated_at"] = now
            existing["title"] = title or existing["title"]
            row = existing
        else:
            row = {
                "conversation_id": conversation_id,
                "provider": provider,
                "native_session_id": native_id,
                "title": title or native_id[:16],
                "imported": True,
                "created_at": now,
                "updated_at": now,
            }
            sessions.insert(0, row)
        self.update_profile(agent_id, {"cli_sessions": sessions})
        return row

    def get_cli_thread(self, agent_id: str, conversation_id: str, *, provider: str = "", limit: int = 200) -> Dict[str, Any]:
        profile = self._get_profile(agent_id)
        if not profile:
            raise ValueError("智能体不存在")
        provider = resolve_profile_cli_provider(profile, provider)
        cid = str(conversation_id or "").strip()
        session = next(
            (item for item in normalize_cli_sessions(profile.get("cli_sessions")) if item["conversation_id"] == cid and normalize_cli_provider(item.get("provider") or profile.get("cli_provider")) == provider),
            None,
        )
        native_id = str((session or {}).get("native_session_id") or "").strip()
        from server.app.core_tool.delegate_agent.history.service import fetch_native_history

        history = fetch_native_history(
            provider=provider,
            session_id=native_id,
            limit=limit,
            home_dir=_configured_provider_home(provider),
        ) if native_id else {
            "ok": True,
            "messages": [],
            "bound": False,
            "note": "这个会话还没有绑定 CLI session，发送第一条后会自动登记",
        }
        return {
            "provider": provider,
            "conversation_id": cid,
            "session": session,
            "native_session_id": native_id,
            "history": history,
            "messages": list(history.get("messages") or []) if isinstance(history, dict) else [],
        }

    def _upsert_cli_session(
        self,
        agent_id: str,
        *,
        conversation_id: str,
        native_session_id: str = "",
        title: str = "",
        provider: str = "",
        contract_version: int = 0,
    ) -> None:
        profile = self._get_profile(agent_id) or {}
        sessions = normalize_cli_sessions(profile.get("cli_sessions"))
        now = _utc_now()
        cid = str(conversation_id or "").strip()
        selected_provider = resolve_profile_cli_provider(profile, provider)
        if not cid:
            return
        self._ensure_role_conversation(agent_id=agent_id, conversation_id=cid, title=title)
        found = False
        for item in sessions:
            if item["conversation_id"] == cid and normalize_cli_provider(item.get("provider") or profile.get("cli_provider")) == selected_provider:
                item["provider"] = selected_provider
                if native_session_id:
                    if native_session_id != str(item.get("native_session_id") or ""):
                        # A first safe Chaco run can replace a vendor session
                        # imported for context/history only.
                        item["imported"] = False
                    item["native_session_id"] = native_session_id
                if title:
                    item["title"] = title
                if contract_version:
                    item["contract_version"] = int(contract_version)
                item["updated_at"] = now
                found = True
                break
        if not found:
            sessions.insert(
                0,
                {
                    "conversation_id": cid,
                    "provider": selected_provider,
                    "native_session_id": str(native_session_id or "").strip(),
                    "title": title or cid[-16:],
                    "imported": False,
                    "contract_version": int(contract_version or 0),
                    "created_at": now,
                    "updated_at": now,
                },
            )
        try:
            self.update_profile(agent_id, {"cli_sessions": sessions})
        except Exception:
            logger.exception("failed to persist cli session for %s", agent_id)
        try:
            from server.app.core_tool.agent_workbench._chaco import write_session

            workspace = str(profile.get("workspace_root") or "").strip()
            if workspace:
                write_session(
                    workspace,
                    provider=selected_provider,
                    conversation_id=cid,
                    native_session_id=native_session_id,
                    title=title,
                )
        except Exception:
            logger.debug("failed to write .chaco/session.json", exc_info=True)

    @staticmethod
    def _fallback_cli_message(provider: str, raw: Dict[str, Any]) -> str:
        """Best-effort readable text when a provider adapter parsed no message.

        Provider protocols change without notice.  A run must not silently
        succeed with an empty assistant message, so fall back to the dialogue
        extracted from stdout, then to a labelled raw tail.
        """
        result = raw.get("result") if isinstance(raw.get("result"), dict) else {}
        stdout = str(result.get("stdout") or "").strip()
        stderr = str(result.get("stderr") or "").strip()
        if stdout:
            try:
                from server.app.core_tool.delegate_agent.adapters.terminal_protocol import (
                    collect_protocol_texts,
                    decode_json_values,
                )

                values = decode_json_values(stdout)
                texts = collect_protocol_texts(str(provider or ""), values)
                joined = "\n".join(text.strip() for text in texts if str(text or "").strip())
                if joined.strip():
                    return joined[-4000:]
            except Exception:
                logger.debug("fallback protocol extraction failed", exc_info=True)
            return "（CLI 未返回可解析的结果，以下为原始输出）\n" + stdout[-4000:]
        if stderr:
            return "（CLI 未返回可读结果，stderr）\n" + stderr[-2000:]
        return ""

    @staticmethod
    def _finish_cli_controller(run_id: str, status: str, message: str = "") -> None:
        if not run_id:
            return
        try:
            from server.app.core_tool.delegate_agent.run_controller import cli_run_controller

            current = cli_run_controller.get(run_id)
            if not current:
                return
            if str(current.get("status") or "").lower() in {"completed", "failed", "cancelled"}:
                return
            changes: Dict[str, Any] = {"status": status}
            if message:
                changes["blocker"] = {"message": str(message)[:800], "retryable": False}
            cli_run_controller.update(run_id, **changes)
        except Exception:
            logger.debug("failed to finish workbench cli controller state", exc_info=True)

    @staticmethod
    def _cli_run_cancelled(run_id: str) -> bool:
        if not run_id:
            return False
        try:
            from server.app.core_tool.delegate_agent.run_controller import cli_run_controller

            return cli_run_controller.is_cancel_requested(run_id)
        except Exception:
            return False

    def get_role_terminal_target(self, agent_id: str, conversation_id: str = "") -> Dict[str, Any]:
        """Resolve the role's fixed conversation/session for a native TUI."""
        profile = self._get_profile(agent_id)
        if not profile:
            raise ValueError("智能体不存在")
        provider = resolve_profile_cli_provider(profile, "")
        if not provider:
            raise ValueError("角色还没有绑定 CLI")
        conversation_id = str(conversation_id or profile.get("conversation_id") or f"role-{agent_id}").strip()
        sessions = normalize_cli_sessions(profile.get("cli_sessions"))
        bound = next(
            (
                item for item in sessions
                if str(item.get("conversation_id") or "") == conversation_id
                and normalize_cli_provider(item.get("provider") or provider) == provider
            ),
            None,
        )
        native_session_id = str((bound or {}).get("native_session_id") or "").strip()
        if not native_session_id:
            raise ValueError("角色还没有可恢复的 CLI 会话，请先在对话里发送一条消息")
        if int((bound or {}).get("contract_version") or 0) < max(1, int(profile.get("contract_version") or 1)):
            raise ValueError("角色规约已更新，请先在对话里发一条消息同步规约后再打开终端")
        for run in self.list_runs(agent_id=agent_id, conversation_id=conversation_id, limit=5):
            if str(run.get("status") or "") in {"queued", "running"}:
                raise ValueError("角色正在运行任务，请等待完成后再打开原生终端")
        workspace = str(profile.get("workspace_root") or profile.get("workspace_dir") or "").strip()
        if not workspace:
            raise ValueError("角色工作区尚未配置")
        return {
            "agent_id": str(agent_id),
            "provider": provider,
            "conversation_id": conversation_id,
            "native_session_id": native_session_id,
            "workspace_dir": workspace,
        }

    def _execute_cli_run(self, run: Dict[str, Any]) -> Dict[str, Any]:
        from server.app.core_tool.delegate_agent.cli_events import cli_run_event_store
        from server.app.core_tool.delegate_agent.cli_install import ensure_default_providers
        from server.app.core_tool.delegate_agent.config import DEFAULT_CONFIG, DelegateAgentConfigStore
        from server.app.core_tool.delegate_agent.external import run_local_external
        from server.app.core_tool.delegate_agent.token_usage import token_usage_manager

        profile = self._get_profile(str(run.get("agent_id") or "")) or {}
        try:
            provider = resolve_profile_cli_provider(profile, run.get("cli_provider"))
        except ValueError as exc:
            return {
                "success": False,
                "message": str(exc),
                "source": "agent_workbench.cli",
            }
        cli_run_id = str(run.get("run_id") or "").strip()
        if cli_run_id and self._cli_run_cancelled(cli_run_id):
            self._finish_cli_controller(cli_run_id, "cancelled", "已取消")
            return {
                "success": False,
                "message": "已取消",
                "source": "agent_workbench.cli",
            }
        if cli_run_id:
            cli_run_event_store.start(
                cli_run_id,
                scope="workbench",
                provider=provider,
                metadata={
                    "agent_id": str(run.get("agent_id") or ""),
                    "conversation_id": str(run.get("conversation_id") or ""),
                },
            )
            try:
                from server.app.core_tool.delegate_agent.run_controller import cli_run_controller

                if not cli_run_controller.get(cli_run_id):
                    cli_run_controller.create(
                        cli_run_id,
                        scope="workbench",
                        provider=provider,
                        metadata={
                            "agent_id": str(run.get("agent_id") or ""),
                            "conversation_id": str(run.get("conversation_id") or ""),
                        },
                    )
                cli_run_controller.update(cli_run_id, status="running")
            except Exception:
                logger.debug("failed to register workbench cli controller run", exc_info=True)

        cfg_store = DelegateAgentConfigStore().load()
        providers = ensure_default_providers(
            cfg_store.get("providers") if isinstance(cfg_store.get("providers"), dict) else {},
            defaults=DEFAULT_CONFIG.get("providers"),
        )
        pcfg = dict(providers.get(provider) if isinstance(providers.get(provider), dict) else {})
        if pcfg.get("enabled") is False:
            message = f"CLI「{provider}」当前禁止系统调用，请先在 CLI 配置页打开。"
            self._finish_cli_controller(cli_run_id, "failed", message)
            return {
                "success": False,
                "message": message,
                "source": "agent_workbench.cli",
            }

        conversation_id = str(run.get("conversation_id") or "").strip()
        try:
            from server.app.core_tool.delegate_agent.interactive_terminal import interactive_terminal_manager

            if interactive_terminal_manager.is_interactive(conversation_id, "role"):
                self._finish_cli_controller(cli_run_id, "failed", "角色原生终端正在使用中")
                return {
                    "success": False,
                    "message": "角色原生终端正在使用中，请先关闭终端再运行任务。",
                    "source": "agent_workbench.cli",
                }
        except Exception:
            logger.debug("role terminal state check failed", exc_info=True)
        sessions = normalize_cli_sessions(profile.get("cli_sessions"))
        bound = next((item for item in sessions if item["conversation_id"] == conversation_id and normalize_cli_provider(item.get("provider") or profile.get("cli_provider")) == provider), None)
        native_id = str((bound or {}).get("native_session_id") or "").strip()
        from server.app.core_tool.delegate_agent.local_provider_session import resolve_provider_session_strategy

        strategy = resolve_provider_session_strategy(provider, pcfg)
        use_native_session = bool(native_id) and strategy == "native_resume"
        if provider == "deepseek_harness" and bool((bound or {}).get("imported")):
            # DSH persists permission presets in native sessions.  An imported
            # GUI/vendor session may therefore carry Full Access even though
            # this scheduler launches with workspace-write.  Read its history
            # as context, then create and bind a new Chaco-owned safe session.
            use_native_session = False
        workspace = str(run.get("workspace_root") or profile.get("workspace_root") or "").strip()
        if workspace:
            pcfg["workdir"] = workspace
            extra = dict(pcfg.get("templateVars") or {})
            extra["WORKSPACE_DIR"] = workspace
            extra["THREAD_DIR"] = workspace
            pcfg["templateVars"] = extra
        providers = dict(providers)
        providers[provider] = pcfg
        package: Dict[str, Any] = {}
        user_message = str(run.get("user_message") or run.get("task") or "").strip()
        prompt = self._build_cli_prompt(profile=profile, package=package, user_message=user_message, run=run)
        if provider == "deepseek_harness":
            prompt = "\n".join(
                [
                    prompt,
                    "",
                    "## DeepSeek Harness unattended Workbench contract",
                    "Do not call ask_user_question and do not wait for interactive input.",
                    "Use the role definition, task text, and workspace state to make low-risk reversible choices.",
                    "Only stop for a real credential, external authorization, policy, or access blocker, and report it exactly.",
                ]
            )
        if native_id and not use_native_session:
            # Workbench sessions retain native ids for history import, but a
            # history-backfill profile must not silently resume an interactive
            # vendor session.  Carry a compact text history into a fresh,
            # sandboxed invocation instead.
            try:
                from server.app.core_tool.delegate_agent.history.service import fetch_native_history

                history = fetch_native_history(
                    provider=provider,
                    session_id=native_id,
                    limit=12,
                    home_dir=_configured_provider_home(provider),
                )
                turns = []
                for item in list(history.get("messages") or [])[-8:]:
                    if not isinstance(item, dict):
                        continue
                    text = str(item.get("text") or "").strip()
                    role = str(item.get("role") or "").strip().lower()
                    if not text or role not in {"user", "assistant"}:
                        continue
                    turns.append(f"{role.title()}: {text[:1200]}")
                if turns:
                    prompt = "\n".join([
                        "## 本智能体近期 CLI 对话（仅作上下文）",
                        *turns,
                        "",
                        "## 当前任务",
                        prompt,
                    ])
            except Exception:
                logger.debug("failed to backfill CLI history for %s", provider, exc_info=True)

        session_state = {
            "native_session_id": native_id if use_native_session else "",
            "conversation_id": conversation_id,
            "agent_slot_id": f"workbench.{provider}",
            "thread_dir": workspace,
            "workspace_dir": workspace,
            # DSH validates cwd when resuming a native session.  A role owns a
            # stable workspace, so keep all of that role/provider's turns on
            # this same cwd even when individual run records change.
            "provider_workdir": workspace if provider == "deepseek_harness" else "",
        }
        try:
            from server.app.core_tool.delegate_agent.run_controller import cli_run_controller

            with cli_run_controller.bind(cli_run_id) if cli_run_id else _nullcontext():
                resolved, raw = run_local_external(
                    target=provider,
                    prompt=prompt,
                    providers=providers,
                    session_state=session_state,
                    on_output=cli_run_event_store.sink(cli_run_id) if cli_run_id else None,
                )
        except Exception as exc:
            logger.exception("workbench CLI run failed")
            token_usage_manager.record_result(
                result={"message": str(exc)},
                run_id=cli_run_id,
                source="workbench",
                provider=provider,
                model=str(pcfg.get("model") or pcfg.get("modelName") or ""),
                agent_id=str(run.get("agent_id") or ""),
                conversation_id=conversation_id,
            )
            if cli_run_id:
                cli_run_event_store.append(
                    cli_run_id,
                    event_type="status",
                    channel="system",
                    text=f"CLI invoke failed: {exc}",
                    status="failed",
                )
            self._finish_cli_controller(
                cli_run_id,
                "cancelled" if self._cli_run_cancelled(cli_run_id) else "failed",
                str(exc),
            )
            return {
                "success": False,
                "message": f"CLI 调用失败：{exc}",
                "source": "agent_workbench.cli",
                "model": str(pcfg.get("model") or pcfg.get("modelName") or ""),
            }

        raw = dict(raw or {})
        if raw.get("success") and not str(raw.get("message") or "").strip():
            fallback_message = self._fallback_cli_message(provider, raw)
            if fallback_message:
                raw["message"] = fallback_message
                if isinstance(raw.get("result"), dict):
                    raw["result"]["parse_warning"] = "empty_message_after_protocol_parse"
                if cli_run_id:
                    cli_run_event_store.append(
                        cli_run_id,
                        event_type="status",
                        channel="system",
                        text="CLI 协议解析未取到文本，已使用兜底输出。",
                        status="running",
                    )
        initial_payload = raw.get("result") if isinstance(raw.get("result"), dict) else {}
        dsh_blocked_question = (
            provider == "deepseek_harness"
            and str(initial_payload.get("status") or "").strip().lower() == "needs_user_input"
            and bool(initial_payload.get("blocked_machine_prompt"))
            and "user input" in str(initial_payload.get("machine_prompt_reason") or "").lower()
        )
        if dsh_blocked_question:
            # Role runs stay entirely inside Workbench, so there is no Intact
            # terminal waiting for an answer. Resume the same DSH session once
            # with an execution-only instruction, then surface a real blocker
            # if it asks again.
            retry_native_id = str(initial_payload.get("session_id") or native_id or "").strip()
            if retry_native_id:
                session_state["native_session_id"] = retry_native_id
            if cli_run_id:
                cli_run_event_store.append(
                    cli_run_id,
                    event_type="status",
                    channel="system",
                    text="DeepSeek Harness 尝试询问用户；Workbench 正在自动续跑一次。",
                    status="running",
                )
            retry_prompt = "\n".join(
                [
                    prompt,
                    "",
                    "# Workbench unattended continuation",
                    "Do not call ask_user_question. This role run has no interactive user channel.",
                    "Inspect the role workspace and continue from completed work without repeating successful steps.",
                    "Choose the smallest reversible assumption for low-risk details within the role and task boundaries.",
                    "If credentials, external authorization, or broader access are truly required, report the exact blocker and stop.",
                    "Continue and finish the task now.",
                ]
            )
            retry_resolved, retry_raw = run_local_external(
                target=provider,
                prompt=retry_prompt,
                providers=providers,
                session_state=session_state,
                on_output=cli_run_event_store.sink(cli_run_id) if cli_run_id else None,
            )
            retry_raw = dict(retry_raw or {})
            retry_payload = retry_raw.get("result") if isinstance(retry_raw.get("result"), dict) else {}
            retry_payload = dict(retry_payload)
            repeated_question = (
                str(retry_payload.get("status") or "").strip().lower() == "needs_user_input"
                and bool(retry_payload.get("blocked_machine_prompt"))
            )
            retry_payload["auto_continuation"] = {
                "attempted": True,
                "reason": "deepseek_harness_ask_user_question",
                "exhausted": repeated_question,
            }
            if repeated_question:
                retry_raw["success"] = False
                retry_raw["message"] = (
                    "DeepSeek Harness 自动续跑后仍尝试询问用户；"
                    "该角色任务已停止，请在 Workbench 中补充任务边界后重试。"
                )
            retry_raw["result"] = retry_payload
            resolved = retry_resolved or resolved
            raw = retry_raw
        token_usage_manager.record_result(
            result=raw,
            run_id=cli_run_id,
            source="workbench",
            provider=resolved or provider,
            model=str(pcfg.get("model") or pcfg.get("modelName") or ""),
            agent_id=str(run.get("agent_id") or ""),
            conversation_id=conversation_id,
        )
        payload = raw.get("result") if isinstance(raw.get("result"), dict) else {}
        new_native = str((payload or {}).get("session_id") or native_id or "").strip()
        title = user_message[:24] if user_message else str(package.get("title") or provider)
        self._upsert_cli_session(
            str(profile.get("id") or ""),
            conversation_id=conversation_id,
            native_session_id=new_native,
            title=title,
            provider=provider,
            contract_version=int(run.get("contract_version") or 1) if raw.get("success") else 0,
        )
        raw.setdefault("source", f"agent_workbench.cli.{resolved or provider}")
        raw.setdefault("model", str(pcfg.get("model") or pcfg.get("modelName") or ""))
        if isinstance(raw.get("result"), dict):
            raw["result"]["cli_provider"] = provider
            raw["result"]["native_session_id"] = new_native
            raw["result"]["model"] = str(pcfg.get("model") or pcfg.get("modelName") or "")
        cancelled = self._cli_run_cancelled(cli_run_id)
        if cancelled:
            raw["success"] = False
            raw["message"] = "已取消"
        if cli_run_id:
            final_status = "cancelled" if cancelled else ("completed" if raw.get("success") else "failed")
            cli_run_event_store.append(
                cli_run_id,
                event_type="status",
                channel="system",
                text=str(raw.get("message") or ("CLI completed" if raw.get("success") else "CLI failed")),
                status=final_status,
            )
            self._finish_cli_controller(cli_run_id, final_status, str(raw.get("message") or ""))
        return raw

    @staticmethod
    def _build_cli_prompt(
        *,
        profile: Dict[str, Any],
        package: Dict[str, Any],
        user_message: str,
        run: Optional[Dict[str, Any]] = None,
    ) -> str:
        run = run or {}
        name = str(profile.get("name") or "角色").strip() or "角色"
        workspace = str(run.get("workspace_root") or profile.get("workspace_root") or "").strip()
        chaco = Path(workspace) / ".chaco" if workspace else Path(".chaco")
        submit_script = chaco / "bin" / "chaco_submit.py"
        persona = str(profile.get("persona") or "").strip()
        duties = str(profile.get("duties") or "").strip()
        rules = str(profile.get("rules") or "").strip()
        extra = str(profile.get("system_prompt") or "").strip()
        authored = profile.get("role_design_version") == 3
        mode = str(run.get("contract_mode") or "bootstrap").strip().lower()
        if mode not in {"bootstrap", "refresh", "continuation"}:
            mode = "bootstrap"

        if mode == "continuation":
            # The native CLI session already carries the role contract from the
            # first run.  Do not force the model to re-read persona/rules every
            # turn; only point at them for optional reference.
            lines = [
                f"你是 Chaco 角色「{name}」。继续当前固定会话。",
                "",
                "## 会话记忆",
                "首次启动时已经装载并执行本角色的人设、职责与 rules；本轮沿用同一会话，不要重新复述规约。",
                f"工作区：{workspace or '（未配置）'}。需要核对细节时再读 {chaco / 'rules.md'} 或 {chaco / 'files'}。",
                "",
                "## 用户本轮要求",
                str(user_message or "").strip() or "(空)",
                "",
                "## 文件交换（所有 CLI 通用）",
                f"用户要求提交/交付文件，或语义上需要把某个文件给其他设备时，调用：",
                f'  python "{submit_script}" <路径...> [--note "说明"]',
                "该脚本会把文件放进所有设备可见的共享临时区 temp/exchange；目录会打包成 zip。",
                "不要只在回复里写“已提交”，必须实际调用脚本并成功返回。",
                "",
                "## 执行约定",
                "- 可以直接在工作区里读取、修改和创建文件；完成后在回复里说明改了哪些路径。",
                "- 缺少关键信息时，给出一个可执行的默认方案并说明假设，不要停下来等待确认。",
            ]
            return "\n".join(lines)

        lines = [
            f"你是 Chaco 角色「{name}」。",
            "",
            "## 工作区",
            workspace or "（未配置）",
            "",
            "## 角色记忆（.chaco）",
            f"- 人设与职责：{chaco / 'persona.md'}",
            f"- 工作规则：{chaco / 'rules.md'}",
            f"- 用户文件：{chaco / 'files'}",
        ]
        if mode == "bootstrap":
            lines.extend(
                [
                    "",
                    "## 首次启动",
                    (
                        "先遵循下方角色核心。按本轮任务查阅 rules.md 里的对应流程、验收和边界，并查看 files/ 中相关资料。"
                        if authored
                        else "这是该角色的第一次运行。先完整读取 persona.md、rules.md，并查看 files/ 里与本轮相关的资料。"
                    ),
                    "后续轮次会沿用同一个 CLI 会话。",
                ]
            )
        else:
            lines.extend(
                [
                    "",
                    "## 角色规约已更新",
                    "角色配置发生了变化。先重新读取 persona.md 和 rules.md，按最新规约执行；不要沿用旧版本。",
                ]
            )
        lines.extend(
            [
                "",
                "## 人设",
                persona or "未填写。",
                "",
            ]
        )
        if duties or not authored:
            lines.extend(["", "## 负责的功能", duties or "未填写。"])
        if rules and not authored:
            lines.extend(["", "## 工作规则", rules])
        if extra:
            lines.extend(["", "## 补充说明", extra])
        lines.extend(
            [
                "",
                "## 文件交换（所有 CLI 通用）",
                "当用户要求提交/交付文件，或语义上需要把某个文件给其他设备时，调用：",
                f'  python "{submit_script}" <路径...> [--note "说明"]',
                "该脚本会把文件放进所有设备可见的共享临时区 temp/exchange；目录会打包成 zip。",
                "不要只在回复里写“已提交”，必须实际调用脚本并成功返回。",
                "",
                "## 用户本轮要求",
                str(user_message or "").strip() or "(空)",
                "",
                "## 执行约定",
                "- 可以直接在工作区里读取、修改和创建文件；完成后在回复里说明改了哪些路径。",
                "- 缺少关键信息时，给出一个可执行的默认方案并说明假设，不要停下来等待确认。",
                "- 不要修改 .chaco/persona.md、.chaco/rules.md 以外的角色记忆文件。",
            ]
        )
        return "\n".join(lines)
