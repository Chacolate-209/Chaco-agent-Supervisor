from __future__ import annotations

import json
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.core.main_manager import daily_relation_extractor as daily_module
from server.app.core_tool.core.main_manager.daily_relation_extractor import DailyRelationExtractor


def main() -> None:
    extractor = DailyRelationExtractor()
    original_chat_llm = daily_module.Chat_llm
    daily_module.Chat_llm = lambda **_kwargs: json.dumps(  # type: ignore[assignment]
        {
            "facts": [
                {
                    "domain": "preference",
                    "text": "用户要求交付前必须完成可用性验证。",
                    "evidence": "以后交付前都要先验证",
                    "subject": "用户",
                    "entities": [
                        {"name": "用户", "description": "当前系统使用者"}
                    ],
                },
                {
                    "domain": "resource",
                    "text": "用户后续需要回看位于 D:/docs/验收规范.md 的验收规范。",
                    "evidence": "验收规范后面还要用",
                    "subject": "用户",
                    "entities": [
                        {"name": "用户", "description": "当前系统使用者"},
                        {"name": "验收规范", "description": "用户需要复用的交付资料"}
                    ],
                },
            ]
        },
        ensure_ascii=False,
    )
    try:
        facts = extractor._build_semantic_facts(
            "2026-10-28",
            "single_user",
            "fact-first-daily",
            [
                {
                    "timestamp": "2026-10-28T09:00:00",
                    "user_input": "以后交付前都要先验证。验收规范后面还要用。",
                    "assistant_response": "知道了。",
                }
            ],
            [],
            {"topic": "交付习惯", "summary": "记录长期交付约束和资料线索"},
            episode_id=88,
        )
    finally:
        daily_module.Chat_llm = original_chat_llm

    if len(facts) != 2:
        raise AssertionError(f"expected two facts, got {facts!r}")
    constraint, resource = facts
    if constraint.get("fact_type") != "fact" or constraint.get("memory_domain") != "preference":
        raise AssertionError(f"fact-first normalization failed: {constraint!r}")
    if constraint.get("memory_role") != "constraint":
        raise AssertionError(f"program-side role inference failed: {constraint!r}")
    if constraint.get("entity_mentions") != [
        {"name": "用户", "description": "当前系统使用者", "aliases": []}
    ]:
        raise AssertionError(f"entity descriptions were lost: {constraint!r}")
    if resource.get("memory_domain") != "resource":
        raise AssertionError(f"resource domain was lost: {resource!r}")
    if resource.get("entity_refs") != ["用户", "验收规范"]:
        raise AssertionError(f"entity refs were not derived from mentions: {resource!r}")

    print("daily_relation_extractor fact-first memory chain test passed")


if __name__ == "__main__":
    main()
