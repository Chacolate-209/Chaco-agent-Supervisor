"""Offline regressions for the two-part final answer.

The style checks that matter are structural:

1. the persona + expression contract live in the system message;
2. the supervisor draft never leaks into the system message;
3. the draft, history and evidence live in the user message, whose last line
   is the rewrite instruction;
4. the real call is a rewrite at a low temperature, with no history appended
   to the system message.
"""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server.app.prompt.final_answer_prompt import (
    build_final_answer_input,
    build_final_answer_prompt,
    split_style_directives,
)
from server.app.prompt.main_prompt import get_common_expression_contract_text

PERSONA = "你的名字叫查可儿，是一位理性、可靠、做事利落的智能体主管。"
DRAFT = "好的！我已经帮你整理好了。总的来说进展顺利，希望这份整理对你有帮助！"
EXECUTION = "- delegate_agent：成功；生成 workspace/report.md"


def test_prompt_structure() -> None:
    system = build_final_answer_prompt(
        response_state="completed",
        user_input="整理日报",
        draft_text=DRAFT,
        execution_text=EXECUTION,
        evidence_text="（无）",
        mood_name="平静",
        role_prompt=PERSONA,
    )
    user_message = build_final_answer_input(
        user_input="整理日报",
        draft_text=DRAFT,
        execution_text=EXECUTION,
        history_text="用户：早\n助手：早。",
    )

    assert PERSONA in system, "persona missing from system message"
    assert DRAFT not in system, "draft must not leak into the system message"
    assert "不表演人设" not in system, "the old self-negating rule is still present"
    assert "不用 Markdown 标题" in system, "style contract missing formatting bans"
    assert "希望…有帮助" in system, "style contract missing closing ban"
    assert "语气示例" in system, "style examples missing"
    assert "足以回答当前问题的最短篇幅" in system, "shared concise-answer rule missing"
    assert "不要套用固定汇报模板" in system, "task final became overly rigid"
    contract = get_common_expression_contract_text()
    assert contract in system, "final answer does not use the shared expression contract"

    assert DRAFT in user_message, "draft must be in the user message"
    assert "用户：早" in user_message, "history must be in the user message"
    assert EXECUTION in user_message, "execution result must be in the user message"
    assert user_message.rstrip().endswith(
        "不要说明语气或风格是怎么调整的。"
    ), user_message[-100:]


def test_style_directive_moves_to_system() -> None:
    content, directive = split_style_directives(
        "帮我把这周的日报整理成三段，语气别太正式"
    )
    assert content == "帮我把这周的日报整理成三段", content
    assert directive == "语气别太正式", directive

    # A clause that carries real content is never moved.
    content2, directive2 = split_style_directives("用正式一点的语气写周报")
    assert "写周报" in content2, (content2, directive2)
    assert directive2 == "", (content2, directive2)

    system = build_final_answer_prompt(
        response_state="completed",
        user_input=content,
        draft_text=DRAFT,
        execution_text=EXECUTION,
        evidence_text="（无）",
        role_prompt=PERSONA,
        style_directive=directive,
    )
    user_message = build_final_answer_input(
        user_input=content,
        draft_text=DRAFT,
        execution_text=EXECUTION,
    )
    assert "<本轮表达要求>" in system, "style directive missing from system"
    assert "语气别太正式" in system, "style directive text missing"
    assert "语气别太正式" not in user_message, "style directive leaked into conversation"
    assert "整理成三段" in user_message, "content request lost"


def test_final_answer_call_is_a_rewrite() -> None:
    from server.app.core_tool.core.task_processor import TaskProcessor

    processor = TaskProcessor()
    captured: dict = {}

    def fake_chat_llm_raw(message, prompt, history=None, flag=1, **kwargs):
        captured.update(
            message=message,
            prompt=prompt,
            history=history,
            flag=flag,
            **kwargs,
        )
        return "日报整理好了，文件在 workspace/report.md。"

    with patch(
        "server.app.core_tool.core.task_processor.Chat_llm_raw",
        side_effect=fake_chat_llm_raw,
    ):
        result = processor._final_answer(
            {
                "tool": "final_answer",
                "response_state": "completed",
                "content": DRAFT,
            },
            "整理日报",
        )

    assert result.get("success") is True, result
    assert captured.get("temperature") == 0.4, captured
    assert captured.get("history") in ("", None), captured
    assert DRAFT in str(captured.get("message") or ""), captured
    assert DRAFT not in str(captured.get("prompt") or ""), captured
    assert "查可儿" in str(captured.get("prompt") or ""), captured
    assert "当前表达状态" not in str(captured.get("prompt") or ""), captured
    assert result.get("message") == "日报整理好了，文件在 workspace/report.md。", result


def test_final_answer_history_is_scoped_to_current_conversation() -> None:
    from server.app.core_tool.core.task_processor import TaskProcessor
    from server.app.core_tool.core.main_manager.context_compression import RECENT_HISTORY_TURNS
    from server.app.core_tool.core.main_manager.history_manager import history_manager

    processor = TaskProcessor()
    processor.current_session_id = "session-current"
    processor.current_conversation_id = "conversation-current"
    captured: dict = {}

    def fake_recent_dialogues(*args, **kwargs):
        captured.update(kwargs)
        return [{"user_input": "旧问题", "assistant_response": "旧回答"}]

    with patch.object(
        history_manager,
        "get_recent_records",
        side_effect=fake_recent_dialogues,
    ), patch(
        "server.app.core_tool.core.task_processor.Chat_llm_raw",
        return_value="当前会话的回答",
    ):
        processor._final_answer(
            {
                "tool": "final_answer",
                "response_state": "completed",
                "content": "整理完成。",
            },
            "整理日报",
        )

    assert captured.get("conversation_id") == "conversation-current", captured
    assert captured.get("session_id") == "session-current", captured
    assert captured.get("limit") == RECENT_HISTORY_TURNS, captured


def test_final_answer_block_order() -> None:
    from server.app.core_tool.core.task_processor import TaskProcessor

    processor = TaskProcessor()
    processor._context_turn_seq = 3

    matched_id = processor.data_manager.add_data(
        "学院模板的历史资料",
        data_type="reference",
        source="history",
        metadata={"created_turn_seq": 1},
    )
    opened_id = processor.data_manager.add_data(
        "本轮主动展开的补充资料",
        data_type="reference",
        source="opened",
        metadata={"created_turn_seq": 2},
    )
    result_id = processor.data_manager.add_data(
        "本轮执行产物",
        data_type="delegate_result",
        source="delegate_agent.execute",
        metadata={"created_turn_seq": 3, "result_block": True},
    )
    non_result_id = processor.data_manager.add_data(
        "本轮普通资料，不应仅因本轮创建而自动进入最终表达",
        data_type="reference",
        source="current-reference",
        metadata={"created_turn_seq": 3},
    )
    processor._set_context_block_ids([result_id, non_result_id, opened_id, matched_id])
    processor._checked_context_block_ids = [opened_id]

    selected = processor._resolve_module_block_ids("final_answer", "使用学院模板")
    assert selected[:2] == [result_id, opened_id], selected
    assert matched_id in selected, selected
    assert non_result_id not in selected, selected


def main() -> None:
    test_prompt_structure()
    test_style_directive_moves_to_system()
    test_final_answer_call_is_a_rewrite()
    test_final_answer_history_is_scoped_to_current_conversation()
    test_final_answer_block_order()
    print("final answer style tests passed")


if __name__ == "__main__":
    main()
