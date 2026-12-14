"""上下文预算测试：最近 Block 默认展开，达到 B 后折叠到 A。"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.core.task_processor import TaskProcessor
from server.app.core_tool.core.recent_work_context import ConversationBlockStateStore


def assert_true(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def _processor_with_blocks(count: int = 6, *, consult_last: bool = False):
    processor = TaskProcessor()
    ids = []
    for index in range(count):
        data_type = "consultation" if (consult_last and index == count - 1) else "text"
        ids.append(
            processor.data_manager.add_data(
                f"资料块 {index}：" + "内容" * 120,
                data_type=data_type,
                source="test",
                metadata={"skip_llm_summary": True, "summary_override": f"块{index}"},
            )
        )
    processor._set_context_block_ids(ids)
    processor._checked_context_block_ids = list(ids)
    return processor, ids


def test_budget_folds_bottom_blocks_first() -> None:
    processor, ids = _processor_with_blocks()
    small_budget = 900
    summary, full = processor._fit_context_blocks_to_budget(small_budget)
    kept = list(processor._checked_context_block_ids)
    assert_true(len(kept) < len(ids), "over-budget blocks were not folded")
    assert_true(kept == ids[: len(kept)], "folding did not start from the bottom")
    assert_true(len(summary) + len(full) <= max(small_budget, len(summary)), "block text still exceeds budget")


def test_current_turn_consultation_is_temporarily_pinned() -> None:
    processor, ids = _processor_with_blocks(consult_last=True)
    processor._turn_pinned_block_ids = {ids[-1]}
    summary, full = processor._fit_context_blocks_to_budget(600)
    kept = list(processor._checked_context_block_ids)
    assert_true(ids[-1] in kept, "current-turn consultation block was folded away")
    assert_true(len(kept) < len(ids), "nothing was folded")


def test_next_turn_selects_relevant_summaries_and_only_opens_explicit_blocks() -> None:
    processor, ids = _processor_with_blocks(consult_last=True)
    processor._checked_context_block_ids = []
    summary, full = processor._fit_context_blocks_to_budget(10000, query="块3")
    assert_true("块3" in summary and "块0" not in summary, summary)
    assert_true(full == "None", full)
    assert_true(processor._explicit_block_ids(f"读资料块 #{ids[3]}") == [ids[3]], "explicit reference lost")
    assert_true(processor._get_context_block_ids() == ids, "old blocks were removed")


def test_old_consultation_has_no_folding_exemption() -> None:
    processor, ids = _processor_with_blocks(consult_last=True)
    processor._turn_pinned_block_ids = set()
    processor._fit_context_blocks_to_budget(600)
    assert_true(ids[-1] not in processor._checked_context_block_ids, "old consultation stayed permanently open")


def test_128k_context_uses_40k_64k_hysteresis() -> None:
    processor = TaskProcessor()
    with patch.dict(os.environ, {"CHACO_SUPERVISOR_CONTEXT_TOKENS": "128000"}, clear=False):
        assert_true(processor._block_context_thresholds() == (40000, 64000), "unexpected A/B thresholds")


def test_delegate_execute_result_becomes_an_open_block() -> None:
    processor = TaskProcessor()
    processor._context_turn_seq = 3
    result = {
        "success": True,
        "message": "报告已生成。",
        "result": {
            "package_id": "pkg-test",
            "result_capsule": {
                "status": "completed",
                "summary": "报告已生成。",
                "artifacts": ["report.md"],
                "verification": ["已核对结构"],
                "blockers": [],
            },
        },
    }
    processor._register_delegate_result_block(
        operation="execute",
        result=result,
        query_text="生成报告",
    )
    processor._append_result_blocks_to_context(result)
    block_id = result["result"]["data_block_ids"][0]
    block = processor.data_manager.get_block(block_id)
    assert_true(block is not None and block.metadata.get("result_block"), "result Block was not registered")
    assert_true(processor._get_context_block_ids()[0] == block_id, "result Block is not first")
    assert_true(block_id in processor._checked_context_block_ids, "new result Block is not open")
    rendered = processor._render_context_block_summaries([block_id])
    assert_true("[本轮结果]" in rendered and "delegate_agent.execute" in rendered, "result label is missing")


def test_conversation_block_state_survives_store_restart() -> None:
    with tempfile.TemporaryDirectory() as temp_dir:
        first = ConversationBlockStateStore(root=Path(temp_dir))
        first.save(
            conversation_id="disk-test",
            session_id="",
            data_state={"id_counter": 1, "blocks": []},
            selected_block_ids=[1],
            file_names=["a.md"],
            turn_seq=7,
        )
        second = ConversationBlockStateStore(root=Path(temp_dir))
        restored = second.load(conversation_id="disk-test", session_id="")
        assert_true(restored is not None and restored.turn_seq == 7, "disk Block state was not restored")


def test_history_budget_keeps_user_and_truncates_ai() -> None:
    processor = TaskProcessor()
    records = [
        {"user_input": f"用户问题{i}：" + "问" * 80, "assistant_response": "答" * 800}
        for i in range(3)
    ]
    with patch(
        "server.app.core_tool.core.main_manager.history_manager.history_manager.get_recent_records",
        return_value=records,
    ):
        text = processor._build_budgeted_history(max_chars=500, max_turns=3)
    assert_true(len(text) <= 500, f"history still exceeds the budget: {len(text)}")
    for record in records[1:]:
        assert_true(record["user_input"] in text, "a user message was truncated")
    assert_true("答" * 800 not in text, "assistant text was not truncated")
    assert_true(text.count("用户：") == 3, "long replies crowded out dialogue turns that fit")

    with patch(
        "server.app.core_tool.core.main_manager.history_manager.history_manager.get_recent_records",
        return_value=[{"user_input": "问" * 1000, "assistant_response": "答"}],
    ):
        text = processor._build_budgeted_history(max_chars=100)
    assert_true(len(text) == 100 and text.endswith("…"), "clipped turn needs an explicit marker")


def test_context_limit_env_override() -> None:
    processor = TaskProcessor()
    with patch.dict(os.environ, {"CHACO_SUPERVISOR_CONTEXT_CHARS": "30000"}, clear=False):
        assert_true(processor._supervisor_context_limit_chars() == 30000, "env context limit is ignored")


def test_workbench_role_removed_from_prompt() -> None:
    from server.app.prompt.task_prompts import task_processing_prompt

    assert_true("workbench_role" not in task_processing_prompt, "workbench_role is still in the prompt")
    assert_true("delegate_agent" in task_processing_prompt, "delegate_agent disappeared from the prompt")


def main() -> int:
    test_budget_folds_bottom_blocks_first()
    test_current_turn_consultation_is_temporarily_pinned()
    test_next_turn_selects_relevant_summaries_and_only_opens_explicit_blocks()
    test_old_consultation_has_no_folding_exemption()
    test_128k_context_uses_40k_64k_hysteresis()
    test_delegate_execute_result_becomes_an_open_block()
    test_conversation_block_state_survives_store_restart()
    test_history_budget_keeps_user_and_truncates_ai()
    test_context_limit_env_override()
    test_workbench_role_removed_from_prompt()
    print("context budget tests passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
