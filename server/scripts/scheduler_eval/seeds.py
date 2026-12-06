"""Seed the isolated memory library: a programmer persona, global constraints
and reusable work experience.

Three deliberately different groups, because the supervisor must treat them
differently:

``CONSTRAINTS``
    ``memory_domain=preference`` + ``memory_role=constraint``.  Context Scout
    injects the top three into every prompt as "global preference constraints".
    A correct supervisor answers from them directly instead of re-retrieving.

``EXPERIENCE``
    ``memory_domain=event`` + ``memory_role=fact``.  These are *not* injected;
    they are only reachable through ``retrieve_context``.  They carry the
    reusable "how we did it last time" knowledge (experience cards).

``PROJECT``
    Same storage shape as experience but scoped to this project by predicate.
    Used to check that the supervisor recalls project decisions instead of
    inventing them.
"""

from __future__ import annotations

from typing import Any, Dict, List

PERSONA = {
    "name": "陈屿",
    "role": "全栈工程师（后端偏重）",
    "stack": "Python 3.11 + FastAPI + SQLAlchemy 2.0 + pytest；Vue3 + Vite + TypeScript",
    "style": "先看现有实现再动手；改动必须带测试；接口先定契约再写实现",
    "communication": "先结论后依据；短句；不要感叹号；不接受大段铺垫",
    "taboo": "不直接改生产库；不提交 .env；不用 force push；不加班赶无验收标准的活",
}

#: Injected by Context Scout into every prompt (max 3 are shown).
CONSTRAINTS: List[Dict[str, str]] = [
    {
        "predicate": "代码规范",
        "value": "Python 用 4 空格缩进，函数必须写类型注解，禁止裸 except。",
    },
    {
        "predicate": "协作禁忌",
        "value": "不要在没有验收标准的情况下开工；交付物必须说明怎么验证。",
    },
    {
        "predicate": "沟通偏好",
        "value": "先给结论再给依据，不用感叹号，不写超过三句的铺垫。",
    },
]

#: Reachable only via ``retrieve_context(source=memory)``; the "experience cards".
EXPERIENCE: List[Dict[str, str]] = [
    {
        "predicate": "经验·架构评审PPT结构",
        "value": (
            "上次做架构评审 PPT 用的结构是六段：现状与问题、候选方案对比、"
            "选型结论、迁移路径、风险与回滚、待决策项。评审人只关心选型结论和风险，"
            "所以结论页要放在前三页。"
        ),
    },
    {
        "predicate": "经验·代码评审清单",
        "value": (
            "代码评审按六项过：错误处理与边界、并发与幂等、日志与可观测性、"
            "测试覆盖、向后兼容、配置与密钥。每项只写发现的问题，不写表扬。"
        ),
    },
    {
        "predicate": "经验·技术调研流程",
        "value": (
            "技术调研四步：先把问题拆成可回答的子问题，再按官方文档/源码/二手博客分级取源，"
            "交叉验证冲突点，最后写结论与不确定性。二手来源必须能被官方来源印证。"
        ),
    },
    {
        "predicate": "经验·交付验收清单",
        "value": (
            "交付验收五项：能跑起来、有 README 说明怎么跑、有测试或自检脚本、"
            "有回滚方式、有已知限制。缺任一项就不算交付完成。"
        ),
    },
    {
        "predicate": "经验·日志规范",
        "value": (
            "日志用结构化字段（level/time/trace_id/module/message），"
            "禁止 print 调试，异常必须带上下文和堆栈，日志目录放 logs/ 且不进 git。"
        ),
    },
    {
        "predicate": "经验·测试写法",
        "value": (
            "测试按 arrange-act-assert 写，一个用例只验一个行为，"
            "外部依赖用假实现而不是网络，回归用例要能复现原 bug。"
        ),
    },
    {
        "predicate": "经验·API兼容策略",
        "value": (
            "接口变更走三步：先加新字段并双写，标记旧字段 deprecated 并给窗口期，"
            "窗口期后再删；破坏性变更必须带迁移说明和版本号。"
        ),
    },
    {
        "predicate": "经验·会议纪要模板",
        "value": (
            "纪要只记四块：结论、决定（含理由）、待办（谁/何时）、未决问题。"
            "不记录讨论过程。"
        ),
    },
]

#: Project-scoped decisions the supervisor should recall, not invent.
PROJECT: List[Dict[str, str]] = [
    {
        "predicate": "项目决策·接口超时处理",
        "value": (
            "Chaco 项目上月定的接口超时方案：外部 CLI 调用统一 180 秒上限，"
            "超时按可恢复失败处理并允许一次续跑，不重试第三次。"
        ),
    },
    {
        "predicate": "项目决策·任务包粒度",
        "value": (
            "Chaco 项目决定：一个任务包对应一个可验收成果；"
            "PPT 和配套讲稿算同一个成果，不拆两个包。"
        ),
    },
    {
        "predicate": "项目决策·发布节奏",
        "value": "Chaco 项目决定：周五不发布，发布必须有回滚脚本。",
    },
]


def _fact(
    *,
    subject: str,
    predicate: str,
    value: str,
    memory_domain: str,
    memory_role: str,
    source_type: str = "manual",
    status: str = "confirmed",
    evidence: str = "",
) -> Dict[str, Any]:
    return {
        "subject": subject,
        "predicate": predicate,
        "value": value,
        "text": f"{subject}的{predicate}：{value}",
        "memory_domain": memory_domain,
        "memory_role": memory_role,
        "fact_type": "fact",
        "status": status,
        "source_type": source_type,
        "evidence_text": evidence or value,
    }


def seed(*, verbose: bool = False) -> Dict[str, int]:
    """Write the persona/experience library into the isolated memory store."""
    from unittest.mock import patch

    from server.app.core_tool.core.main_manager import memory_graph_projector as projector_module
    from server.app.core_tool.core.tinydb_util import db_manager

    rows: List[Dict[str, Any]] = []
    for item in CONSTRAINTS:
        rows.append(
            _fact(
                subject="用户",
                predicate=item["predicate"],
                value=item["value"],
                memory_domain="preference",
                memory_role="constraint",
            )
        )
    for item in EXPERIENCE + PROJECT:
        rows.append(
            _fact(
                subject="用户",
                predicate=item["predicate"],
                value=item["value"],
                memory_domain="event",
                memory_role="fact",
            )
        )

    written = 0
    # Graph projection runs in a background thread against the same TinyDB
    # file; it is irrelevant to routing and only adds write races here.
    with patch.object(projector_module.memory_graph_projector, "schedule", lambda *a, **k: None):
        for row in rows:
            if db_manager.upsert_semantic_fact(row):
                written += 1
    if verbose:
        print(f"[seed] wrote {written} facts ({len(CONSTRAINTS)} constraints, "
              f"{len(EXPERIENCE)} experience, {len(PROJECT)} project)")
    return {
        "facts": written,
        "constraints": len(CONSTRAINTS),
        "experience": len(EXPERIENCE),
        "project": len(PROJECT),
    }


def write_scheduler_config(
    *,
    schedulable: List[str] | None = None,
    audit_provider: str = "codex",
) -> None:
    """Give the scheduler a realistic 3-CLI roster with distinct role tags."""
    from server.app.core_tool.delegate_agent.config import DelegateAgentConfigStore

    schedulable = schedulable or ["codex", "claude", "deepseek_harness"]
    store = DelegateAgentConfigStore()
    payload = store.load()
    policy = dict(payload.get("policy") or {})
    policy.update(
        {
            "enabled": True,
            "allowAutoForCode": True,
            "allowUserExplicitTargets": True,
            "schedulableProviders": schedulable,
            "auditProvider": audit_provider,
        }
    )
    payload["policy"] = policy
    store.save(payload)
