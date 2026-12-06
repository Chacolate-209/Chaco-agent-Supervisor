from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.core.task_processor import TaskProcessor


def build_processor(
    *,
    think_pool: List[Dict[str, Any]] | None = None,
    context_file_names: List[str] | None = None,
    context_block_ids: List[int] | None = None,
    selected_skill_ids: List[str] | None = None,
    data_blocks: Dict[int, Any] | None = None,
) -> TaskProcessor:
    processor = TaskProcessor.__new__(TaskProcessor)
    processor.think_pool = list(think_pool or [])
    processor.current_selected_skill_ids = list(selected_skill_ids or [])
    processor._get_context_file_names = lambda: list(context_file_names or [])
    processor._get_context_block_ids = lambda: list(context_block_ids or [])
    if data_blocks is not None:
        processor.data_manager = SimpleNamespace(get_block=lambda block_id: data_blocks.get(int(block_id)))
    return processor


def run_case(
    *,
    name: str,
    processor: TaskProcessor,
    plan: Dict[str, Any],
    user_input: str,
    expected_tool: str,
    expected_values: Dict[str, Any] | None = None,
) -> None:
    result = TaskProcessor._apply_route_guardrails_v2(processor, plan, user_input)
    actual_tool = str(result.get("tool") or "")
    if actual_tool != expected_tool:
        raise AssertionError(
            f"{name}: expected tool={expected_tool!r}, got {actual_tool!r}. result={result!r}"
        )

    for key, expected in (expected_values or {}).items():
        actual = result.get(key)
        if actual != expected:
            raise AssertionError(
                f"{name}: expected {key}={expected!r}, got {actual!r}. result={result!r}"
            )


def main() -> None:
    cleaned_json = TaskProcessor._remove_json_comments(
        '{"url":"https://example.com/a//b","note":"/* keep */",// remove\n"items":[1,2,],}'
    )
    assert json.loads(cleaned_json) == {
        "url": "https://example.com/a//b",
        "note": "/* keep */",
        "items": [1, 2],
    }

    created_role_history = [
        {
            "tool": "role_builder",
            "operation": "create",
            "success": True,
            "outcome": "ROLE_CREATED：角色「知识简报编辑」已创建并写入 Workbench。",
        }
    ]
    run_case(
        name="created_role_can_still_be_dispatched_when_supervisor_selects_workbench",
        processor=build_processor(think_pool=created_role_history),
        plan={
            "tool": "workbench_role",
            "operation": "dispatch",
            "role": "知识简报编辑",
            "query": "让知识简报编辑整理本周资料",
        },
        user_input="创建后让知识简报编辑整理本周资料",
        expected_tool="workbench_role",
    )
    run_case(
        name="created_role_does_not_mask_later_dispatch_failure",
        processor=build_processor(
            think_pool=created_role_history
            + [
                {
                    "tool": "workbench_role",
                    "operation": "dispatch",
                    "success": False,
                    "outcome": "角色当前没有可用 CLI。",
                }
            ]
        ),
        plan={
            "tool": "final_answer",
            "response_state": "needs_user_input",
            "content": "角色已经创建，但派发需要先配置可用 CLI。",
            "query": "说明派发失败并请求用户配置 CLI",
        },
        user_input="创建后让知识简报编辑整理本周资料",
        expected_tool="final_answer",
        expected_values={"response_state": "needs_user_input"},
    )

    run_case(
        name="workspace_wording_does_not_override_supervisor_final",
        processor=build_processor(
            think_pool=[{"tool": "delegate_agent"}],
        ),
        plan={
            "tool": "final_answer",
            "query": "organize the meeting notes in workspace into a daily report draft",
        },
        user_input="organize the meeting notes in workspace into a daily report draft",
        expected_tool="final_answer",
    )

    run_case(
        name="reminder_wording_does_not_override_supervisor_final",
        processor=build_processor(
            think_pool=[{"tool": "schedule"}],
        ),
        plan={
            "tool": "final_answer",
            "query": "remind me tomorrow at 9am",
        },
        user_input="remind me tomorrow at 9am",
        expected_tool="final_answer",
    )

    run_case(
        name="timed_task_wording_does_not_override_supervisor_final",
        processor=build_processor(),
        plan={
            "tool": "final_answer",
            "query": "每天下午 6 点整理今日工作并给我一份摘要",
        },
        user_input="每天下午 6 点整理今日工作并给我一份摘要",
        expected_tool="final_answer",
    )

    run_case(
        name="schedule_without_clock_asks_before_write",
        processor=build_processor(),
        plan={
            "tool": "schedule",
            "kind": "reminder",
            "query": "明天提醒我交周报。",
        },
        user_input="明天提醒我交周报。",
        expected_tool="final_answer",
        expected_values={"response_state": "needs_user_input"},
    )

    run_case(
        name="final_answer_without_clock_is_not_forced_into_schedule",
        processor=build_processor(),
        plan={
            "tool": "final_answer",
            "response_state": "needs_user_input",
            "content": "你希望明天几点提醒？",
            "query": "明天提醒我交周报。",
        },
        user_input="明天提醒我交周报。",
        expected_tool="final_answer",
        expected_values={"response_state": "needs_user_input"},
    )

    run_case(
        name="selected_skills_do_not_force_dispatch_for_memory_like_final",
        processor=build_processor(
            selected_skill_ids=["skill-demo"],
        ),
        plan={
            "tool": "final_answer",
            "query": "recall my earlier writing preferences",
        },
        user_input="recall my earlier writing preferences",
        expected_tool="final_answer",
    )

    run_case(
        name="selected_skills_do_not_override_web_collection",
        processor=build_processor(
            selected_skill_ids=["skill-demo"],
        ),
        plan={
            "tool": "web_capability",
            "query": "latest AI chip news today",
        },
        user_input="latest AI chip news today",
        expected_tool="web_capability",
    )

    run_case(
        name="topic_wording_does_not_override_supervisor_final",
        processor=build_processor(),
        plan={
            "tool": "final_answer",
            "query": "查我关注组日报里今天 OpenAI 的资料",
        },
        user_input="查我关注组日报里今天 OpenAI 的资料",
        expected_tool="final_answer",
    )

    run_case(
        name="past_collected_web_material_no_longer_forces_web_from_final",
        processor=build_processor(),
        plan={
            "tool": "final_answer",
            "query": "查之前看过的网页资料里 OpenAI 的那条内容",
        },
        user_input="查之前看过的网页资料里 OpenAI 的那条内容",
        expected_tool="final_answer",
    )

    run_case(
        name="code_wording_does_not_override_supervisor_final",
        processor=build_processor(),
        plan={
            "tool": "final_answer",
            "content": "I can outline the fix first.",
            "query": "open this python script and fix the error",
        },
        user_input="open this python script and fix the error",
        expected_tool="final_answer",
    )

    run_case(
        name="code_explanation_can_still_answer_directly",
        processor=build_processor(),
        plan={
            "tool": "final_answer",
            "content": "This traceback means the input was empty.",
            "query": "explain what this Python traceback means",
        },
        user_input="explain what this Python traceback means",
        expected_tool="final_answer",
    )

    run_case(
        name="vague_dev_discussion_does_not_force_delegate",
        processor=build_processor(),
        plan={
            "tool": "final_answer",
            "content": "可以先讨论方案。",
            "query": "要不要开发一个新功能，先讲讲思路",
        },
        user_input="要不要开发一个新功能，先讲讲思路",
        expected_tool="final_answer",
    )

    run_case(
        name="code_task_allows_final_after_successful_delegate",
        processor=build_processor(
            think_pool=[{"step": 1, "tool": "delegate_agent", "operation": "execute", "think": "coding", "success": True}],
            context_block_ids=[1],
            data_blocks={
                1: SimpleNamespace(
                    type="delegate_agent_result",
                    source="mock/delegate_agent/claude",
                    metadata={"route": "delegate_agent"},
                )
            },
        ),
        plan={
            "tool": "final_answer",
            "content": "审查结论：……",
            "query": "请 review 一下这个 Vue 组件的潜在问题，做代码审查",
        },
        user_input="请 review 一下这个 Vue 组件的潜在问题，做代码审查，指出风险即可。",
        expected_tool="final_answer",
    )

    run_case(
        name="code_task_collapses_repeated_delegate_after_success",
        processor=build_processor(
            think_pool=[{"step": 1, "tool": "delegate_agent", "operation": "execute", "think": "coding", "success": True}],
        ),
        plan={
            "tool": "delegate_agent",
            "target": "auto",
            "query": "请 review 一下这个 Vue 组件的潜在问题，做代码审查",
        },
        user_input="请 review 一下这个 Vue 组件的潜在问题，做代码审查，指出风险即可。",
        expected_tool="final_answer",
    )

    run_case(
        name="successful_consult_does_not_block_followup_execution",
        processor=build_processor(
            think_pool=[{"step": 1, "tool": "delegate_agent", "operation": "consult", "success": True}],
        ),
        plan={
            "tool": "delegate_agent",
            "operation": "execute",
            "target": "auto",
            "query": "根据刚才的能力建议执行已经拆好的任务",
        },
        user_input="让它们按刚才的分工继续执行",
        expected_tool="delegate_agent",
    )

    run_case(
        name="explicit_delegate_allows_final_after_success",
        processor=build_processor(
            think_pool=[
                {"step": 1, "tool": "file_manage", "success": True},
                {"step": 2, "tool": "delegate_agent", "success": True},
            ],
            context_file_names=["archive/note.md"],
            context_block_ids=[1],
            data_blocks={
                1: SimpleNamespace(
                    type="delegate_agent_result",
                    source="mock/delegate_agent/codex",
                    metadata={"route": "delegate_agent"},
                )
            },
        ),
        plan={
            "tool": "final_answer",
            "content": "codex 审查结果",
            "query": "调用 codex 帮我 review 一下这个 Vue 组件的潜在问题。",
        },
        user_input="调用 codex 帮我 review 一下这个 Vue 组件的潜在问题。",
        expected_tool="final_answer",
    )

    run_case(
        name="delegate_wording_does_not_override_supervisor_final",
        processor=build_processor(),
        plan={
            "tool": "final_answer",
            "content": "skipping",
            "query": "调用 codex 帮我 review 一下这个 Vue 组件的潜在问题。",
        },
        user_input="调用 codex 帮我 review 一下这个 Vue 组件的潜在问题。",
        expected_tool="final_answer",
    )

    run_case(
        name="schedule_collapses_repeat_after_success",
        processor=build_processor(
            think_pool=[{"step": 1, "tool": "schedule", "kind": "reminder", "success": True}],
        ),
        plan={
            "tool": "schedule",
            "kind": "reminder",
            "query": "明天早上 9 点提醒我给客户发周报。",
        },
        user_input="明天早上 9 点提醒我给客户发周报。",
        expected_tool="final_answer",
    )

    run_case(
        name="memory_wording_no_longer_forces_non_delegate_reroute",
        processor=build_processor(),
        plan={
            "tool": "delegate_agent",
            "mode": "local_external",
            "target": "codex",
            "reason": "user_explicit",
            "query": "recall my earlier writing preferences",
        },
        user_input="recall my earlier writing preferences",
        expected_tool="delegate_agent",
        # Field sanitization belongs to the model-field whitelist, not the gate.
    )

    run_case(
        name="archive_dependency_does_not_override_supervisor_final",
        processor=build_processor(),
        plan={
            "tool": "final_answer",
            "target": "codex",
            "mode": "local_external",
            "query": "调用 codex 根据归档资料库里的 Q2 销售复盘材料生成一份工作区草稿",
        },
        user_input="调用 codex 根据归档资料库里的 Q2 销售复盘材料生成一份工作区草稿",
        expected_tool="final_answer",
    )

    run_case(
        name="web_dependency_does_not_override_supervisor_final",
        processor=build_processor(),
        plan={
            "tool": "final_answer",
            "target": "claude",
            "mode": "local_external",
            "query": "use claude to analyze the latest AI chip news",
        },
        user_input="use claude to analyze the latest AI chip news",
        expected_tool="final_answer",
    )

    run_case(
        name="workspace_generation_does_not_override_supervisor_final",
        processor=build_processor(),
        plan={
            "tool": "final_answer",
            "query": "write a weekly report markdown file to workspace",
        },
        user_input="write a weekly report markdown file to workspace",
        expected_tool="final_answer",
    )

    run_case(
        name="plain_report_analysis_does_not_force_workspace_execution",
        processor=build_processor(),
        plan={
            "tool": "final_answer",
            "query": "analyze this report and give me a concise summary",
        },
        user_input="analyze this report and give me a concise summary",
        expected_tool="final_answer",
    )

    run_case(
        name="generic_material_reference_does_not_force_archive_lookup",
        processor=build_processor(),
        plan={
            "tool": "final_answer",
            "query": "based on the material above, rewrite this paragraph",
        },
        user_input="based on the material above, rewrite this paragraph",
        expected_tool="final_answer",
    )

    # The guardrail no longer re-routes on semantics: choosing the wrong tool for
    # a concrete host path is the supervisor prompt's job, not the seatbelt's.
    host_source_untouched = TaskProcessor._prepare_task_plan_for_execution(
        build_processor(),
        {
            "tool": "retrieve_context",
            "source": "knowledge",
            "query": "读取 Chaco 的记忆检索源码",
        },
        (
            "请读取 C:\\Users\\example\\Desktop\\Chaco\\server\\app\\core_tool "
            "中的记忆检索源码，并制作一份 PPTX。"
        ),
    )
    if host_source_untouched.get("tool") != "retrieve_context":
        raise AssertionError(
            "guardrails must not re-route semantics: "
            f"{host_source_untouched!r}"
        )

    run_case(
        name="generic_web_like_final_no_longer_forces_web_collect",
        processor=build_processor(),
        plan={
            "tool": "final_answer",
            "content": "Here is a brief answer without collecting.",
            "query": "open the official website and check the latest AI chip news",
        },
        user_input="open the official website and check the latest AI chip news",
        expected_tool="final_answer",
    )

    run_case(
        name="model_web_plan_still_allowed_for_live_news",
        processor=build_processor(),
        plan={
            "tool": "web_capability",
            "query": "open the official website and check the latest AI chip news",
        },
        user_input="open the official website and check the latest AI chip news",
        expected_tool="web_capability",
    )

    run_case(
        name="archive_wording_does_not_override_supervisor_final",
        processor=build_processor(),
        plan={
            "tool": "final_answer",
            "query": "根据归档资料库里我之前提过的销售复盘材料，生成一份摘要",
        },
        user_input="根据归档资料库里我之前提过的销售复盘材料，生成一份摘要",
        expected_tool="final_answer",
    )

    run_case(
        name="memory_wording_does_not_override_explicit_web_collection",
        processor=build_processor(),
        plan={
            "tool": "web_capability",
            "query": "回顾一下我们之前查过的官网更新，再看看今天有没有新消息",
        },
        user_input="回顾一下我们之前查过的官网更新，再看看今天有没有新消息",
        expected_tool="web_capability",
    )

    run_case(
        name="memory_request_about_past_web_lookup_stays_memory_first",
        processor=build_processor(),
        plan={
            "tool": "retrieve_context",
            "source": "memory",
            "query": "回忆一下我之前让你查过哪个官网",
        },
        user_input="回忆一下我之前让你查过哪个官网",
        expected_tool="retrieve_context",
    )

    run_case(
        name="past_mentioned_news_no_longer_forces_memory_from_final",
        processor=build_processor(),
        plan={
            "tool": "final_answer",
            "query": "我们之前提到过的 OpenAI 那条新闻是什么",
        },
        user_input="我们之前提到过的 OpenAI 那条新闻是什么",
        expected_tool="final_answer",
    )

    run_case(
        name="web_plan_for_past_mentioned_news_can_stay_web",
        processor=build_processor(),
        plan={
            "tool": "web_capability",
            "query": "我们之前聊到过的 OpenAI 那条新闻是什么",
        },
        user_input="我们之前聊到过的 OpenAI 那条新闻是什么",
        expected_tool="web_capability",
    )
    prepared_web_plan = TaskProcessor._prepare_task_plan_for_execution(
        build_processor(),
        {"tool": "web_capability", "query": "我们之前聊到过的 OpenAI 那条新闻是什么"},
        "我们之前聊到过的 OpenAI 那条新闻是什么",
    )
    # Collection mode is fixed by the handler, not carried in the envelope.
    if prepared_web_plan.get("tool") != "web_capability":
        raise AssertionError(f"web capability plan should stay web_capability, got {prepared_web_plan!r}")
    if "mode" in prepared_web_plan or "mode" in (prepared_web_plan.get("params") or {}):
        raise AssertionError(f"web capability must not carry a mode field, got {prepared_web_plan!r}")

    run_case(
        name="preference_question_can_remain_final_after_probe_context",
        processor=build_processor(),
        plan={
            "tool": "final_answer",
            "query": "我喜欢喝什么咖啡",
        },
        user_input="我喜欢喝什么咖啡",
        expected_tool="final_answer",
    )

    run_case(
        name="habit_question_can_remain_final_after_probe_context",
        processor=build_processor(),
        plan={
            "tool": "final_answer",
            "query": "我通常几点睡觉",
        },
        user_input="我通常几点睡觉",
        expected_tool="final_answer",
    )

    run_case(
        name="timeline_question_can_remain_final_after_probe_context",
        processor=build_processor(),
        plan={
            "tool": "final_answer",
            "query": "上周我做了什么",
        },
        user_input="上周我做了什么",
        expected_tool="final_answer",
    )

    run_case(
        name="recent_dialogue_question_can_remain_final_after_probe_context",
        processor=build_processor(),
        plan={
            "tool": "final_answer",
            "query": "我们刚才聊到哪了",
        },
        user_input="我们刚才聊到哪了",
        expected_tool="final_answer",
    )

    run_case(
        name="personalized_generation_no_longer_forces_memory_prefetch_before_dispatch",
        processor=build_processor(),
        plan={
            "tool": "delegate_agent",
            "target": "toolkit",
            "query": "帮我安排明早早餐，按我的习惯来",
        },
        user_input="帮我安排明早早餐，按我的习惯来",
        expected_tool="delegate_agent",
    )

    run_case(
        name="personalized_generation_with_non_memory_context_stays_dispatch",
        processor=build_processor(
            context_block_ids=[7],
            data_blocks={
                7: SimpleNamespace(type="file_reference", source="file_manage", metadata={"route": "file_manage"}),
            },
        ),
        plan={
            "tool": "delegate_agent",
            "target": "toolkit",
            "query": "根据这份材料，按我的偏好改成更适合我的版本",
        },
        user_input="根据这份材料，按我的偏好改成更适合我的版本",
        expected_tool="delegate_agent",
    )

    run_case(
        name="personalized_generation_does_not_repeat_prefetch_with_memory_context",
        processor=build_processor(
            context_block_ids=[8],
            data_blocks={
                8: SimpleNamespace(type="knowledge", source="knowledge_agent", metadata={"route": "search_knowledge"}),
            },
        ),
        plan={
            "tool": "delegate_agent",
            "query": "根据这份材料，按我的偏好改成更适合我的版本",
        },
        user_input="根据这份材料，按我的偏好改成更适合我的版本",
        expected_tool="delegate_agent",
    )

    run_case(
        name="schedule_record_lookup_does_not_route_to_schedule",
        processor=build_processor(),
        plan={
            "tool": "final_answer",
            "operation": "schedule",
            "query": "查我上周有什么日程安排",
        },
        user_input="查我上周有什么日程安排",
        expected_tool="final_answer",
    )

    prepared = TaskProcessor._prepare_task_plan_for_execution(
        build_processor(),
        {"tool": "final_answer", "query": "查我上周有什么日程安排"},
        "查我上周有什么日程安排",
    )
    if prepared.get("tool") != "final_answer":
        raise AssertionError(f"life data lookup should not force a memory route from final_answer, got {prepared!r}")

    run_case(
        name="memory_follow_up_after_recent_memory_search_can_remain_final",
        processor=build_processor(
            think_pool=[{"tool": "search_knowledge", "success": True}],
        ),
        plan={
            "tool": "final_answer",
            "query": "然后呢",
        },
        user_input="然后呢",
        expected_tool="final_answer",
    )

    run_case(
        name="generic_multi_ai_wording_does_not_rewrite_model_route",
        processor=build_processor(),
        plan={
            "tool": "workbench_role",
            "operation": "dispatch",
            "role": "researcher",
            "query": "找其他 AI 讨论一下这个架构问题怎么做",
        },
        user_input="找其他 AI 讨论一下这个架构问题怎么做",
        expected_tool="workbench_role",
    )

    run_case(
        name="named_cli_wording_does_not_rewrite_model_route",
        processor=build_processor(),
        plan={
            "tool": "workbench_role",
            "operation": "dispatch",
            "query": "让 Codex 和 Claude 会诊这个迁移方案",
        },
        user_input="让 Codex 和 Claude 会诊这个迁移方案",
        expected_tool="workbench_role",
    )

    run_case(
        name="explicit_configured_role_is_not_rewritten_as_cli_panel",
        processor=build_processor(),
        plan={
            "tool": "workbench_role",
            "operation": "dispatch",
            "role": "researcher",
            "query": "让你的手下角色研究员讨论一下这个问题",
        },
        user_input="让你的手下角色研究员讨论一下这个问题",
        expected_tool="workbench_role",
    )

    run_case(
        name="unnamed_generic_ai_wording_does_not_rewrite_model_route",
        processor=build_processor(),
        plan={
            "tool": "workbench_role",
            "operation": "dispatch",
            "query": "找个 AI 帮我修复这个脚本",
        },
        user_input="找个 AI 帮我修复这个脚本",
        expected_tool="workbench_role",
    )

    run_case(
        name="concrete_windows_forward_slash_file_path_can_execute",
        processor=build_processor(),
        plan={
            "tool": "delegate_agent",
            "operation": "execute",
            "query": "检查 C:/work/demo.py 的报错并修改代码",
        },
        user_input="找一个 AI 直接检查 C:/work/demo.py 的报错并修改代码",
        expected_tool="delegate_agent",
    )

    run_case(
        name="workbench_list_can_continue_to_first_dispatch",
        processor=build_processor(
            think_pool=[
                {"tool": "workbench_role", "operation": "list", "success": True},
            ],
        ),
        plan={
            "tool": "workbench_role",
            "operation": "dispatch",
            "role": "资料复盘员",
            "query": "整理本周项目记录",
        },
        user_input="找你的手下角色资料复盘员整理本周项目记录",
        expected_tool="workbench_role",
    )

    # Source-eval probe helpers evolved; only run when the current API is present.
    processor = build_processor()
    build_probe = getattr(processor, "_build_source_eval_context_uncached", None) or getattr(
        processor, "_build_source_probe_context_uncached", None
    )
    if callable(build_probe) and all(
        hasattr(processor, name)
        for name in ("_probe_memory_source", "_probe_file_source", "_probe_material_source")
    ):
        processor._probe_memory_source = lambda query, frame: {
            "source": "memory",
            "available": True,
            "score": 0.72,
            "why": "test memory hit",
            "matches": ["用户之前提到 OpenAI 新闻"],
        }
        processor._probe_file_source = lambda query: {
            "source": "files",
            "available": False,
            "score": 0.0,
            "why": "test no file hit",
            "matches": [],
        }
        processor._probe_material_source = lambda query: {
            "source": "materials",
            "available": True,
            "score": 0.6,
            "why": "test material hit",
            "matches": ["AI日报 / OpenAI"],
        }
        probe_context = build_probe("我们之前提到过的 OpenAI 那条新闻是什么")
        if "source_probe" not in probe_context and "Source Eval" not in probe_context:
            raise AssertionError(f"source probe/eval context missing expected payload, got {probe_context!r}")

    processor = build_processor()
    if processor._looks_like_memory_query_v2("我喜欢喝什么咖啡") is not True:
        raise AssertionError("memory-query detector should still recognise preference questions")

    print("task_processor guardrail tests passed")


if __name__ == "__main__":
    main()
