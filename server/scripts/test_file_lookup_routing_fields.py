"""Regression: concrete file lookup is execution dispatch, not retrieval."""

from __future__ import annotations

import json
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.core.task_processor import TaskProcessor


def parse_plan(processor: TaskProcessor, plan: dict, user_input: str = "") -> dict:
    query = str(user_input or plan.get("query") or "")
    return processor._parse_llm_response(json.dumps(plan, ensure_ascii=False), query)


def main() -> int:
    processor = TaskProcessor()
    processor.current_selected_skill_ids = []

    assert "file_manage" not in processor.available_tools
    assert "file_agent" not in processor.available_tools

    plan = parse_plan(
        processor,
        {
            "tool": "delegate_agent",
            "operation": "execute",
            "delivery_mode": "user_visible",
            "ui_event": "file_lookup_result",
            "query": "查找可打开的机器人论文 PDF 归档文件",
            "package": {
                "title": "查找机器人论文",
                "functional_scope": "仓库资料定位",
                "user_goal": "找到可打开的机器人论文 PDF",
                "requirements": ["只定位已有文件"],
                "materials": [],
                "deliverables": ["候选文件路径"],
                "success_criteria": ["返回存在的路径"],
                "constraints": [],
            },
        },
    )
    assert plan.get("tool") == "delegate_agent", plan
    assert plan.get("operation") == "execute", plan
    assert "delivery_mode" not in plan, plan
    assert "ui_event" not in plan, plan
    params = dict(plan.get("params") or {})
    assert set(params).issubset({"query", "operation", "package", "package_id"}), params
    assert params.get("operation") == "execute", params

    # The guardrail validates the model envelope but no longer performs
    # keyword-based semantic rerouting. The prompt owns this distinction.
    mistaken_retrieval = parse_plan(
        processor,
        {
            "tool": "retrieve_context",
            "query": "帮我查找并打开机器人论文 PDF 文件",
            "source": "knowledge",
        },
        "帮我查找并打开机器人论文 PDF 文件",
    )
    assert mistaken_retrieval.get("tool") == "retrieve_context", mistaken_retrieval
    assert mistaken_retrieval.get("source") == "knowledge", mistaken_retrieval

    retrieval = parse_plan(
        processor,
        {
            "tool": "retrieve_context",
            "query": "从已加入知识库的销售制度中回答审批条件",
            "source": "knowledge",
            "file_mode": "location",
            "delivery_mode": "user_visible",
            "ui_event": "file_lookup_result",
        },
    )
    assert retrieval.get("tool") == "retrieve_context", retrieval
    assert retrieval.get("source") == "knowledge", retrieval
    assert "file_mode" not in retrieval, retrieval
    assert "delivery_mode" not in retrieval, retrieval
    assert "ui_event" not in retrieval, retrieval
    assert retrieval.get("params") == {
        "query": "从已加入知识库的销售制度中回答审批条件",
        "source": "knowledge",
    }, retrieval

    print("test_file_lookup_routing_fields: ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
