from __future__ import annotations

import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.agent_toolkit.agent.llm_agent import LLMAgent


class _UnusedLLM:
    pass


def main() -> None:
    agent = LLMAgent(
        llm=_UnusedLLM(),
        work_dir=str(REPO_ROOT / ".tmp" / "agent-toolkit-context-defaults"),
        selected_skill_ids=["presentations"],
        inline_skill_ids=["inline-demo"],
        skill_runtime_context={"confirmed_task_package": {"title": "demo"}},
    )
    layers = agent._context_state_helper.default_context_layers(query="build slides")
    runtime = layers["runtime_context"]
    assert runtime["selected_skill_ids"] == ["presentations"]
    assert runtime["inline_skill_ids"] == ["inline-demo"]
    assert runtime["fork_skill_ids"] == []
    assert runtime["native_skill_ids"] == []
    agent._context_layers = layers
    agent._context_state_helper.refresh_runtime_context()
    assert agent._context_layers["runtime_context"]["confirmed_task_package"] == {
        "title": "demo"
    }
    print("agent toolkit context defaults tests passed")


if __name__ == "__main__":
    main()
