"""Deterministic parser contracts for the Workbench CLI providers.

These fixtures do not spawn a CLI.  They lock the event shapes each adapter
relies on, so a provider upgrade that changes its JSON protocol fails here
before it becomes an empty assistant message in the UI.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server.app.core_tool.delegate_agent.adapters.terminal_protocol import (  # noqa: E402
    collect_protocol_texts,
    decode_json_values,
    uses_json_protocol,
)
from server.app.core_tool.delegate_agent.adapters.deepseek_harness_cli import _parse_outcome  # noqa: E402


def _texts(provider: str, stdout: str) -> str:
    return "\n".join(collect_protocol_texts(provider, decode_json_values(stdout)))


def main() -> int:
    checks = 0

    # 1. Mixed log lines before a JSON event must not hide the event.
    mixed = 'warning: something noisy\n{"type":"item.completed","item":{"type":"agent_message","text":"codex ok"}}'
    decoded = decode_json_values(mixed)
    assert len(decoded) == 1, decoded
    assert "codex ok" in _texts("codex", mixed)
    checks += 1

    cases = [
        (
            "codex",
            '{"type":"item.completed","item":{"type":"agent_message","text":"codex answer"}}',
            "codex answer",
        ),
        (
            "claude",
            '{"type":"result","result":"claude answer"}',
            "claude answer",
        ),
        (
            "opencode",
            '{"type":"text","part":{"text":"opencode answer"}}',
            "opencode answer",
        ),
        (
            "antigravity",
            '{"type":"message","role":"assistant","content":"antigravity answer"}',
            "antigravity answer",
        ),
        (
            "deepseek_harness",
            '{"type":"final","text":"dsh answer"}',
            "dsh answer",
        ),
    ]
    for provider, stdout, expected in cases:
        got = _texts(provider, stdout)
        assert expected in got, (provider, got)
        checks += 1

    # 2. DSH keeps the session id and the final text together.
    stdout = "\n".join(
        [
            '{"type":"session","sessionId":"sess-123"}',
            '{"type":"text","text":"intermediate"}',
            '{"type":"final","text":"dsh final"}',
        ]
    )
    session_id, message, _usage, _events, _meta = _parse_outcome(stdout, "")
    assert session_id == "sess-123", session_id
    assert message == "dsh final", message
    checks += 1

    # 3. CLI args that ask for JSON are recognized as protocol mode.
    assert uses_json_protocol(["codex", "exec", "--json"], "codex")
    assert uses_json_protocol(["claude", "-p", "--output-format", "stream-json"], "claude")
    assert uses_json_protocol(["opencode", "run", "--format", "json"], "opencode")
    checks += 1

    # 4. A provider that switches to plain text must still be readable.
    plain = "\n".join(collect_protocol_texts("codex", ["plain text from a future CLI"]))
    assert "plain text from a future CLI" in plain, plain
    checks += 1

    print(f"OK: {checks} Workbench CLI parser contract checks")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
