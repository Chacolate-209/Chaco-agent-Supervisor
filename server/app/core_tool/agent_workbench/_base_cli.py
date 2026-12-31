"""Short-lived, fixed-provider community turns, isolated from role TUI history."""
from __future__ import annotations

import json
import logging
import uuid

from ._cli import resolve_profile_cli_provider


def ask_resident(profile, prompt, workspace):
    from server.app.core_tool.delegate_agent.cli_install import ensure_default_providers
    from server.app.core_tool.delegate_agent.config import DEFAULT_CONFIG, DelegateAgentConfigStore
    from server.app.core_tool.delegate_agent.consultation import _consultation_config
    from server.app.core_tool.delegate_agent.external import run_local_external
    from server.app.core_tool.delegate_agent.native_session import provider_session_creation_guard
    from server.app.core_tool.delegate_agent.run_controller import cli_run_controller
    from server.app.core_tool.delegate_agent.token_usage import token_usage_manager

    provider = resolve_profile_cli_provider(profile)
    providers = ensure_default_providers(
        DelegateAgentConfigStore().load().get("providers") or {}, defaults=DEFAULT_CONFIG.get("providers")
    )
    raw = providers.get(provider)
    if not raw or raw.get("enabled") is False:
        raise ValueError(f"{provider} 未启用")
    config = _consultation_config(provider, raw, ephemeral=True)
    config["timeoutSec"] = min(150, config["timeoutSec"])
    config["workdir"] = str(workspace)
    key = str(profile["id"])
    folder = str(workspace / key)
    config["templateVars"] = {
        **(config.get("templateVars") or {}),
        "WORKSPACE_DIR": str(workspace),
        "THREAD_DIR": folder,
        "NATIVE_SESSION_FILE": str(workspace / key / "native_session.json"),
    }
    if provider == "opencode":
        config["env"] = {
            **(config.get("env") or {}),
            "OPENCODE_CONFIG_CONTENT": json.dumps({"permission": {"*": "deny"}}),
        }
    cid = f"base-{key}"
    run_id = f"base-{uuid.uuid4().hex}"
    state = {
        "conversation_id": cid,
        "agent_slot_id": "base",
        "workspace_dir": str(workspace),
        "provider_workdir": str(workspace),
        "thread_dir": folder,
        "native_session_id": "",
    }
    cli_run_controller.create(
        run_id, scope="workbench", provider=provider, metadata={"agent_id": key, "conversation_id": cid}
    )
    result = {}
    try:
        cli_run_controller.update(run_id, status="running")
        with cli_run_controller.bind(run_id), provider_session_creation_guard(provider):
            _, result = run_local_external(
                target=provider, prompt=prompt, providers={provider: config}, session_state=state
            )
        if not result.get("success"):
            raise ValueError(f"{provider} 暂不可用，请检查登录和 CLI 配置")
        return str(result.get("message") or "")
    finally:
        if cli_run_controller.is_cancel_requested(run_id):
            cli_run_controller.update(run_id, status="cancelled")
        else:
            cli_run_controller.update(run_id, status="completed" if result.get("success") else "failed")
        try:
            token_usage_manager.record_result(
                result=result,
                run_id=run_id,
                source="workbench",
                provider=provider,
                model=config.get("model") or "",
                agent_id=key,
                conversation_id=cid,
            )
        except Exception:
            logging.getLogger("RoleBase").exception("cannot record community usage")
