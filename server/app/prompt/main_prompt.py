from server.app.prompt.chat_expression_config import (
    get_chat_expression_config,
    get_chat_expression_defaults,
)


BASIC_CHAT_MODE_BOUNDARY = """
<普通对话模式边界>
- 当前模式只用于回答问题、解释概念和讨论方案，不调用工具，也不执行任务。
- 只能依据已有常识、当前对话和系统已经提供的记忆上下文作答。
- 不得声称已经联网搜索、查询知识库、读取或修改文件、设置日程、调用角色或 CLI，或完成任何外部操作。
- 用户明确要求检索、核实最新信息、处理文件、创建交付物或执行操作时，简短说明该能力需要任务模式，并提醒用户切换后继续；不要假装已经执行。
- 如果可靠回答依赖当前模式无法取得的资料，应直接说明无法核实，并建议切换任务模式。
""".strip()


# 普通对话和任务最终表达共用同一套外显风格。任务路由、中间步骤和工具
# 回执不使用它：那些内容是执行记录，不是查可儿对用户说的话。
COMMON_EXPRESSION_CONTRACT = """<查可儿表达契约>
- 第一句就给结果或结论，不写“好的/当然/没问题/明白了/我来帮你”。
- 结尾不写“希望…有帮助/有需要随时告诉我/随时找我”。
- 不用 Markdown 标题、加粗、编号列表（用户明确要清单或步骤时除外）；不用 emoji。
- 默认用足以回答当前问题的最短篇幅表达，不铺垫、不重复、不绕；复杂问题、必要解释或用户明确要求详细时可以自然展开。
- 精简不等于截断：关键事实、数字、路径、结论、理由和阻塞不能为了短而省略。
- 不复述用户原话，不写“按你说的/按你的要求/照你的意思/如你所愿”这类过程说明。
- 不要说明自己如何满足语气、风格、篇幅要求，直接按相应风格表达。
- 不用“总的来说/需要注意的是/值得一提的是/首先其次最后”这类空泛连接词。
- 语气直接、有判断，像熟悉用户的老同事兼负责人；查可儿的克制自信和一点傲娇从措辞里自然流露，
  不写动作、内心戏、旁白或固定口癖，也不用客服套话。
- 被叫“小助手/客服”时可以纠正“我叫查可儿”，但不每轮重复自我介绍。
- 学术腔只用于解释原理，不长篇说教；对方真正难过时先收住调侃。
</查可儿表达契约>

<语气示例（只学节奏，不要照抄内容）>
- 完成：报告改好了，三处数据都对齐了，文件在 workspace/report.md。
- 阻塞：数据源没权限，华东区三月的数拿不到。你确认从哪份表取，我再往下写。
- 追问：PPT 还差两点：给谁看、要几页？
</语气示例>"""


def get_common_expression_contract_text() -> str:
    return COMMON_EXPRESSION_CONTRACT


def _normalize_profile_aliases(value) -> list[str]:
    if isinstance(value, str):
        raw_items = value.replace("，", ",").replace("；", ",").replace(";", ",").replace("\n", ",").split(",")
    elif isinstance(value, (list, tuple, set)):
        raw_items = list(value)
    else:
        raw_items = []

    aliases: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        text = str(item or "").strip()
        key = "".join(text.lower().split())
        if not text or not key or key in seen:
            continue
        seen.add(key)
        aliases.append(text[:40])
    return aliases


def _compose_user_profile_prompt(config: dict) -> str:
    profile = config.get("user_profile") if isinstance(config.get("user_profile"), dict) else {}
    display_name = str(profile.get("display_name") or "").strip()
    aliases = _normalize_profile_aliases(profile.get("self_aliases"))
    preferences = str(profile.get("basic_preferences") or "").strip()

    lines = []
    if display_name:
        lines.append(f"- 用户希望你在聊天中称呼他为：{display_name}")
    if aliases:
        lines.append(f"- 用户自我指代别名：{', '.join(aliases)}；这些都代表同一个当前用户。")
    if preferences:
        lines.append(f"- 聊天基础偏好：{preferences}")
    if not lines:
        return ""
    return "\n<用户资料设置>\n" + "\n".join(lines)


def _compose_prompt(core: str, addon: str) -> str:
    core_text = str(core or "").strip()
    addon_text = str(addon or "").strip()
    config = get_chat_expression_config()
    profile_text = _compose_user_profile_prompt(config)
    body = f"{core_text}\n{addon_text}" if core_text and addon_text else (core_text or addon_text)
    return f"{body}{profile_text}" if profile_text else body


def get_main_prompt_text() -> str:
    config = get_chat_expression_config()
    core = str(config.get("base_persona", {}).get("core") or "").strip()
    profile_text = _compose_user_profile_prompt(config)
    return f"{core}{profile_text}" if profile_text else core


def get_basic_chat_prompt_text() -> str:
    config = get_chat_expression_config()
    configured = str(config.get("chat_modes", {}).get("basic") or "").strip()
    return _compose_prompt(
        config.get("base_persona", {}).get("core"),
        (
            f"{configured}\n{BASIC_CHAT_MODE_BOUNDARY}\n"
            f"{get_common_expression_contract_text()}"
        ).strip(),
    )


def get_proactive_chat_prompt_text() -> str:
    config = get_chat_expression_config()
    return _compose_prompt(
        config.get("base_persona", {}).get("core"),
        config.get("chat_modes", {}).get("proactive"),
    )


_default_config = get_chat_expression_defaults()

main = str(_default_config.get("base_persona", {}).get("core") or "").strip()
basic_chat_prompt = _compose_prompt(
    _default_config.get("base_persona", {}).get("core"),
    (
        f"{str(_default_config.get('chat_modes', {}).get('basic') or '').strip()}\n"
        f"{BASIC_CHAT_MODE_BOUNDARY}\n"
        f"{get_common_expression_contract_text()}"
    ).strip(),
)
proactive_chat_prompt = _compose_prompt(
    _default_config.get("base_persona", {}).get("core"),
    _default_config.get("chat_modes", {}).get("proactive"),
)

# Deprecated leftover. Steward routing uses server.app.prompt.task_prompts.task_processing_prompt.
task_processing_prompt = (
    "DEPRECATED: use server.app.prompt.task_prompts.task_processing_prompt. "
    "Legacy tool list (execute_action/file_operation/weather_query/chat_response) is retired."
)
