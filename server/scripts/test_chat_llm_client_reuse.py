from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.core import chat_llm


class FakeOpenAI:
    instances: list["FakeOpenAI"] = []

    def __init__(self, *, base_url=None, api_key=None):
        self.base_url = base_url
        self.api_key = api_key
        FakeOpenAI.instances.append(self)


def main() -> int:
    FakeOpenAI.instances = []
    with (
        patch.object(chat_llm, "OpenAI", FakeOpenAI),
        patch.dict(chat_llm._OPENAI_CLIENTS, {}, clear=True),
    ):
        first = chat_llm._get_openai_client(
            base_url="https://api.example.test/v1",
            api_key="key-a",
        )
        second = chat_llm._get_openai_client(
            base_url="https://api.example.test/v1",
            api_key="key-a",
        )
        other = chat_llm._get_openai_client(
            base_url="https://api.example.test/v1",
            api_key="key-b",
        )
        other_base = chat_llm._get_openai_client(
            base_url="https://other.example.test/v1",
            api_key="key-a",
        )
        assert first is second, "same endpoint/key should reuse one OpenAI client"
        assert first is not other, "different API keys need separate clients"
        assert first is not other_base, "different endpoints need separate clients"
        assert len(FakeOpenAI.instances) == 3, len(FakeOpenAI.instances)
    print("chat_llm client reuse tests passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
