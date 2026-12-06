"""CLI provider command templates are internally consistent and renderable."""

from __future__ import annotations

import re
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.delegate_agent.adapters.common import render_command_args
from server.app.core_tool.delegate_agent.adapters.terminal_protocol import collect_protocol_texts, uses_json_protocol
from server.app.core_tool.delegate_agent.config import DEFAULT_CONFIG, DelegateAgentConfigStore
from server.app.core_tool.delegate_agent.providers import LOCAL_CLI_PROVIDERS, normalize_provider_id


def assert_true(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def test_templates_render_and_resume_is_separate() -> None:
    providers = DEFAULT_CONFIG["providers"]
    for provider in LOCAL_CLI_PROVIDERS:
        cfg = providers.get(provider)
        assert_true(isinstance(cfg, dict), f"{provider}: missing default config")
        first = str(cfg.get("commandTemplate") or "").strip()
        resume = str(cfg.get("resumeCommandTemplate") or "").strip()
        assert_true(first, f"{provider}: commandTemplate is empty")
        assert_true(resume, f"{provider}: resumeCommandTemplate is empty")
        assert_true("{SESSION_ID}" not in first, f"{provider}: first run must not require a session id")
        assert_true("{SESSION_ID}" in resume, f"{provider}: resume template lost the session id")
        assert_true(str(cfg.get("sessionStrategy") or "") == "native_resume", f"{provider}: sessionStrategy")

        args, stdin_text = render_command_args(
            first,
            prompt="请回答 ok",
            schema={"type": "object"},
            session_id="",
            extra_vars={"WORKSPACE_DIR": "C:/ws", "THREAD_DIR": "C:/thread"},
        )
        assert_true(bool(args), f"{provider}: first template rendered no args")
        assert_true(args[0] == first.split()[0], f"{provider}: binary position changed: {args[:2]}")
        leftovers = [token for token in args if re.search(r"\{[A-Z_]+\}", token)]
        assert_true(not leftovers, f"{provider}: unresolved placeholders: {leftovers}")
        if "{PROMPT_STDIN}" in first:
            assert_true(stdin_text == "请回答 ok", f"{provider}: prompt was not piped to stdin")
        else:
            assert_true(any("请回答 ok" in token for token in args), f"{provider}: prompt missing from argv")

        resume_args, _ = render_command_args(
            resume,
            prompt="继续",
            schema={"type": "object"},
            session_id="session-demo",
            extra_vars={"WORKSPACE_DIR": "C:/ws", "THREAD_DIR": "C:/thread"},
        )
        assert_true("session-demo" in resume_args or "session-demo" in " ".join(resume_args), f"{provider}: resume session id missing")


def test_provider_aliases() -> None:
    assert_true(normalize_provider_id("dsh") == "deepseek_harness", "dsh alias")
    assert_true(normalize_provider_id("qwen-code") == "qwen", "qwen alias")
    assert_true(normalize_provider_id("hermes-agent") == "hermes", "hermes alias")


def test_hermes_stream_json_is_parsed() -> None:
    args, _ = render_command_args(
        DEFAULT_CONFIG["providers"]["hermes"]["commandTemplate"],
        prompt="你好",
        schema={},
    )
    assert_true(uses_json_protocol(args, "hermes"), "hermes --format stream-json was not detected")
    events = [
        {"type": "text", "text": "你好"},
        {"type": "result", "session_id": "hermes-session-1", "exit_code": 0, "text": "你好"},
    ]
    texts = collect_protocol_texts("hermes", events)
    assert_true(texts == ["你好"], f"hermes protocol text parsing failed: {texts}")


def test_enabled_providers_are_the_scheduler_list() -> None:
    providers = {name: {"enabled": False} for name in LOCAL_CLI_PROVIDERS}
    providers["hermes"]["enabled"] = True
    providers["codex"]["enabled"] = True
    merged = DelegateAgentConfigStore._merge_default({"providers": providers})
    assert_true(
        merged["policy"]["schedulableProviders"] == ["codex", "hermes"],
        f"scheduler list does not mirror enabled providers: {merged['policy']['schedulableProviders']}",
    )


def main() -> int:
    test_templates_render_and_resume_is_separate()
    test_provider_aliases()
    test_hermes_stream_json_is_parsed()
    test_enabled_providers_are_the_scheduler_list()
    print("cli provider config tests passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
