"""Focused regressions for manual knowledge retrieval and scheduler scope."""

from __future__ import annotations

import sys
from pathlib import Path
from types import MethodType
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.agent_toolkit.agent.prompts.base import BASE_SYSTEM_PROMPT
from server.app.core_tool.core.task_processor import TaskProcessor
from server.app.core_tool.core.task_io import get_core_tool_keys
from server.app.core_tool.delegate_agent.schedule import resolve_executor
from server.app.core_tool.delegate_agent.toolkit_runner import build_toolkit_runtime_context
from server.app.data_context.data_manager import DataManager


def main() -> int:
    processor = TaskProcessor.__new__(TaskProcessor)
    processor.data_manager = DataManager(
        llm=lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("summary llm must not run")
        )
    )

    def fake_memory(self, task_plan, user_input):
        del task_plan, user_input
        return {
            "success": True,
            "message": "memory ok",
            "result": {
                "data_block_ids": [11],
                "retrieved_items": [{"text": "prefers concise slides"}],
            },
        }

    processor._search_knowledge = MethodType(fake_memory, processor)
    knowledge_payload = {
        "query": "memory design",
        "query_plan": {
            "question": "memory design",
            "queries": ["memory design"],
            "keywords": ["memory", "design"],
        },
        "hits": [
            {
                "path": "library/memory-design.md",
                "name": "memory-design.md",
                "chunk_id": "library/memory-design.md#0",
                "text": "The memory design keeps source text.",
                "score": 1.0,
            }
        ],
        "enrolled_file_count": 1,
    }
    with patch(
        "server.app.core_tool.file.manual_knowledge_base.manual_knowledge_base.search",
        return_value=knowledge_payload,
    ):
        result = processor._retrieve_context(
            {
                "tool": "retrieve_context",
                "params": {"query": "memory design", "source": "both"},
            },
            "memory design",
        )

    assert result["success"] is True, result
    payload = result["result"]
    assert payload["requested_source"] == "both", payload
    assert set(payload["sources"]) == {"memory", "knowledge"}, payload
    assert len(payload["retrieved_items"]) == 2, payload
    knowledge_ids = payload["source_block_ids"]["knowledge"]
    assert len(knowledge_ids) == 1, payload
    block = processor.data_manager.get_block(knowledge_ids[0])
    assert block is not None
    assert "The memory design keeps source text." in str(block.data), block
    assert "知识库查询「memory design」" in block.summary, block.summary
    assert "memory-design.md" in block.summary, block.summary

    params = processor._build_internal_params(
        {
            "tool": "retrieve_context",
            "source": "knowledge",
            "query": "selected source text",
        },
        "selected source text",
    )
    assert params == {"query": "selected source text", "source": "knowledge"}, params
    kind, meta = resolve_executor(task_text="生成报告", requested_target="auto")
    assert kind == "cli" and meta.get("cli_admission") is True, (kind, meta)
    assert "轻量文件工具" in BASE_SYSTEM_PROMPT
    assert "search_warehouse" in BASE_SYSTEM_PROMPT
    core_tools = set(get_core_tool_keys())
    assert "file_system---search_warehouse" in core_tools, core_tools
    assert "file_system---move_into_workspace" in core_tools, core_tools
    assert "file_system---write_file" in core_tools, core_tools
    assert "file_system---delete_path" in core_tools, core_tools
    assert "shell---execute_single" not in core_tools, core_tools
    runtime = build_toolkit_runtime_context(
        base_context={
            "allowed_tool_keys": ["file_system---*", "shell---execute_single", "py---run"]
        }
    )
    assert set(runtime["allowed_tool_keys"]) == core_tools, runtime

    print("test_unified_retrieval_and_native_scope: ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
