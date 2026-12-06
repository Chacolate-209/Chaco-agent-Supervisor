from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.core.task_processor import TaskProcessor


class FakeDataManager:
    def __init__(self) -> None:
        self.rows: List[Dict[str, Any]] = []

    def add_data(self, data: Any, data_type: str, source: str, metadata: Dict[str, Any] | None = None) -> int:
        self.rows.append(
            {
                "data": data,
                "data_type": data_type,
                "source": source,
                "metadata": dict(metadata or {}),
            }
        )
        return len(self.rows)


def build_processor() -> TaskProcessor:
    processor = TaskProcessor.__new__(TaskProcessor)
    processor.data_manager = FakeDataManager()
    processor._get_context_block_ids = lambda: []
    processor._get_context_file_names = lambda: []
    return processor


def sample_topic_payload(intent: str) -> Dict[str, Any]:
    return {
        "enabled": True,
        "intent": intent,
        "profile_id": "ai-industry-daily",
        "entity": "OpenAI",
        "date": "2026-06-06",
        "results": [
            {
                "source_layer": "topic_news_article",
                "score": 1.2,
                "profile_id": "ai-industry-daily",
                "date": "2026-06-06",
                "title": "OpenAI launches a new product",
                "text": "OpenAI launched a new product for developers.",
            }
        ],
        "warnings": [],
        "summary": "专题资料命中 1 条。",
        "result_count": 1,
        "file_names": [],
    }


def main() -> int:
    local_only = build_processor()
    local_only._collect_topic_materials_for_web = lambda *, query, params: sample_topic_payload("past_collected")

    def fail_web_search(task_plan: Dict[str, Any], user_input: str) -> Dict[str, Any]:
        raise AssertionError("past_collected topic lookup should not call external web search")

    local_only._web_search = fail_web_search
    local_result = local_only._web_collect(
        {"params": {"query": "之前看过的 OpenAI 那条资料", "mode": "collect"}},
        "之前看过的 OpenAI 那条资料",
    )
    local_payload = local_result.get("result") if isinstance(local_result.get("result"), dict) else {}
    if local_payload.get("source_mode") != "local_topic_only":
        raise AssertionError(f"expected local_topic_only, got {local_result}")
    if local_result.get("source") != "web_capability":
        raise AssertionError(f"expected web_capability source, got {local_result}")

    combined = build_processor()
    combined._collect_topic_materials_for_web = lambda *, query, params: sample_topic_payload("latest")
    web_called = {"value": False}

    def fake_web_search(task_plan: Dict[str, Any], user_input: str) -> Dict[str, Any]:
        web_called["value"] = True
        return {
            "success": True,
            "message": "外部资料收集完成。",
            "steps": [],
            "source": "web_search",
            "result": {"answer": "外部资料摘要。"},
        }

    combined._web_search = fake_web_search
    combined_result = combined._web_collect(
        {"params": {"query": "OpenAI 最新进展", "mode": "collect"}},
        "OpenAI 最新进展",
    )
    combined_payload = combined_result.get("result") if isinstance(combined_result.get("result"), dict) else {}
    if not web_called["value"]:
        raise AssertionError("latest topic lookup should call external web search")
    if combined_payload.get("source_mode") != "local_topic_plus_external":
        raise AssertionError(f"expected combined source mode, got {combined_result}")
    if "topic_materials" not in combined_payload or "web_result" not in combined_payload:
        raise AssertionError(f"combined payload missing source parts: {combined_payload}")

    print("web collect topic source tests passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
