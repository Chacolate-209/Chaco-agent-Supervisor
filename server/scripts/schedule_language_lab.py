from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional


PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


MINIMAL_FIELDS = (
    "affairs",
    "time_text",
    "repeat_type",
    "repeat_weekdays",
    "kind",
)


RECOMMENDED_PROMPT = """
你是“日程语言意图抽取器”。
你的任务不是生成最终日期时间，而是把用户原话里的“日程意图”抽成最小 JSON。

只返回一个 JSON 对象，不要加 markdown，不要解释，不要补充多余字段。

固定 schema:
{
  "affairs": "事项文本",
  "time_text": "原话里的时间短语",
  "repeat_type": "none|daily|weekly|weekdays|weekends",
  "repeat_weekdays": [0, 2, 4],
  "kind": "schedule|wake"
}

字段规则:
1. affairs:
   - 只保留事项本身，去掉时间描述。
   - 不要写成完整口语句子，尽量简洁。
2. time_text:
   - 必须保留用户原话中的时间短语。
   - 不要改写成最终 datetime。
   - 例如："明天早上九点"、"两小时后"、"每周一三五晚上八点"。
3. repeat_type:
   - none: 一次性日程
   - daily: 每天 / 每日
   - weekly: 每周明确指定某几天
   - weekdays: 工作日 / 周一到周五
   - weekends: 周末
4. repeat_weekdays:
   - 只在 repeat_type=weekly 时填写。
   - 使用 0=周一, 1=周二, 2=周三, 3=周四, 4=周五, 5=周六, 6=周日。
   - 非 weekly 时必须返回 []。
5. kind:
   - schedule: 到点提醒、通知
   - wake: 到点唤醒主管，让主管结合上下文继续判断和执行

硬规则:
- 不要输出 date、datetime、priority、remind_before_minutes、agent_target、agent_task、operation。
- 不确定时，kind 默认 schedule。
- 如果是 wake，也只返回上面 5 个字段，不要扩展 schema。
- 每周多天必须拆成数组，例如“每周一三五” -> [0, 2, 4]。

示例1:
用户: 每周一三五早上九点提醒我运动
输出:
{"affairs":"运动","time_text":"每周一三五早上九点","repeat_type":"weekly","repeat_weekdays":[0,2,4],"kind":"schedule"}

示例2:
用户: 工作日上午九点提醒我写日报
输出:
{"affairs":"写日报","time_text":"工作日上午九点","repeat_type":"weekdays","repeat_weekdays":[],"kind":"schedule"}

示例3:
用户: 明天上午十点自动整理日报
输出:
{"affairs":"整理日报","time_text":"明天上午十点","repeat_type":"none","repeat_weekdays":[],"kind":"wake"}
""".strip()


def _infer_kind(text: str, explicit: Optional[str] = None) -> str:
    kind = str(explicit or "").strip().lower()
    if kind in {"schedule", "wake"}:
        return kind

    wake_keywords = ("唤醒", "自动", "执行", "整理", "处理", "提交", "生成", "发送")
    if any(token in text for token in wake_keywords):
        return "wake"
    return "schedule"


def _normalize_repeat_type(value: Any, text: str) -> str:
    repeat_type = str(value or "").strip().lower()
    if repeat_type in {"none", "daily", "weekly", "weekdays", "weekends"}:
        return repeat_type

    if "工作日" in text or "周一到周五" in text:
        return "weekdays"
    if "周末" in text:
        return "weekends"
    if "每天" in text or "每日" in text:
        return "daily"
    if "每周" in text or "每星期" in text:
        return "weekly"
    return "none"


def _normalize_weekdays(value: Any) -> list[int]:
    if value is None:
        return []
    if isinstance(value, str):
        source = [part.strip() for part in value.split(",")]
    elif isinstance(value, (list, tuple, set)):
        source = list(value)
    else:
        source = [value]

    result: list[int] = []
    for item in source:
        try:
            weekday = int(item)
        except (TypeError, ValueError):
            continue
        if 0 <= weekday <= 6 and weekday not in result:
            result.append(weekday)
    result.sort()
    return result


def sanitize_intent(payload: dict[str, Any], user_text: str) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("LLM output must be a JSON object.")

    affairs = str(payload.get("affairs") or "").strip()
    time_text = str(payload.get("time_text") or "").strip()
    repeat_type = _normalize_repeat_type(payload.get("repeat_type"), user_text)
    repeat_weekdays = _normalize_weekdays(payload.get("repeat_weekdays"))
    kind = _infer_kind(user_text, payload.get("kind"))

    if not affairs:
        raise ValueError("Missing affairs.")
    if not time_text:
        raise ValueError("Missing time_text.")
    if repeat_type != "weekly":
        repeat_weekdays = []

    return {
        "affairs": affairs,
        "time_text": time_text,
        "repeat_type": repeat_type,
        "repeat_weekdays": repeat_weekdays,
        "kind": kind,
    }


def build_service_payload(intent: dict[str, Any], user_text: str) -> dict[str, Any]:
    return {
        "affairs": intent["affairs"],
        "text": user_text,
        "time_text": intent["time_text"],
        "repeat_type": intent["repeat_type"],
        "repeat_weekdays": intent["repeat_weekdays"],
        "kind": intent["kind"],
        "source": "schedule_language_lab",
    }


def parse_json_object(raw: str) -> dict[str, Any]:
    payload = json.loads(raw)
    if not isinstance(payload, dict):
        raise ValueError("JSON root must be an object.")
    return payload


def run_llm(user_text: str) -> str:
    from server.app.core_tool.core.chat_llm import Chat_llm

    return Chat_llm(message=user_text, prompt=RECOMMENDED_PROMPT, flag=0)


@dataclass(frozen=True)
class LabCase:
    name: str
    text: str
    expected_intent: dict[str, Any]


LAB_CASES = [
    LabCase(
        name="once_reminder",
        text="明天早上九点提醒我开会",
        expected_intent={
            "affairs": "开会",
            "time_text": "明天早上九点",
            "repeat_type": "none",
            "repeat_weekdays": [],
            "kind": "schedule",
        },
    ),
    LabCase(
        name="weekdays_reminder",
        text="工作日上午九点提醒我写日报",
        expected_intent={
            "affairs": "写日报",
            "time_text": "工作日上午九点",
            "repeat_type": "weekdays",
            "repeat_weekdays": [],
            "kind": "schedule",
        },
    ),
    LabCase(
        name="weekly_multi_day",
        text="每周一三五早上九点提醒我运动",
        expected_intent={
            "affairs": "运动",
            "time_text": "每周一三五早上九点",
            "repeat_type": "weekly",
            "repeat_weekdays": [0, 2, 4],
            "kind": "schedule",
        },
    ),
    LabCase(
        name="weekend_reminder",
        text="周末晚上八点提醒我复盘",
        expected_intent={
            "affairs": "复盘",
            "time_text": "周末晚上八点",
            "repeat_type": "weekends",
            "repeat_weekdays": [],
            "kind": "schedule",
        },
    ),
    LabCase(
        name="agent_once",
        text="明天上午十点自动整理日报",
        expected_intent={
            "affairs": "整理日报",
            "time_text": "明天上午十点",
            "repeat_type": "none",
            "repeat_weekdays": [],
            "kind": "wake",
        },
    ),
]


def _print_case_preview(case: LabCase) -> None:
    print(f"[{case.name}]")
    print(f"text: {case.text}")
    print("expected_intent:")
    print(json.dumps(case.expected_intent, ensure_ascii=False, indent=2))
    print()


def _print_service_preview(user_text: str, intent: dict[str, Any]) -> None:
    print("service_payload:")
    print(json.dumps(build_service_payload(intent, user_text), ensure_ascii=False, indent=2))

    try:
        from server.app.core_tool.core.main_manager.schedule_service import normalize_schedule_payload

        normalized = normalize_schedule_payload(
            build_service_payload(intent, user_text),
            current_input=user_text,
            default_source="schedule_language_lab",
        )
    except Exception as exc:
        print(f"service_normalized_error: {exc}")
        return

    print("service_normalized:")
    print(json.dumps(normalized, ensure_ascii=False, indent=2))


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Independent lab for schedule language prompt and minimal parameter design."
    )
    parser.add_argument("--show-prompt", action="store_true", help="Print the recommended prompt.")
    parser.add_argument("--list-cases", action="store_true", help="Print built-in regression cases.")
    parser.add_argument("--case", help="Run one built-in case by name.")
    parser.add_argument("--text", help="User text for one-off testing.")
    parser.add_argument("--mock-json", help="Mock LLM JSON output for local validation.")
    parser.add_argument("--run-llm", action="store_true", help="Call the configured LLM with the lab prompt.")
    parser.add_argument(
        "--preview-service",
        action="store_true",
        help="Also show the payload and current production normalization result.",
    )
    args = parser.parse_args()

    if args.show_prompt:
        print("minimal_fields:", ", ".join(MINIMAL_FIELDS))
        print()
        print(RECOMMENDED_PROMPT)
        print()

    if args.list_cases:
        for case in LAB_CASES:
            _print_case_preview(case)

    selected_case: Optional[LabCase] = None
    if args.case:
        selected_case = next((case for case in LAB_CASES if case.name == args.case), None)
        if selected_case is None:
            raise SystemExit(f"Unknown case: {args.case}")

    user_text = args.text or (selected_case.text if selected_case else "")
    if not user_text:
        return 0

    if args.mock_json:
        raw = args.mock_json
    elif args.run_llm:
        raw = run_llm(user_text)
    elif selected_case:
        raw = json.dumps(selected_case.expected_intent, ensure_ascii=False)
    else:
        raise SystemExit("Provide --mock-json, --run-llm, or --case.")

    print("user_text:")
    print(user_text)
    print()
    print("raw_output:")
    print(raw)
    print()

    parsed = parse_json_object(raw)
    intent = sanitize_intent(parsed, user_text)

    print("sanitized_intent:")
    print(json.dumps(intent, ensure_ascii=False, indent=2))
    print()

    if args.preview_service:
        _print_service_preview(user_text, intent)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
