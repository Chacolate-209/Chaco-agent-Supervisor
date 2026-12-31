from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .adapters import (
    run_antigravity,
    run_claude,
    run_codex,
    run_cursor_agent,
    run_deepseek_harness,
    run_github_copilot,
    run_hermes,
    run_kiro,
    run_opencode,
    run_qwen,
)
from .providers import DEFAULT_PROVIDER_ORDER as PROVIDER_ORDER, normalize_provider_id
from server.app.core_tool.core.workspace_gate import workspace_run_gate

DEFAULT_PROVIDER_ORDER: Tuple[str, ...] = tuple(PROVIDER_ORDER)

_RUNNERS: Dict[str, Callable[..., Dict[str, Any]]] = {
    "codex": run_codex,
    "claude": run_claude,
    "opencode": run_opencode,
    "antigravity": run_antigravity,
    "deepseek_harness": run_deepseek_harness,
    "qwen": run_qwen,
    "github_copilot": run_github_copilot,
    "cursor_agent": run_cursor_agent,
    "kiro": run_kiro,
    "hermes": run_hermes,
}


def normalize_provider_name(value: Any) -> str:
    return normalize_provider_id(value)


def enabled_provider_names(providers: Dict[str, Any]) -> List[str]:
    """Enabled local CLI provider names in default preference order, then extras."""
    names: List[str] = []
    for name in DEFAULT_PROVIDER_ORDER:
        cfg = providers.get(name) if isinstance(providers, dict) else None
        if isinstance(cfg, dict) and cfg.get("enabled") is not False:
            names.append(name)
    if isinstance(providers, dict):
        for name, cfg in providers.items():
            key = normalize_provider_name(name)
            if not key or key in names:
                continue
            if isinstance(cfg, dict) and cfg.get("enabled") is not False:
                names.append(key)
    return names


def _provider_workspace_dir(
    cfg: Dict[str, Any],
    session_state: Dict[str, Any] | None,
) -> str:
    state = session_state if isinstance(session_state, dict) else {}
    template_vars = cfg.get("templateVars") if isinstance(cfg.get("templateVars"), dict) else {}
    extra_vars = cfg.get("extra_vars") if isinstance(cfg.get("extra_vars"), dict) else {}
    candidates = (
        state.get("workspace_dir"),
        state.get("provider_workdir"),
        cfg.get("workdir"),
        template_vars.get("WORKSPACE_DIR"),
        extra_vars.get("WORKSPACE_DIR"),
    )
    for value in candidates:
        text = str(value or "").strip()
        if text and text.upper() != "PROJECT":
            return text
    return ""


def run_local_external(
    *,
    target: str,
    prompt: str,
    providers: Dict[str, Any],
    session_state: Dict[str, Any] | None = None,
    target_order: Optional[Sequence[str]] = None,
    on_output: Callable[[str, str], None] | None = None,
) -> Tuple[str, Dict[str, Any]]:
    """Run a local external CLI provider.

    - Explicit target: try only that provider (no multi-provider fallback).
    - Auto: walk target_order if provided, else DEFAULT_PROVIDER_ORDER among
      configured providers; skip disabled/unavailable and continue when the
      failure looks like provider-unavailable.
    """
    requested_target = normalize_provider_name(target or "auto") or "auto"
    attempted_targets: List[str] = []

    if requested_target == "auto":
        if target_order:
            ordered_targets = [
                normalize_provider_name(name)
                for name in target_order
                if str(name or "").strip()
            ]
        else:
            ordered_targets = [
                name
                for name in DEFAULT_PROVIDER_ORDER
                if isinstance(providers.get(name), dict)
            ]
    else:
        ordered_targets = [requested_target]

    fallback_result: Dict[str, Any] | None = None
    for provider_name in ordered_targets:
        attempted_targets.append(provider_name)
        cfg = providers.get(provider_name)
        if not isinstance(cfg, dict):
            if requested_target != "auto":
                return provider_name, _provider_error(provider_name, "Provider is not configured.")
            continue
        if cfg.get("enabled") is False:
            if requested_target != "auto":
                return provider_name, _provider_error(provider_name, "Provider is disabled.")
            continue

        runner = _RUNNERS.get(provider_name)
        if runner is None:
            if requested_target != "auto":
                return provider_name, _provider_error(provider_name, "Provider adapter is unavailable.")
            continue

        with workspace_run_gate(_provider_workspace_dir(cfg, session_state)):
            result = runner(
                prompt=prompt,
                provider_cfg=cfg,
                session_state=session_state,
                on_output=on_output,
            )
        if result.get("success"):
            return provider_name, result

        if fallback_result is None:
            fallback_result = result

        if requested_target != "auto":
            return provider_name, result

        if not _is_provider_unavailable(result):
            return provider_name, result

    if fallback_result is not None:
        return attempted_targets[0] if attempted_targets else requested_target, fallback_result
    return requested_target, _provider_error(
        requested_target or "auto",
        "No enabled external provider is available.",
    )


def _provider_error(target: str, message: str) -> Dict[str, Any]:
    return {
        "success": False,
        "message": message,
        "steps": [],
        "source": f"delegate_agent.{target or 'external'}",
        "result": {
            "target": target,
        },
    }


def _is_provider_unavailable(result: Dict[str, Any]) -> bool:
    payload = result.get("result") if isinstance(result.get("result"), dict) else {}
    if payload.get("missing_env"):
        return True
    if int(payload.get("returncode") or 0) == -1:
        return True
    message = str(result.get("message") or "").lower()
    return "invoke failed" in message or "disabled" in message
