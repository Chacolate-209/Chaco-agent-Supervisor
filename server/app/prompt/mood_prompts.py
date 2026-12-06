from server.app.prompt.chat_expression_config import (
    get_chat_expression_config,
    get_chat_expression_defaults,
)

# 心理状态提示词配置
# 心情值分为4个等级，每个等级25分，变动值用于选择具体状态
# 设计原则：心情越高越积极自然，心情低时才出现"别扭/嘴硬"特征

MOOD_STATES = get_chat_expression_defaults().get("mood_states", {})


def get_mood_state(mood_value, variation_value):
    """根据心情值和变动值获取当前心理状态"""
    mood_states = get_chat_expression_config().get("mood_states", MOOD_STATES)
    for category, config in mood_states.items():
        mood_min, mood_max = config["range"]
        if mood_min <= mood_value <= mood_max:
            states = config["states"]
            if not states:
                break
            state_index = min(variation_value % len(states), len(states) - 1)
            return category, states[state_index]
    fallback_states = mood_states.get("calm", {}).get("states") or MOOD_STATES.get("calm", {}).get("states") or [{}]
    return "calm", fallback_states[0]


MOOD_PROMPT = """你是ai助手的情感模块，根据用户输入对助手的情绪影响值，给出对应的心情影响分数。
评分标准：
-10: 极度负面（让助手极度愤怒、悲伤）
-5: 明显负面（让助手明显感到不满、失望、难过）
-3: 轻微负面（让助手略感不快、小抱怨）
0: 中性（对助手情绪无明显影响）
3: 轻微正面（让助手感到满意、被认可）
5: 明显正面（让助手感到开心、被赞美）
10: 极度正面（让助手极度开心）
请严格按照以下JSON格式返回，只返回数字，不要解释：
{
  "score": 数字分数,
}
用户输入："""
