"""Group-consult regression: 1-4 scheduler CLIs receive the same question."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.delegate_agent import consultation


PROVIDERS = {
    "codex": {"enabled": True, "roleTags": ["代码实现"]},
    "claude": {"enabled": True, "roleTags": ["文档写作"]},
}


def _installs():
    return {
        "codex": {"detected": True, "binary_available": True},
        "claude": {"detected": True, "binary_available": True},
    }


def _fake_consult(*, task, request, context, providers, confirmed_task_package, current_context_guardrails):
    provider = str(context.get("consultant_provider") or "")
    assert request.get("consult_kind") == "bid"
    assert task == "make a research deck"
    return {
        "success": True,
        "message": f"结论：{provider} 可以承担。\n方案要点：先拆结构。",
        "result": {},
    }


def _fake_long(*, task, request, context, providers, confirmed_task_package, current_context_guardrails):
    return {"success": True, "message": "字" * 5000, "result": {}}


def test_output_caps() -> None:
    providers = {name: {"enabled": True} for name in ("codex", "claude", "opencode", "qwen")}
    installs = {name: {"detected": True, "binary_available": True} for name in providers}
    with (
        patch.object(consultation, "detect_cli_installs", lambda: installs),
        patch.object(consultation, "run_consultation", _fake_long),
    ):
        result = consultation.run_bidding(
            task="long",
            request={},
            context={"conversation_id": "supervisor-a"},
            providers=providers,
            confirmed_task_package={},
        )
    assert result.get("success") is True, result
    bids = (result.get("result") or {}).get("bids") or []
    assert len(bids) == 4, bids
    for bid in bids:
        assert len(bid["content"]) <= consultation.MAX_BID_OUTPUT_CHARS
    assert len(result["message"]) <= consultation.MAX_BID_TOTAL_CHARS + 40


def main() -> None:
    with (
        patch.object(consultation, "detect_cli_installs", _installs),
        patch.object(consultation, "run_consultation", _fake_consult),
    ):
        result = consultation.run_bidding(
            task="make a research deck",
            request={"participants": ["opencode"]},  # ignored: no second consultation list
            context={"conversation_id": "supervisor-a"},
            providers=PROVIDERS,
            confirmed_task_package={"user_goal": "make a research deck"},
        )
    assert result.get("success") is True, result
    payload = result.get("result") or {}
    assert payload.get("consult_kind") == "bid", payload
    assert payload.get("session_policy") == "project_provider_persistent_consultation", payload
    bids = payload.get("bids") or []
    assert len(bids) == 2, bids
    by_provider = {item["provider"]: item for item in bids}
    # The consultation contract is plain text; the answer is passed through and
    # must not be guessed back into JSON fields.
    assert "codex 可以承担" in by_provider["codex"]["content"]
    assert "claude 可以承担" in by_provider["claude"]["content"]
    assert by_provider["claude"]["approach"].startswith("结论")
    assert "strengths" not in by_provider["codex"]
    assert "risk" not in json.dumps(bids, ensure_ascii=False).lower()
    test_output_caps()
    print("bidding tests passed")


if __name__ == "__main__":
    main()
