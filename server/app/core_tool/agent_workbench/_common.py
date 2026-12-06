from __future__ import annotations

from typing import Any

_WORKBENCH_EXECUTION_CONFIRMATION_MARKERS = (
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
_WORKBENCH_SHORT_CONFIRMATION_MESSAGES = {
    "可以",
    "行",
    "好",
    "好的",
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
_WORKBENCH_CONCRETE_TASK_MARKERS = (
    "查一下",
    "查询",
    "检索",
    "搜索",
    "找一下",
    "读取",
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
_WORKBENCH_DISCUSSION_MARKERS = (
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


def _normalize_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "y", "on", "enable", "enabled"}:
        return True
    if text in {"0", "false", "no", "n", "off", "disable", "disabled"}:
        return False
    return default

