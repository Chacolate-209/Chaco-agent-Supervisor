"""Execution-time memory context follows the current task-package path."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.knowledge_agent import lightweight_context


def main() -> None:
    original_db = lightweight_context.db_manager

    class FakeDb:
        @staticmethod
        def list_semantic_facts(**_kwargs):
            return [
                {
                    "id": 1,
                    "memory_id": "work-pref",
                    "subject": "用户",
                    "text": "复杂任务先确认验收标准",
                    "memory_role": "preference",
                    "memory_domain": "preference",
                    "status": "confirmed",
                    "source_type": "user_message",
                    "evidence_origin": "user",
                    "score": 0.8,
                    "keyword_overlap": 0.4,
                },
                {
                    "id": 2,
                    "memory_id": "life-pref",
                    "subject": "用户",
                    "text": "早餐偏好清淡",
                    "memory_role": "preference",
                    "memory_domain": "event",
                    "status": "confirmed",
                    "score": 0.9,
                    "keyword_overlap": 0.8,
                },
            ]

        @staticmethod
        def query_semantic_facts(*_args, **_kwargs):
            return []

    lightweight_context.db_manager = FakeDb()  # type: ignore[assignment]
    try:
        context = lightweight_context.build_lightweight_memory_context("复杂任务交付")
        rendered = lightweight_context.render_lightweight_memory_context(context)
    finally:
        lightweight_context.db_manager = original_db

    assert "复杂任务先确认验收标准" in rendered, rendered
    assert "早餐偏好清淡" not in rendered, rendered
    assert any(item.get("memory_id") == "work-pref" for item in context["memory_refs"]), context
    print("task package lightweight memory selection passed")


if __name__ == "__main__":
    main()
