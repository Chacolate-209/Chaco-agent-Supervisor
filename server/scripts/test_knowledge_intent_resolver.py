from __future__ import annotations

import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.knowledge_agent.intent_resolver import (
    IntentResolution,
    MemoryIntentResolver,
)


def assert_equal(name: str, actual, expected) -> None:
    if actual != expected:
        raise AssertionError(f"{name}: expected {expected!r}, got {actual!r}")


def make_resolver() -> tuple[MemoryIntentResolver, tempfile.TemporaryDirectory[str]]:
    temp_dir = tempfile.TemporaryDirectory()
    resolver = MemoryIntentResolver()
    resolver._state_file = str(Path(temp_dir.name) / "intent_state.json")
    return resolver, temp_dir


def test_short_follow_up_inherits_recent_intent() -> None:
    resolver, temp_dir = make_resolver()
    try:
        state_key = resolver._resolve_state_key(session_id="session-a", conversation_id="conv-a")
        resolver._remember(
            state_key,
            "之前说过什么",
            IntentResolution(
                intent_hint="episode_recall",
                confidence=0.82,
                source="seed",
            ),
        )

        result = resolver.resolve("然后呢", session_id="session-a", conversation_id="conv-a")
        assert_equal("follow_up_inherits_intent", result.intent_hint, "episode_recall")
        assert_equal("follow_up_uses_session_carry", result.source, "session_carry")
    finally:
        temp_dir.cleanup()


def test_explicit_short_query_overrides_carried_intent_with_rule_match() -> None:
    resolver, temp_dir = make_resolver()
    try:
        state_key = resolver._resolve_state_key(session_id="session-b", conversation_id="conv-b")
        resolver._remember(
            state_key,
            "之前说过什么",
            IntentResolution(
                intent_hint="episode_recall",
                confidence=0.82,
                source="seed",
            ),
        )

        result = resolver.resolve("喜欢什么", session_id="session-b", conversation_id="conv-b")
        assert_equal("explicit_short_query_prefers_rule_intent", result.intent_hint, "fact_recall")
        assert_equal("explicit_short_query_uses_rule", result.source, "rule")
    finally:
        temp_dir.cleanup()


def test_time_query_overrides_carried_intent_with_rule_match() -> None:
    resolver, temp_dir = make_resolver()
    try:
        state_key = resolver._resolve_state_key(session_id="session-c", conversation_id="conv-c")
        resolver._remember(
            state_key,
            "先前回顾",
            IntentResolution(
                intent_hint="episode_recall",
                confidence=0.82,
                source="seed",
            ),
        )

        result = resolver.resolve("上周呢", session_id="session-c", conversation_id="conv-c")
        assert_equal("time_query_prefers_timeline_rule", result.intent_hint, "episode_recall")
        assert_equal("time_query_uses_rule", result.source, "rule")
    finally:
        temp_dir.cleanup()


def test_life_data_query_uses_life_data_intent() -> None:
    resolver, temp_dir = make_resolver()
    try:
        result = resolver.resolve("昨天早餐花了多少钱", session_id="session-d", conversation_id="conv-d")
        assert_equal("life_data_query_intent", result.intent_hint, "life_data_lookup")
        assert_equal("life_data_query_uses_rule", result.source, "rule")
    finally:
        temp_dir.cleanup()


def test_plan_and_relationship_collapse_to_four_intents() -> None:
    resolver, temp_dir = make_resolver()
    try:
        plan = resolver.resolve("提醒我明天交材料", session_id="session-e", conversation_id="conv-e")
        assert_equal("plan_query_intent", plan.intent_hint, "state_followup")
        relation = resolver.resolve("王越和谁一起工作", session_id="session-f", conversation_id="conv-f")
        assert_equal("relationship_query_intent", relation.intent_hint, "fact_recall")
    finally:
        temp_dir.cleanup()


def test_legacy_hints_are_accepted() -> None:
    resolver, temp_dir = make_resolver()
    try:
        old = resolver.resolve(
            "嗯",
            session_id="session-g",
            conversation_id="conv-g",
            explicit_intent_hint="preference_recall",
        )
        assert_equal("legacy_hint_normalized", old.intent_hint, "fact_recall")
        assert_equal("legacy_hint_kept_as_explicit", old.source, "explicit")
    finally:
        temp_dir.cleanup()


def main() -> None:
    test_short_follow_up_inherits_recent_intent()
    test_explicit_short_query_overrides_carried_intent_with_rule_match()
    test_time_query_overrides_carried_intent_with_rule_match()
    test_life_data_query_uses_life_data_intent()
    test_plan_and_relationship_collapse_to_four_intents()
    test_legacy_hints_are_accepted()
    print("knowledge intent resolver tests passed")


if __name__ == "__main__":
    main()
