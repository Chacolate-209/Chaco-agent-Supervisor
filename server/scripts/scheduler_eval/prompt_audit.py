#!/usr/bin/env python3
"""Where the important rules actually sit in the supervisor prompt.

The supervisor reads the rendered prompt end to end, but position matters: a
rule at 60% depth competes with a dozen others.  This prints section sizes and
the depth of the phrases that decide dispatch behaviour.

    python server/scripts/scheduler_eval/prompt_audit.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import env_setup  # noqa: E402

env_setup.prepare()

from server.app.prompt.supervisor_prompt_v2 import task_processing_prompt as PROMPT  # noqa: E402

KEY_PHRASES = (
    ("写进同一条 query", "决策6 一次说全"),
    ("一个包本轮只派一次", "硬约束"),
    ("审计 pass 就", "硬约束"),
    ("agent=toolkit", "硬约束"),
    ("不是归档工具", "工作区"),
    ("不要咨询", "调研"),
    ("needs_fix 只修", "硬约束"),
    ("只输出一个 JSON", "输出"),
)


def main() -> int:
    total = len(PROMPT)
    print(f"static prompt: {total} chars, {PROMPT.count(chr(10)) + 1} lines\n")
    print(f"{'chars':>6} {'share':>6} {'cum':>6}  section")
    cursor = 0
    for part in re.split(r"\n(?=## )", PROMPT):
        cursor += len(part)
        title = part.splitlines()[0][:46]
        print(f"{len(part):>6} {len(part) / total:>6.1%} {cursor / total:>6.1%}  {title}")

    print("\nkey rules (offset / depth):")
    for phrase, label in KEY_PHRASES:
        index = PROMPT.find(phrase)
        if index < 0:
            print(f"  {label:<10} {phrase!r}: MISSING")
            continue
        print(f"  {label:<10} {phrase!r}: {index} ({index / total:.1%})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
