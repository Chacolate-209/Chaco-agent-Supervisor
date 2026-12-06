"""Hard guardrails around supervisor-selected tools.

This module is deliberately not a second task router.  The supervisor model owns
semantic decisions such as whether a request needs memory, web research, files,
Workbench roles, or an execution CLI.  Keyword detectors may provide soft Source
Eval context, but they must not rewrite that model decision here.

The execution path only enforces deterministic invariants:
1) required parameters and safety boundaries;
2) completion collapse (do not re-run a successful action in one loop);
3) explicit tool lifecycle state such as ``ROLE_CREATED``.

IMPORTANT separation of concerns:
- Source Eval (`source_eval.py`) produces soft material-source recommendations.
- Guardrails must NOT read Source Eval route_hints / scores.
- Source Eval must NOT call into this module to force tools.
"""

from __future__ import annotations

import re
from server.app.core_tool.core.action_invariants import ActionInvariantMixin
from typing import Any, Dict, List, Optional

from server.app.core_tool.delegate_agent.policy import (
    detect_delegate_request,
    looks_like_code_task,
)


_EXECUTION_CONFIRMATION_MARKERS = (
    "开始做",
    "开始执行",
    "开始改",
    "直接做",
    "直接执行",
    "直接改",
    "按这个做",
    "按这个执行",
    "按这个改",
    "照这个做",
    "照这个执行",
    "照这个改",
    "可以开始",
    "可以执行",
    "可以改",
    "确认执行",
    "确认开始",
    "现在执行",
    "现在开始",
    "现在改",
    "执行吧",
    "改吧",
    "做吧",
    "继续执行",
    "继续改",
    "run it",
    "go ahead",
)
_SHORT_CONFIRMATION_MESSAGES = {
    "可以",
    "行",
    "好",
    "好的",
    "嗯",
    "嗯嗯",
    "确认",
    "开始",
    "开始吧",
    "执行",
    "执行吧",
    "继续",
    "继续吧",
    "就这样",
    "没问题",
    "ok",
    "okay",
    "yes",
    "go",
}
_CONCRETE_TASK_MARKERS = (
    "查一下",
    "查询",
    "检索",
    "搜索",
    "找一下",
    "读取",
    "打开",
    "截图",
    "提醒",
    "记录",
    "记一下",
    "测试",
    "运行",
    "检查",
    "审查",
    "修复",
    "修改",
    "生成",
    "创建",
    "新建",
    "写入",
    "写到",
    "整理成",
    "导出",
    "下载",
    "调用",
    "委托",
    "分发",
)
_DISCUSSION_OR_DESIGN_MARKERS = (
    "先讨论",
    "先聊",
    "先讲",
    "讲讲",
    "说说",
    "解释",
    "说明",
    "分析一下可行",
    "可行性",
    "想想",
    "合计",
    "你觉得",
    "怎么看",
    "怎么做",
    "怎么改",
    "方案",
    "设计一下",
    "规划一下",
    "先看看情况",
    "了解情况",
)
_MEMORY_DIRECT_RECALL_MARKERS = (
    "\u4e4b\u524d",
    "\u4ee5\u524d",
    "\u4e0a\u6b21",
    "\u804a\u8fc7",
    "\u8bb0\u5f97",
    "\u56de\u987e",
    "\u56de\u5fc6",
    "\u5386\u53f2",
    "\u63d0\u8fc7",
    "\u8bf4\u8fc7",
    "recall",
    "history",
    "remember",
)
_MEMORY_RELATIONSHIP_MARKERS = (
    "\u5173\u7cfb",
    "\u8c01\u662f",
    "\u8c01\u548c",
    "\u8ddf\u8c01",
    "\u5173\u8054",
)
_MEMORY_PREFERENCE_HABIT_MARKERS = (
    "\u559c\u6b22",
    "\u504f\u597d",
    "\u4e60\u60ef",
    "\u7ecf\u5e38",
    "\u901a\u5e38",
    "\u4e00\u822c",
    "\u5e73\u65f6",
    "\u7231\u5403",
    "\u7231\u559d",
    "\u4e0d\u559c\u6b22",
    "\u8ba8\u538c",
    "\u4f5c\u606f",
    "\u53e3\u5473",
    "\u5fcc\u53e3",
    "preference",
)
_MEMORY_TIMELINE_MARKERS = (
    "\u6628\u5929",
    "\u524d\u5929",
    "\u4e0a\u5468",
    "\u4e0a\u4e2a\u6708",
    "\u6700\u8fd1",
    "\u54ea\u5929",
    "\u4ec0\u4e48\u65f6\u5019",
    "\u65f6\u95f4\u7ebf",
)
_MEMORY_TIMELINE_PERSONAL_MARKERS = (
    "\u6211",
    "\u6211\u4eec",
    "\u81ea\u5df1",
    "\u505a\u4e86\u4ec0\u4e48",
    "\u5403\u4e86\u4ec0\u4e48",
    "\u804a\u4e86\u4ec0\u4e48",
    "\u53bb\u4e86\u54ea",
)
_MEMORY_RECENT_DIALOGUE_MARKERS = (
    "\u521a\u624d\u804a\u5230\u54ea",
    "\u521a\u624d\u8bf4\u5230\u54ea",
    "\u6211\u4eec\u521a\u624d\u804a\u5230",
    "\u6211\u4eec\u804a\u5230\u54ea",
    "\u524d\u9762\u90a3\u4e2a",
    "\u4e0a\u9762\u90a3\u4e2a",
    "\u521a\u624d\u90a3\u4e2a",
    "\u7ee7\u7eed\u521a\u624d",
)
_MEMORY_FOLLOW_UP_MARKERS = (
    "\u7136\u540e\u5462",
    "\u8fd8\u6709\u5462",
    "\u8fd8\u6709\u5417",
    "\u518d\u8bf4\u8bf4",
    "\u7ee7\u7eed",
    "\u90a3\u4e2a\u5462",
    "\u8fd9\u4e2a\u5462",
    "\u4e0a\u5468\u5462",
    "\u90a3\u540e\u6765\u5462",
)
_MEMORY_PERSONALIZED_EXPLICIT_MARKERS = (
    "\u6309\u6211\u7684\u4e60\u60ef",
    "\u6309\u6211\u5e73\u65f6",
    "\u7ed3\u5408\u6211\u4e4b\u524d",
    "\u6839\u636e\u6211\u4e4b\u524d",
    "\u6309\u6211\u7684\u53e3\u5473",
    "\u6309\u6211\u7684\u4f5c\u606f",
    "\u6309\u6211\u7684\u504f\u597d",
    "\u9002\u5408\u6211",
    "\u8d34\u8fd1\u6211\u5e73\u65f6",
)
_MEMORY_PERSONALIZED_ACTION_MARKERS = (
    "\u5e2e\u6211\u5b89\u6392",
    "\u7ed9\u6211\u5b89\u6392",
    "\u5e2e\u6211\u89c4\u5212",
    "\u66ff\u6211\u5199",
    "\u5e2e\u6211\u56de",
    "\u5e2e\u6211\u56de\u590d",
    "\u7ed9\u6211\u63a8\u8350",
)
_MEMORY_PERSONALIZED_DOMAIN_MARKERS = (
    "\u65e9\u9910",
    "\u5348\u9910",
    "\u665a\u9910",
    "\u5496\u5561",
    "\u996e\u98df",
    "\u4f5c\u606f",
    "\u63d0\u9192",
    "\u6d88\u606f",
    "\u56de\u590d",
    "\u65e5\u7a0b",
    "\u8ba1\u5212",
    "\u53e3\u5473",
)
_FOOD_RECOMMENDATION_MARKERS = (
    "\u5403\u5565",
    "\u5403\u70b9\u5565",
    "\u5403\u4ec0\u4e48",
    "\u5403\u70b9\u4ec0\u4e48",
    "\u5403\u4ec0\u4e48\u597d",
    "\u5403\u70b9\u4ec0\u4e48\u597d",
    "\u5403\u54ea\u4e2a",
    "\u70b9\u4ec0\u4e48",
    "\u5916\u5356",
    "\u591c\u5bb5",
    "\u65e9\u9910",
    "\u65e9\u996d",
    "\u5348\u9910",
    "\u5348\u996d",
    "\u665a\u9910",
    "\u665a\u996d",
)
_PERSONALIZED_DECISION_MARKERS = (
    "\u63a8\u8350",
    "\u5efa\u8bae",
    "\u9009\u4e00\u4e2a",
    "\u9009\u4e0b",
    "\u5e2e\u6211\u9009",
    "\u5e2e\u6211\u5b9a",
    "\u9002\u5408\u6211",
    "\u6211\u8be5",
    "\u8981\u4e0d\u8981",
    "\u600e\u4e48\u5b89\u6392",
)

class RouteGuardrailMixin(ActionInvariantMixin):
    """Mixin providing route-guardrail detection and correction.

    Host class must provide: think_pool, current_user_input,
    data_manager helpers used by signal collection, and _coalesce_text / query resolvers
    where referenced.
    """

    @staticmethod
    def _contains_any_marker(text: str, markers: tuple[str, ...]) -> bool:
        lowered = str(text or "").strip().lower()
        if not lowered:
            return False
        return any(str(marker or "").strip().lower() in lowered for marker in markers if str(marker or "").strip())

    @staticmethod
    def _looks_like_execution_confirmation(text: str) -> bool:
        lowered = str(text or "").strip().lower()
        if not lowered:
            return False
        compact = re.sub(r"[\s，。！？!?,.;:：；、]+", "", lowered)
        if compact in _SHORT_CONFIRMATION_MESSAGES:
            return True
        return RouteGuardrailMixin._contains_any_marker(lowered, _EXECUTION_CONFIRMATION_MARKERS)

    @staticmethod
    def _looks_like_discussion_or_unconfirmed_request(text: str) -> bool:
        lowered = str(text or "").strip().lower()
        if not lowered:
            return False
        if RouteGuardrailMixin._looks_like_execution_confirmation(lowered):
            return False
        has_discussion = RouteGuardrailMixin._contains_any_marker(lowered, _DISCUSSION_OR_DESIGN_MARKERS)
        if not has_discussion:
            return False
        has_concrete = RouteGuardrailMixin._contains_any_marker(lowered, _CONCRETE_TASK_MARKERS)
        if has_concrete and not any(marker in lowered for marker in ("先", "怎么", "方案", "可行", "你觉得", "合计")):
            return False
        return True

    @staticmethod
    def _build_execution_confirmation_reply(task_text: str) -> str:
        text = str(task_text or "").strip()
        if len(text) > 160:
            text = text[:160] + "..."
        if not text:
            text = "当前事项"
        return (
            "我先确认一下再执行，避免在需求还没稳定时直接写文件或调用执行器。\n\n"
            f"我理解你现在是在讨论或确认：{text}\n\n"
            "如果要进入执行，请明确说“按这个执行”或“开始做”，并补充最终要交付什么、资料范围和不要做的边界。"
        )

    @staticmethod
    def _is_short_follow_up_memory_query(query_text: str) -> bool:
        text = str(query_text or "").strip()
        if not text:
            return False
        if len(text) > 16:
            return False
        return RouteGuardrailMixin._contains_any_marker(text, _MEMORY_FOLLOW_UP_MARKERS)

    @staticmethod
    def _normalize_memory_intent_hint(value: Any) -> str:
        from server.app.core_tool.knowledge_agent.intent_resolver import (
            normalize_intent_hint,
        )

        return normalize_intent_hint(value)

    @staticmethod
    def _detect_life_data_sources_safe(query_text: str) -> List[str]:
        query = str(query_text or "").strip()
        if not query:
            return []
        try:
            from server.app.core_tool.knowledge_agent.life_data import detect_life_data_sources

            sources = detect_life_data_sources(query) or []
        except Exception:
            sources = []

        out: List[str] = []
        seen: set[str] = set()
        for item in sources:
            text = str(item or "").strip()
            if not text or text in seen:
                continue
            seen.add(text)
            out.append(text)
        return out

    @staticmethod
    def _looks_like_schedule_write_action(query_text: str) -> bool:
        text = str(query_text or "").strip().lower()
        if not text:
            return False
        write_markers = (
            "remind me",
            "set reminder",
            "add reminder",
            "create reminder",
            "schedule a",
            "add calendar",
            "提醒我",
            "帮我提醒",
            "设置提醒",
            "设个提醒",
            "新建提醒",
            "添加提醒",
            "创建提醒",
            "定个提醒",
            "到时候提醒",
            "设闹钟",
            "定闹钟",
            "新建日程",
            "添加日程",
            "创建日程",
            "安排一个日程",
        )
        return RouteGuardrailMixin._contains_any_marker(text, write_markers)

    @staticmethod
    def _looks_like_timed_task_write_action(query_text: str) -> bool:
        from server.app.core_tool.core.schedule_tool import looks_like_timed_task

        return looks_like_timed_task(query_text)

    @staticmethod
    def _has_actionable_schedule_time(query_text: str) -> bool:
        """Return whether a schedule request contains a concrete trigger time.

        This is a write-safety check, not an intent router.  A date such as
        ``明天`` or a period such as ``下午`` is deliberately insufficient:
        the calendar layer must never invent a clock time.  The English check
        keeps the existing bilingual routing examples useful even though the
        deterministic persisted-time parser is primarily Chinese-oriented.
        """
        text = str(query_text or "").strip()
        if not text:
            return False

        try:
            from server.app.core_tool.core.main_manager.schedule_time_parser import (
                parse_schedule_datetime,
            )

            if parse_schedule_datetime(text) is not None:
                return True
        except Exception:
            pass

        lowered = text.lower()
        english_clock = re.search(
            r"\b(?:at\s+)?(?:[01]?\d|2[0-3])(?::[0-5]\d)?\s*(?:a\.?m\.?|p\.?m\.?)\b",
            lowered,
        )
        english_duration = re.search(
            r"\b(?:in\s+)?\d+\s*(?:minutes?|hours?|days?|weeks?)\s*(?:later|from\s+now)?\b",
            lowered,
        )
        return bool(english_clock or english_duration)

    @staticmethod
    def _looks_like_life_data_lookup_query(query_text: str) -> bool:
        sources = RouteGuardrailMixin._detect_life_data_sources_safe(query_text)
        if not sources:
            return False
        if sources and (
            RouteGuardrailMixin._looks_like_schedule_write_action(query_text)
            or RouteGuardrailMixin._looks_like_timed_task_write_action(query_text)
        ):
            return False
        return True

    @classmethod
    def _infer_memory_intent_hint(cls, query_text: str) -> str:
        query = str(query_text or "").strip()
        if not query:
            return ""
        if cls._looks_like_life_data_lookup_query(query):
            return "life_data_lookup"
        if cls._contains_any_marker(query, _MEMORY_RELATIONSHIP_MARKERS):
            return "fact_recall"
        if (
            cls._contains_any_marker(query, _MEMORY_TIMELINE_MARKERS)
            and cls._contains_any_marker(query, _MEMORY_TIMELINE_PERSONAL_MARKERS)
        ):
            return "episode_recall"
        if cls._contains_any_marker(query, _MEMORY_PREFERENCE_HABIT_MARKERS):
            return "fact_recall"
        if cls._contains_any_marker(query, _MEMORY_RECENT_DIALOGUE_MARKERS):
            return "episode_recall"
        if cls._contains_any_marker(query, _MEMORY_DIRECT_RECALL_MARKERS):
            return "episode_recall"
        if (
            cls._contains_any_marker(query, _MEMORY_PERSONALIZED_EXPLICIT_MARKERS)
            or (
                cls._contains_any_marker(query, _MEMORY_PERSONALIZED_ACTION_MARKERS)
                and cls._contains_any_marker(query, _MEMORY_PERSONALIZED_DOMAIN_MARKERS)
            )
        ):
            return "fact_recall"
        return ""

    def _detect_memory_trigger_v2(self, query_text: str) -> Dict[str, str]:
        query = str(query_text or "").strip()
        if not query:
            return {"mode": "none", "scene": "", "reason": "", "intent_hint": ""}

        intent_hint = self._infer_memory_intent_hint(query)
        if intent_hint == "life_data_lookup":
            return {
                "mode": "hard_route",
                "scene": "life_data_lookup",
                "reason": "structured_life_data_signal",
                "intent_hint": intent_hint,
            }

        if RouteGuardrailMixin._contains_any_marker(query, _MEMORY_DIRECT_RECALL_MARKERS):
            return {"mode": "hard_route", "scene": "direct_recall", "reason": "explicit_history_marker", "intent_hint": intent_hint or "episode_recall"}

        if RouteGuardrailMixin._contains_any_marker(query, _MEMORY_RELATIONSHIP_MARKERS):
            return {"mode": "hard_route", "scene": "relationship_identity", "reason": "relationship_marker", "intent_hint": intent_hint or "fact_recall"}

        if RouteGuardrailMixin._contains_any_marker(query, _MEMORY_RECENT_DIALOGUE_MARKERS):
            return {"mode": "hard_route", "scene": "recent_dialogue", "reason": "recent_dialogue_marker", "intent_hint": intent_hint or "episode_recall"}

        if (
            RouteGuardrailMixin._contains_any_marker(query, _MEMORY_PERSONALIZED_EXPLICIT_MARKERS)
            or (
                RouteGuardrailMixin._contains_any_marker(query, _MEMORY_PERSONALIZED_ACTION_MARKERS)
                and RouteGuardrailMixin._contains_any_marker(query, _MEMORY_PERSONALIZED_DOMAIN_MARKERS)
            )
        ):
            return {"mode": "soft_prefetch", "scene": "personalized_generation", "reason": "personalized_generation_marker", "intent_hint": intent_hint or "fact_recall"}

        if (
            RouteGuardrailMixin._contains_any_marker(query, _MEMORY_TIMELINE_MARKERS)
            and RouteGuardrailMixin._contains_any_marker(query, _MEMORY_TIMELINE_PERSONAL_MARKERS)
        ):
            return {"mode": "hard_route", "scene": "timeline_history", "reason": "timeline_marker", "intent_hint": intent_hint or "episode_recall"}

        if RouteGuardrailMixin._contains_any_marker(query, _MEMORY_PREFERENCE_HABIT_MARKERS):
            return {"mode": "hard_route", "scene": "preference_habit", "reason": "preference_or_habit_marker", "intent_hint": intent_hint or "fact_recall"}

        recent_state = self._get_recent_route_execution_state()
        recent_tool_name = str(recent_state.get("recent_tool_name") or "").strip()
        recent_tool_success = recent_state.get("recent_tool_success")
        if (
            recent_tool_name == "memory_search"
            and recent_tool_success is True
            and RouteGuardrailMixin._is_short_follow_up_memory_query(query)
        ):
            return {"mode": "carry_followup", "scene": "follow_up_memory", "reason": "follow_up_after_memory", "intent_hint": intent_hint or "episode_recall"}

        return {"mode": "none", "scene": "", "reason": "", "intent_hint": ""}

    def _looks_like_memory_query_v2(self, query_text: str) -> bool:
        trigger = self._detect_memory_trigger_v2(query_text)
        return str(trigger.get("mode") or "").strip() in {"hard_route", "carry_followup"}

    @staticmethod
    def _has_explicit_archive_source_v2(query_text: str) -> bool:
        lowered = str(query_text or "").strip().lower()
        if not lowered:
            return False
        explicit_archive_sources = (
            "\u5f52\u6863",
            "\u8d44\u6599\u5e93",
            "\u5386\u53f2\u6587\u6863",
            "\u5168\u5c40\u8d44\u6599",
            "archive",
            "knowledge base",
            "document library",
        )
        return any(marker in lowered for marker in explicit_archive_sources)

    @staticmethod
    def _looks_like_web_query_v2(query_text: str) -> bool:
        text = str(query_text or "").strip()
        if not text:
            return False
        if RouteGuardrailMixin._looks_like_topic_news_query_v2(text):
            return False
        direct_web_markers = (
            "\u65b0\u95fb",
            "\u5b98\u7f51",
            "\u4ef7\u683c",
            "\u5929\u6c14",
            "\u8054\u7f51",
            "\u641c\u7d22\u4e00\u4e0b",
            "\u641c\u4e00\u4e0b",
            "\u67e5\u5b98\u7f51",
            "\u67e5\u65b0\u95fb",
            "http://",
            "https://",
            "www.",
            "news",
            "official",
            "price",
            "weather",
        )
        if RouteGuardrailMixin._contains_any_marker(text, direct_web_markers):
            return True

        freshness_markers = (
            "\u6700\u65b0",
            "\u4eca\u65e5",
            "\u4eca\u5929",
            "latest",
            "today",
        )
        lookup_markers = (
            "\u67e5",
            "\u67e5\u8be2",
            "\u641c\u7d22",
            "\u770b\u770b",
            "\u4e86\u89e3",
            "\u627e",
            "check",
            "search",
            "look up",
            "find",
        )
        return RouteGuardrailMixin._contains_any_marker(text, freshness_markers) and RouteGuardrailMixin._contains_any_marker(
            text,
            lookup_markers,
        )

    @staticmethod
    def _looks_like_topic_news_query_v2(query_text: str) -> bool:
        text = str(query_text or "").strip()
        if not text:
            return False
        explicit_markers = (
            "\u4e13\u9898\u65b0\u95fb",
            "\u5173\u6ce8\u65b0\u95fb",
            "\u5f53\u65e5\u6536\u96c6\u65b0\u95fb",
            "\u5df2\u6536\u96c6\u65b0\u95fb",
            "\u6536\u96c6\u5230\u7684\u65b0\u95fb",
            "\u65b0\u95fb\u4e13\u9898",
            "\u5173\u6ce8\u76ee\u6807\u7ec4",
            "\u5173\u6ce8\u7ec4",
            "\u4e13\u9898\u65e5\u62a5",
            "topic news",
            "news focus",
        )
        if RouteGuardrailMixin._contains_any_marker(text, explicit_markers):
            return True

        source_markers = (
            "\u8d44\u6599\u5e93",
            "\u5df2\u6536\u96c6",
            "\u6536\u96c6\u7684",
            "\u4fdd\u5b58\u7684",
            "\u5173\u6ce8\u7684",
        )
        news_markers = (
            "\u65b0\u95fb",
            "\u65e5\u62a5",
            "news",
            "daily",
        )
        return RouteGuardrailMixin._contains_any_marker(text, source_markers) and RouteGuardrailMixin._contains_any_marker(text, news_markers)

    @staticmethod
    def _has_explicit_collected_material_source_v2(query_text: str) -> bool:
        text = str(query_text or "").strip()
        if not text:
            return False
        if RouteGuardrailMixin._looks_like_topic_news_query_v2(text):
            return True
        explicit_source_markers = (
            "已收集",
            "收集到",
            "收集的",
            "关注组",
            "关注目标组",
            "日报",
            "专题资料",
            "本地专题",
            "本地资料源",
            "资料源",
            "之前看过的网页",
            "过去看过的网页",
            "看过的网页资料",
            "保存的网页",
            "收藏的网页",
            "collected",
            "saved web",
        )
        return RouteGuardrailMixin._contains_any_marker(text, explicit_source_markers)

    @staticmethod
    def _has_fresh_or_followup_web_intent_v2(query_text: str) -> bool:
        text = str(query_text or "").strip()
        if not text:
            return False
        return RouteGuardrailMixin._contains_any_marker(
            text,
            (
                "最新",
                "现在",
                "今天",
                "今日",
                "最近",
                "新消息",
                "后续",
                "进展",
                "后来",
                "更新",
                "latest",
                "today",
                "recent",
                "new update",
                "follow up",
                "what happened next",
            ),
        )

    @staticmethod
    def _looks_like_archive_lookup_query_v2(query_text: str) -> bool:
        text = str(query_text or "").strip()
        if not text:
            return False

        # Host-path / temp staging work is toolkit territory — do not force archive lookup.
        if RouteGuardrailMixin._looks_like_host_path_file_task_v2(text):
            return False
        if RouteGuardrailMixin._contains_any_marker(
            text,
            (
                "workspace",
                "\u5de5\u4f5c\u533a",
                "\u4e34\u65f6\u533a",
                "temp/",
                "temp\\",
                "\u5f53\u524d\u76ee\u5f55",
                "current_work",
                "\u8f93\u51fa\u5230",
                "\u4fdd\u5b58\u5230",
                "\u5199\u5165",
                "\u7f16\u8f91",
                "\u4fee\u6539",
                "\u751f\u6210",
                "\u62f7\u5230\u4e34\u65f6",
                "\u653e\u5230\u4e34\u65f6",
                "\u624b\u673a\u4e0b\u8f7d",
                "download to",
            ),
        ):
            return False

        file_markers = (
            "\u6587\u4ef6",
            "\u6587\u6863",
            "\u8d44\u6599",
            "\u62a5\u544a",
            "\u8868\u683c",
            "\u8bba\u6587",
            "\u5408\u540c",
            "\u624b\u518c",
            "\u7b14\u8bb0",
            "\u5f52\u6863",
            "\u8d44\u6599\u5e93",
            "pdf",
            "ppt",
            "docx",
            "xlsx",
            "csv",
        )
        lookup_markers = (
            "\u627e",
            "\u67e5",
            "\u67e5\u8be2",
            "\u68c0\u7d22",
            "\u8bfb\u53d6",
            "\u53c2\u8003",
            "\u6839\u636e",
            "\u6458\u5f55",
            "\u770b\u770b",
            "\u6709\u54ea\u4e9b",
            "\u54ea\u4e2a",
            "\u6709\u6ca1\u6709",
            "\u5b9a\u4f4d",
            "\u53d6\u6750",
            "\u5728\u54ea",
            "locate",
            "find",
            "search",
            "reference",
        )
        return RouteGuardrailMixin._contains_any_marker(text, file_markers) and RouteGuardrailMixin._contains_any_marker(text, lookup_markers)

    @staticmethod
    def _looks_like_archive_dependency_query_v2(query_text: str) -> bool:
        text = str(query_text or "").strip()
        if not text:
            return False
        if RouteGuardrailMixin._looks_like_archive_lookup_query_v2(text):
            return True

        has_explicit_archive_source = RouteGuardrailMixin._has_explicit_archive_source_v2(text)

        file_markers = (
            "\u6587\u4ef6",
            "\u6587\u6863",
            "\u8d44\u6599",
            "\u6750\u6599",
            "\u62a5\u544a",
            "\u8868\u683c",
            "\u8bba\u6587",
            "\u7b14\u8bb0",
            "\u5f52\u6863",
            "\u8d44\u6599\u5e93",
            "pdf",
            "ppt",
            "docx",
            "xlsx",
            "csv",
        )
        dependency_markers = (
            "\u6839\u636e",
            "\u57fa\u4e8e",
            "\u7ed3\u5408",
            "\u53c2\u8003",
            "\u53d6\u6750",
            "\u4f7f\u7528",
            "based on",
            "using",
            "reference",
        )
        has_dependency_phrase = RouteGuardrailMixin._contains_any_marker(text, dependency_markers)
        if not has_dependency_phrase:
            return False
        if has_explicit_archive_source:
            return True
        return RouteGuardrailMixin._contains_any_marker(
            text,
            ("\u8d44\u6599\u5e93", "\u5f52\u6863", "archive"),
        ) and RouteGuardrailMixin._contains_any_marker(text, file_markers)

    @staticmethod
    def _looks_like_workspace_execution_query_v2(query_text: str) -> bool:
        text = str(query_text or "").strip()
        if not text:
            return False

        workspace_markers = (
            "workspace",
            "\u5de5\u4f5c\u533a",
            "\u4e34\u65f6\u533a",
            "temp/",
            "temp\\",
            "\u5f53\u524d\u76ee\u5f55",
            "current_work",
            "\u4fdd\u5b58\u5230",
            "\u8f93\u51fa\u5230",
            "\u5199\u5165",
            "\u5bfc\u51fa\u5230",
            "\u62f7\u5230\u4e34\u65f6",
            "\u653e\u5230\u4e34\u65f6",
            "save to",
            "write to",
            "export to",
        )
        explicit_output_paths = (
            "/workspace/",
            "workspace/",
            "\\workspace\\",
            ".md",
            ".docx",
            ".xlsx",
            ".csv",
        )
        artifact_markers = (
            "\u6587\u4ef6",
            "\u6587\u6863",
            "\u56fe\u8868",
            "\u65e5\u62a5",
            "\u62a5\u544a",
            "\u8349\u7a3f",
            "\u8868\u683c",
            "markdown",
            ".md",
            ".docx",
            ".xlsx",
            ".csv",
            "chart",
            "report",
        )
        action_markers = (
            "\u751f\u6210",
            "\u6574\u7406",
            "\u6c47\u603b",
            "\u5206\u6790",
            "\u64b0\u5199",
            "\u5199\u6210",
            "\u5199\u5165",
            "\u8f93\u51fa",
            "\u4fee\u6539",
            "\u7f16\u8f91",
            "\u6539\u5199",
            "\u4fdd\u5b58",
            "\u5bfc\u51fa",
            "analyze",
            "analysis",
            "rewrite",
            "edit",
            "modify",
            "save",
            "generate",
            "chart",
        )
        has_workspace_marker = RouteGuardrailMixin._contains_any_marker(text, workspace_markers)
        has_output_path_marker = RouteGuardrailMixin._contains_any_marker(text, explicit_output_paths)
        has_artifact_marker = RouteGuardrailMixin._contains_any_marker(text, artifact_markers)
        has_action_marker = RouteGuardrailMixin._contains_any_marker(text, action_markers)
        if has_workspace_marker:
            return True
        if has_output_path_marker and has_action_marker:
            return True
        return has_artifact_marker and has_action_marker and RouteGuardrailMixin._contains_any_marker(
            text,
            (
                "\u4fdd\u5b58",
                "\u5bfc\u51fa",
                "\u5199\u5165",
                "\u8f93\u51fa",
                "save",
                "write",
                "export",
            ),
        )

    @staticmethod
    def _looks_like_code_task_v2(query_text: str) -> bool:
        return looks_like_code_task(query_text)

    @staticmethod
    def _looks_like_distributed_dev_task(query_text: str) -> bool:
        text = str(query_text or "").lower()
        if not text:
            return False
        distributed_markers = (
            "多机",
            "多机器",
            "多台主机",
            "多个主机",
            "多主机",
            "分布式开发",
            "远程协同开发",
            "多机器开发",
            "distributed-dev",
            "distributed dev",
            "multi-machine",
            "multi machine",
            "multiple hosts",
        )
        orchestration_markers = (
            "协调",
            "编排",
            "拆分任务",
            "分发",
            "回收",
            "汇总",
            "合并",
            "调度",
            "orchestrate",
            "dispatch",
            "split",
            "merge",
        )
        dev_markers = (
            "开发",
            "写程序",
            "代码",
            "编程",
            "software",
            "code",
            "coding",
            "program",
        )
        has_distributed = RouteGuardrailMixin._contains_any_marker(text, distributed_markers)
        has_orchestration = RouteGuardrailMixin._contains_any_marker(text, orchestration_markers)
        has_dev = RouteGuardrailMixin._contains_any_marker(text, dev_markers)
        return has_distributed and (has_orchestration or has_dev)

    @staticmethod
    def _detect_delegate_request_v2(
        query_text: str,
        *,
        preferred_target: Any = None,
        preferred_mode: Any = None,
    ) -> Dict[str, Any]:
        return detect_delegate_request(
            query_text,
            preferred_target=preferred_target,
            preferred_mode=preferred_mode,
        )

    @staticmethod
    def _looks_like_host_path_file_task_v2(query_text: str) -> bool:
        """True when the user points at a host/local path outside the archive warehouse."""
        text = str(query_text or "").strip()
        if not text:
            return False
        lowered = text.lower()
        host_markers = (
            "\u672c\u673a",  # 本机
            "\u672c\u5730\u6587\u4ef6",  # 本地文件
            "\u684c\u9762",  # 桌面
            "/home/",
            "/Users/",
            "/root/",
            "c:\\",
            "d:\\",
            "~/",
            "wsl",
            "home_fixtures",
        )
        if any(marker in lowered or marker in text for marker in host_markers):
            return True
        # Absolute unix-like path with a filename-ish token.
        if "/" in text and any(
            token in lowered
            for token in (".txt", ".md", ".pdf", ".docx", ".xlsx", ".csv", ".json", ".py")
        ):
            # Avoid treating warehouse-relative paths as host paths.
            if not any(
                prefix in lowered
                for prefix in ("library/", "notes/", "source_hub/", "temp/", "data/chaco/")
            ):
                return True
        return False

    @staticmethod
    def _extract_host_path_candidates(text: str) -> List[str]:
        raw = str(text or "")
        if not raw:
            return []
        patterns = (
            r"(?P<p>[A-Za-z]:[\\/][^\s\"'`，。；;、]*)",
            r"(?P<p>/(?:home|Users|root|mnt|opt|var|tmp|data)[^\s\"'`，。；;、]*)",
            r"(?P<p>~/(?:[^\s\"'`，。；;、]+)?)",
        )
        found: List[str] = []
        for pattern in patterns:
            for match in re.finditer(pattern, raw):
                token = str(match.group("p") or "").strip().rstrip("/.,;:)")
                if token and token not in found:
                    found.append(token)
        return found

    @staticmethod
    def _is_overbroad_host_search_root(path_text: str) -> bool:
        """Mirror toolkit policy: bare /, /home, /Users, /root, /home/<user> are too wide."""
        text = str(path_text or "").strip().replace("\\", "/")
        if not text:
            return False
        if text.startswith("~/") and text.count("/") >= 2:
            return False
        if text in {"~", "~/"}:
            return True
        if text in {"/", "/home", "/Users", "/root"}:
            return True
        parts = [p for p in text.split("/") if p]
        if len(parts) == 1 and parts[0] in {"home", "Users", "root"}:
            return True
        if len(parts) == 2 and parts[0] in {"home", "Users"}:
            return True
        return False

    @classmethod
    def _has_concrete_external_search_root(cls, text: str) -> bool:
        tokens = cls._extract_host_path_candidates(text)
        concrete = [t for t in tokens if not cls._is_overbroad_host_search_root(t)]
        if concrete:
            return True
        lowered = str(text or "").lower()
        # Named folders count as a usable range even without absolute path.
        named = (
            "downloads",
            "documents",
            "desktop",
            "home_fixtures",
            "下载",
            "文档",
            "桌面",
            "项目目录",
        )
        return any(token in lowered for token in named)

    @staticmethod
    def _task_plan_package(task_plan: Dict[str, Any]) -> Dict[str, Any]:
        """Read the package from either envelope key.

        The supervisor envelope carries ``package`` (model-facing) while the
        handed-off task input uses ``confirmed_task_package``.  Guardrails run
        on the former and follow-up checks on the latter; both must resolve.
        """
        plan = task_plan if isinstance(task_plan, dict) else {}
        for key in ("confirmed_task_package", "package"):
            candidate = plan.get(key)
            if isinstance(candidate, dict):
                return candidate
        return {}

    @classmethod
    def _task_package_material_paths(cls, task_plan: Dict[str, Any]) -> List[str]:
        pkg = cls._task_plan_package(task_plan)
        if not pkg:
            return []
        paths: List[str] = []
        for item in pkg.get("materials") or []:
            if isinstance(item, dict):
                path = str(item.get("path") or "").strip()
                if path:
                    paths.append(path)
            else:
                text = str(item or "").strip()
                if text:
                    paths.append(text)
        return paths

    @classmethod
    def _task_package_ask_blob(cls, task_plan: Dict[str, Any]) -> str:
        pkg = cls._task_plan_package(task_plan)
        if not pkg:
            return ""
        chunks: List[str] = []
        for key in ("open_questions", "requirements", "constraints", "background", "assumptions"):
            value = pkg.get(key)
            if isinstance(value, list):
                chunks.extend(str(x) for x in value)
            elif value:
                chunks.append(str(value))
        return "\n".join(chunks)

    @classmethod
    def _external_file_find_needs_search_root_clarification(
        cls,
        *,
        query: str,
        task_plan: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """True when host-file find lacks a narrow search_root (or only has bare home)."""
        text = str(query or "").strip()
        if not text:
            return False
        if cls._has_explicit_archive_source_v2(text):
            return False
        # Must look like finding a host/local file, not general coding.
        find_markers = ("找", "查找", "定位", "搜", "寻找", "find", "locate", "search")
        hostish = cls._looks_like_host_path_file_task_v2(text) or any(
            marker in text for marker in ("本机", "本地文件", "家目录", "全盘")
        )
        if not hostish or not any(marker in text.lower() or marker in text for marker in find_markers):
            return False

        plan = task_plan if isinstance(task_plan, dict) else {}
        material_paths = cls._task_package_material_paths(plan)
        material_blob = "\n".join(material_paths)
        ask_blob = cls._task_package_ask_blob(plan)

        # Model already put the range question into the package → force ask, don't execute.
        ask_markers = (
            "search_root",
            "目录范围",
            "大概目录",
            "哪个目录",
            "哪里",
            "提供大致",
            "需要用户提供",
            "先追问",
            "先确认范围",
        )
        if any(marker in ask_blob for marker in ask_markers) and not any(
            (not cls._is_overbroad_host_search_root(p)) and bool(str(p or "").strip())
            for p in material_paths
        ):
            return True

        # Concrete roots only count from the user query or materials.path — never from
        # open_questions examples like “例如 Downloads/文档/桌面”.
        evidence = f"{text}\n{material_blob}".strip()
        if cls._has_concrete_external_search_root(evidence):
            return False

        tokens = cls._extract_host_path_candidates(evidence)
        if tokens and all(cls._is_overbroad_host_search_root(t) for t in tokens):
            return True
        if not tokens:
            return True
        return False

    @staticmethod
    def _build_search_root_clarification_reply(query_text: str) -> str:
        text = str(query_text or "").strip()
        snippet = text if len(text) <= 120 else text[:120] + "..."
        return (
            "我可以帮你找，但需要一个更具体的目录范围，不会全盘或整个家目录扫描。\n\n"
            f"当前请求：{snippet}\n\n"
            "请告诉我大概在哪个文件夹，例如：下载（Downloads）、文档（Documents）、桌面，"
            "或某个项目路径。给到具体目录后我再去找并放到临时区。"
        )

    @staticmethod
    def _infer_schedule_kind(raw_kind: Any, query_text: str) -> str:
        """Reminder vs timed task, from the request only (never invents a time)."""
        from server.app.core_tool.core.schedule_intent import KIND_REMINDER, KIND_TASK, infer_kind

        query = str(query_text or "")
        explicit = str(raw_kind or "").strip()
        if explicit.lower() in {"screenshot", "open_app", "schedule"}:
            explicit = ""
        if RouteGuardrailMixin._looks_like_timed_task_write_action(query):
            return KIND_TASK
        if RouteGuardrailMixin._looks_like_schedule_write_action(query):
            return KIND_REMINDER
        if RouteGuardrailMixin._looks_like_life_data_lookup_query(query):
            return ""
        if explicit:
            resolved = infer_kind(explicit, query)
            if resolved == KIND_REMINDER and RouteGuardrailMixin._looks_like_schedule_write_action(query):
                return KIND_REMINDER
            if resolved == KIND_TASK and RouteGuardrailMixin._looks_like_timed_task_write_action(query):
                return KIND_TASK
        return ""
