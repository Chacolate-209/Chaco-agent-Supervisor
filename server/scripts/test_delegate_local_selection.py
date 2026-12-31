"""Unit tests for Slice 3: local CLI selection via capability-registry brief.

Avoids full app import (dotenv/requests) by loading modules via importlib stubs.
"""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path
from typing import Any, Dict, List


REPO_ROOT = Path(__file__).resolve().parents[2]


def _ensure_pkg(name: str) -> types.ModuleType:
    if name in sys.modules:
        return sys.modules[name]
    mod = types.ModuleType(name)
    mod.__path__ = []  # type: ignore[attr-defined]
    sys.modules[name] = mod
    return mod


def _load(mod_name: str, relative_path: str) -> Any:
    path = REPO_ROOT / relative_path
    spec = importlib.util.spec_from_file_location(mod_name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {mod_name} from {path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


def _bootstrap() -> Dict[str, Any]:
    for pkg in (
        "server",
        "server.app",
        "server.app.core_tool",
        "server.app.core_tool.core",
        "server.app.core_tool.capability_registry",
        "server.app.core_tool.delegate_agent",
        "server.app.core_tool.delegate_agent.adapters",
    ):
        _ensure_pkg(pkg)

    adapters = sys.modules["server.app.core_tool.delegate_agent.adapters"]
    adapters.run_claude = lambda **_k: {"success": False, "message": "stub", "result": {}}  # type: ignore[attr-defined]
    adapters.run_codex = lambda **_k: {"success": False, "message": "stub", "result": {}}  # type: ignore[attr-defined]
    adapters.run_opencode = lambda **_k: {"success": False, "message": "stub", "result": {}}  # type: ignore[attr-defined]
    adapters.run_antigravity = lambda **_k: {"success": False, "message": "stub", "result": {}}  # type: ignore[attr-defined]
    adapters.run_deepseek_harness = lambda **_k: {"success": False, "message": "stub", "result": {}}  # type: ignore[attr-defined]
    adapters.run_qwen = lambda **_k: {"success": False, "message": "stub", "result": {}}  # type: ignore[attr-defined]
    adapters.run_github_copilot = lambda **_k: {"success": False, "message": "stub", "result": {}}  # type: ignore[attr-defined]
    adapters.run_cursor_agent = lambda **_k: {"success": False, "message": "stub", "result": {}}  # type: ignore[attr-defined]
    adapters.run_kiro = lambda **_k: {"success": False, "message": "stub", "result": {}}  # type: ignore[attr-defined]
    adapters.run_hermes = lambda **_k: {"success": False, "message": "stub", "result": {}}  # type: ignore[attr-defined]

    rank = _load(
        "server.app.core_tool.capability_registry.rank",
        "server/app/core_tool/capability_registry/rank.py",
    )
    _load(
        "server.app.core_tool.core.workspace_gate",
        "server/app/core_tool/core/workspace_gate.py",
    )
    _load(
        "server.app.core_tool.delegate_agent.providers",
        "server/app/core_tool/delegate_agent/providers.py",
    )
    external = _load(
        "server.app.core_tool.delegate_agent.external",
        "server/app/core_tool/delegate_agent/external.py",
    )
    selection = _load(
        "server.app.core_tool.delegate_agent.local_selection",
        "server/app/core_tool/delegate_agent/local_selection.py",
    )
    return {"rank": rank, "external": external, "selection": selection}


def _sample_brief_items() -> List[Dict[str, Any]]:
    return [
        {
            "id": "cli.claude.local",
            "kind": "cli_agent",
            "selectable": True,
            "preference_rank": 20,
            "suitable_for": "本机编程与代码审查、带 skills 的专项流程",
            "not_suitable_for": "纯闲聊",
            "tags": ["review", "coding"],
            "capabilities": [{"name": "review", "description": "代码审查"}],
            "ref": {"target": "claude"},
        },
        {
            "id": "cli.codex.local",
            "kind": "cli_agent",
            "selectable": True,
            "preference_rank": 10,
            "suitable_for": "本机代码修改、仓库内实现与调试",
            "not_suitable_for": "纯闲聊",
            "tags": ["coding"],
            "capabilities": [{"name": "implement", "description": "写代码实现补丁"}],
            "ref": {"target": "codex"},
        },
    ]


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def test_rank_prefers_suitable_for_match(mods: Dict[str, Any]) -> None:
    rank = mods["rank"]
    items = _sample_brief_items()
    review = rank.rank_cli_brief_items("请做一次代码审查", items)
    _assert(review and review[0]["target"] == "claude", f"review should prefer claude: {review}")
    _assert(int(review[0]["score"]) > 1, f"review score should be strong: {review[0]}")

    impl = rank.rank_cli_brief_items("修这个 bug 并实现补丁", items)
    _assert(impl and impl[0]["target"] == "codex", f"impl should prefer codex: {impl}")
    _assert(int(impl[0]["score"]) > 1, f"impl score should be strong: {impl[0]}")

    weak = rank.rank_cli_brief_items("hello world", items)
    _assert(all(int(row["score"]) <= 1 for row in weak), f"weak task should stay at base: {weak}")


def test_resolve_auto_uses_brief_then_default(mods: Dict[str, Any]) -> None:
    selection = mods["selection"]
    providers = {
        "codex": {"enabled": True},
        "claude": {"enabled": True},
        "opencode": {"enabled": False},
    }
    items = _sample_brief_items()

    order, meta = selection.resolve_local_provider_order(
        task_text="请做一次代码审查",
        providers=providers,
        brief_items=items,
        requested_target="auto",
    )
    _assert(order[0] == "claude", f"expected claude first, got {order}")
    _assert(meta["source"] == "capability_registry_brief", meta)
    _assert(meta["selected_capability_id"] == "cli.claude.local", meta)
    _assert("brief match" in str(meta.get("selection_reason") or ""), meta)
    # Fallback chain still includes other enabled providers.
    _assert("codex" in order, order)
    _assert("opencode" not in order, order)

    order2, meta2 = selection.resolve_local_provider_order(
        task_text="hello",
        providers=providers,
        brief_items=items,
        requested_target="auto",
    )
    _assert(order2 == ["codex", "claude"], f"default order expected, got {order2}")
    _assert(meta2["source"] == "default_provider_order", meta2)


def test_explicit_target_wins(mods: Dict[str, Any]) -> None:
    selection = mods["selection"]
    providers = {"codex": {"enabled": True}, "claude": {"enabled": True}}
    order, meta = selection.resolve_local_provider_order(
        task_text="请做一次代码审查",
        providers=providers,
        brief_items=_sample_brief_items(),
        requested_target="codex",
    )
    _assert(order == ["codex"], order)
    _assert(meta["source"] == "explicit_target", meta)
    _assert("user requested" in str(meta.get("selection_reason") or ""), meta)


def test_auto_skips_known_unavailable_provider(mods: Dict[str, Any]) -> None:
    selection = mods["selection"]
    providers = {
        "codex": {"enabled": True},
        "claude": {"enabled": True},
        "opencode": {"enabled": True},
    }
    status = {
        "codex": {"callable": False},
        "claude": {"callable": True},
        "opencode": {"callable": False},
    }
    order, meta = selection.resolve_local_provider_order(
        task_text="hello",
        providers=providers,
        brief_items=_sample_brief_items(),
        requested_target="auto",
        provider_status=status,
    )
    _assert(order == ["claude"], (order, meta))
    _assert(meta.get("unavailable_targets") == ["codex", "opencode"], meta)

    # An explicit user choice is preserved so the adapter can return a precise
    # provider-specific error instead of silently switching identities.
    explicit, explicit_meta = selection.resolve_local_provider_order(
        task_text="hello",
        providers=providers,
        brief_items=_sample_brief_items(),
        requested_target="codex",
        provider_status=status,
    )
    _assert(explicit == ["codex"], (explicit, explicit_meta))


def test_draft_or_unselectable_not_used_as_strong_match(mods: Dict[str, Any]) -> None:
    selection = mods["selection"]
    providers = {"codex": {"enabled": True}, "claude": {"enabled": True}}
    items = _sample_brief_items()
    for item in items:
        item["selectable"] = False
    order, meta = selection.resolve_local_provider_order(
        task_text="请做一次代码审查",
        providers=providers,
        brief_items=items,
        requested_target="auto",
    )
    _assert(meta["source"] == "default_provider_order", meta)
    _assert(order[0] == "codex", order)


def test_run_local_external_respects_target_order(mods: Dict[str, Any]) -> None:
    external = mods["external"]
    providers = {
        "codex": {"enabled": True},
        "claude": {"enabled": True},
    }
    external._RUNNERS = {
        "codex": lambda **_k: {
            "success": False,
            "message": "invoke failed",
            "result": {"missing_env": True},
        },
        "claude": lambda **_k: {"success": True, "message": "ok", "result": {}},
        "opencode": lambda **_k: {"success": False, "message": "x", "result": {}},
    }
    name, result = external.run_local_external(
        target="auto",
        prompt="hi",
        providers=providers,
        target_order=["claude", "codex"],
    )
    _assert(name == "claude" and result.get("success") is True, (name, result))

    # Explicit target never falls back across providers.
    name2, result2 = external.run_local_external(
        target="codex",
        prompt="hi",
        providers=providers,
        target_order=["claude", "codex"],
    )
    _assert(name2 == "codex" and result2.get("success") is False, (name2, result2))


def main() -> None:
    mods = _bootstrap()
    test_rank_prefers_suitable_for_match(mods)
    test_resolve_auto_uses_brief_then_default(mods)
    test_explicit_target_wins(mods)
    test_auto_skips_known_unavailable_provider(mods)
    test_draft_or_unselectable_not_used_as_strong_match(mods)
    test_run_local_external_respects_target_order(mods)
    print("test_delegate_local_selection: ALL PASS")


if __name__ == "__main__":
    main()
