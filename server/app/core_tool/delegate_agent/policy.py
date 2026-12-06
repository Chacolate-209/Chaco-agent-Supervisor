from __future__ import annotations

import re
from typing import Any, Dict


_CODE_DOMAIN_MARKERS = (
    "code",
    "coding",
    "program",
    "programming",
    "script",
    "python",
    "javascript",
    "typescript",
    "java",
    "golang",
    "rust",
    "sql",
    "git",
    "api",
    "sdk",
    "function",
    "class",
    "vue",
    "react",
    "node",
    "代码",
    "编程",
    "程序",
    "脚本",
    "函数",
    "类",
    "接口",
    "仓库",
)

_CODE_ACTION_MARKERS = (
    "debug",
    "bug",
    "stack trace",
    "traceback",
    "refactor",
    "commit",
    "diff",
    "pull request",
    "pr review",
    "code review",
    "review code",
    "fix",
    "implement",
    "run command",
    "execute command",
    "terminal",
    "shell",
    "bash",
    "powershell",
    "pytest",
    "unittest",
    "命令行",
    "终端",
    "报错",
    "报异常",
    "调试",
    "修复",
    "实现",
    "开发",
    "编写",
    "运行命令",
    "执行命令",
    "写脚本",
    "改代码",
    "修改代码",
    "重构",
    "单元测试",
    "测试用例",
    "代码审查",
    "评审代码",
    "提交",
    "补丁",
)

_PROVIDER_MARKERS = (
    "codex",
    "claude",
    "opencode",
    "antigravity",
    "deepseek harness",
    "dsh",
)

_EXPLICIT_DELEGATE_VERBS = (
    "调用",
    "交给",
    "让",
    "借用",
    "转给",
    "切到",
    "切给",
    "用",
    "use",
    "call",
    "delegate",
    "route to",
    "ask",
    "hand off to",
)


def _contains_any(text: str, markers: tuple[str, ...]) -> bool:
    lowered = str(text or "").strip().lower()
    if not lowered:
        return False
    return any(marker.lower() in lowered for marker in markers)


def _contains_code_file_reference(text: str) -> bool:
    lowered = str(text or "").strip().lower()
    if not lowered:
        return False
    return bool(
        re.search(
            r"\.(py|js|jsx|ts|tsx|java|go|rs|sql|vue|sh|ps1|yaml|yml|toml|json)\b",
            lowered,
        )
    )


def looks_like_code_task(text: str) -> bool:
    query = str(text or "").strip()
    if not query:
        return False

    if _contains_any(query, _CODE_ACTION_MARKERS):
        return True
    if _contains_code_file_reference(query):
        return True
    return _contains_any(query, _CODE_DOMAIN_MARKERS) and _contains_any(
        query,
        _CODE_ACTION_MARKERS,
    )


def _has_provider_mention(text: str) -> str:
    lowered = str(text or "").strip().lower()
    for marker in _PROVIDER_MARKERS:
        if marker in lowered:
            return marker
    return ""


def _is_comparison_request(text: str) -> bool:
    lowered = str(text or "").strip().lower()
    if not lowered:
        return False
    comparison_markers = (
        "哪个",
        "哪一个",
        "还是",
        "对比",
        "比较",
        "区别",
        "vs",
        "versus",
        "compare",
        "difference",
        "better",
    )
    return any(marker in lowered for marker in comparison_markers)


def _has_explicit_provider_delegate(text: str, provider: str) -> bool:
    lowered = str(text or "").strip().lower()
    if not lowered or not provider:
        return False

    direct_patterns = (
        rf"(?:{'|'.join(re.escape(item) for item in _EXPLICIT_DELEGATE_VERBS)})\s*{re.escape(provider)}",
        rf"{re.escape(provider)}\s*(?:来|帮我|处理|执行|完成|看看|看下|review|fix|handle|help|work on)",
    )
    return any(re.search(pattern, lowered) for pattern in direct_patterns)


def detect_delegate_request(
    text: str,
    *,
    preferred_target: Any = None,
    preferred_mode: Any = None,
) -> Dict[str, Any]:
    query = str(text or "").strip()
    lowered = query.lower()
    target = str(preferred_target or "").strip().lower()
    mode = str(preferred_mode or "").strip().lower()

    requested = False
    resolved_mode = "local_external"
    resolved_target = ""

    if target:
        resolved_target = target

    if mode == "local_external":
        resolved_mode = mode

    provider = _has_provider_mention(lowered)
    if provider and not resolved_target:
        resolved_target = provider

    if (
        not requested
        and provider
        and not _is_comparison_request(query)
        and _has_explicit_provider_delegate(query, provider)
    ):
        requested = True

    if requested and provider and not resolved_target:
        resolved_target = provider

    if requested and not resolved_target:
        resolved_target = "auto"

    reason = "user_explicit" if requested else ""
    return {
        "requested": requested,
        "mode": resolved_mode,
        "target": resolved_target,
        "reason": reason,
    }
