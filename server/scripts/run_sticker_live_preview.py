from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import List

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server.app.core_tool.core.chat_llm import Chat_llm_raw
from server.app.core_tool.core.sticker_processor import build_sticker_prompt, process_stickers
from server.app.prompt.main_prompt import basic_chat_prompt
from server.app.prompt.mood_prompts import get_mood_state

RAW_MARKER_RE = re.compile(
    r"\[:(?P<simple>\w+):\]"
    r"|\[:(?P<missing_tail>\w+)\]"
    r"|(?<![\w\[])[:：](?P<colon>\w+)[:：](?!\w)"
)
RESOLVED_RE = re.compile(r"\[:(\w+):([^:\]]+):\]")


@dataclass
class Scenario:
    name: str
    mood_value: int
    variation_value: int
    user_input: str


SCENARIOS: List[Scenario] = [
    Scenario("calm_chat", 40, 0, "我刚忙完，来和你随便聊两句。"),
    Scenario("happy_praise", 65, 0, "我今天终于把拖了很久的事情搞定了，快夸我。"),
    Scenario("excited_boost", 85, 0, "我要出门见朋友了，给我一句很有劲的打气话。"),
    Scenario("depressed_comfort", 10, 1, "今天状态不太好，你安慰我两句吧。"),
    Scenario("calm_code", 40, 2, "顺手讲一下 Python 里 list 和 tuple 的区别。"),
    Scenario("happy_goodnight", 70, 2, "今天过得还不错，你跟我说句晚安吧。"),
]


def build_prompt(mood_value: int, variation_value: int) -> tuple[str, str, str]:
    mood_category, mood_info = get_mood_state(mood_value, variation_value)
    mood_name = str(mood_info.get("name") or "平静")
    mood_prompt = str(mood_info.get("prompt") or "")
    sticker_hint = build_sticker_prompt(mood_category)
    date_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    full_prompt = f"""当前时间：{date_str}
**当前心理状态：**
- 心情状态：{mood_name}
- 状态描述：{mood_prompt}
{basic_chat_prompt}
"""
    if sticker_hint:
        full_prompt += sticker_hint
    return mood_category, mood_name, full_prompt


def main() -> int:
    print("Sticker live preview")
    print("=" * 80)
    for index, case in enumerate(SCENARIOS, start=1):
        mood_category, mood_name, prompt = build_prompt(case.mood_value, case.variation_value)
        raw = Chat_llm_raw(message=case.user_input, prompt=prompt, history=None, flag=1)
        final = process_stickers(raw, mood_category=mood_category)
        raw_markers = [
            match.group("simple") or match.group("missing_tail") or match.group("colon")
            for match in RAW_MARKER_RE.finditer(raw or "")
        ]
        final_markers = RESOLVED_RE.findall(final or "")

        print(f"\n[{index}] {case.name}")
        print(f"mood={mood_category} / {mood_name}")
        print(f"user: {case.user_input}")
        print(f"raw_markers={raw_markers}")
        print(f"final_markers={final_markers}")
        print("raw:")
        print(raw or "<empty>")
        print("final:")
        print(final or "<empty>")
        print("-" * 80)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
