from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Dict, List
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server.app.core_tool.core.sticker_processor import build_sticker_prompt, process_stickers

REGISTRY_PATH = ROOT / "data" / "sticker_registry.json"
RESOLVED_RE = re.compile(r"\[:(\w+):([^:\]]+):\]")
DEFAULT_MOODS = ("calm", "happy", "excited", "depressed")
MAX_PROMPT_LEN = 260


def load_registry() -> Dict[str, object]:
    with REGISTRY_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


def available_keys(registry: Dict[str, object], mood: str) -> List[str]:
    categories = registry.get("categories") or {}
    keys: List[str] = []
    for key, info in categories.items():
        if not isinstance(info, dict):
            continue
        moods = info.get("mood")
        if isinstance(moods, list) and mood in moods:
            keys.append(str(key))
    return keys


def test_prompt_compact_and_covers_keys(registry: Dict[str, object]) -> None:
    for mood in DEFAULT_MOODS:
        prompt = build_sticker_prompt(mood)
        keys = available_keys(registry, mood)
        assert prompt, f"empty prompt for mood={mood}"
        assert len(prompt) <= MAX_PROMPT_LEN, (
            f"prompt too long for mood={mood}: len={len(prompt)} > {MAX_PROMPT_LEN}"
        )
        missing = [key for key in keys if key not in prompt]
        assert not missing, f"prompt missing keys for mood={mood}: {missing}"


def test_marker_resolution() -> None:
    with patch("server.app.core_tool.core.sticker_processor.random.choice", side_effect=lambda seq: seq[0]):
        output = process_stickers("hello [:smile:]", mood_category=None)
    matches = RESOLVED_RE.findall(output)
    assert len(matches) == 1, f"expected 1 resolved sticker, got {matches}"
    assert matches[0][0] == "smile", f"unexpected resolved key: {matches[0][0]}"


def test_compat_colon_marker() -> None:
    with patch("server.app.core_tool.core.sticker_processor.random.choice", side_effect=lambda seq: seq[0]):
        output = process_stickers("hello :smile:", mood_category=None)
    matches = RESOLVED_RE.findall(output)
    assert len(matches) == 1 and matches[0][0] == "smile", f"compat :key: failed: {output}"


def test_compat_missing_tail_colon_marker() -> None:
    with patch("server.app.core_tool.core.sticker_processor.random.choice", side_effect=lambda seq: seq[0]):
        output = process_stickers("hello [:sad]", mood_category=None)
    matches = RESOLVED_RE.findall(output)
    assert len(matches) == 1 and matches[0][0] == "sad", f"compat [:key] failed: {output}"


def test_invalid_marker_removed() -> None:
    output = process_stickers("hello [:not_exist:]", mood_category=None)
    assert "[:not_exist:]" not in output, f"invalid marker not removed: {output}"


def test_medium_text_keeps_two_stickers() -> None:
    text = ("a" * 150) + " [:smile:] [:shy:]"
    with patch("server.app.core_tool.core.sticker_processor.random.choice", side_effect=lambda seq: seq[0]):
        output = process_stickers(text, mood_category=None)
    matches = RESOLVED_RE.findall(output)
    assert len(matches) == 2, f"expected 2 stickers for medium text, got {matches}"


def test_short_text_caps_to_one_sticker() -> None:
    text = ("a" * 30) + " [:smile:] [:shy:] [:cheer:]"
    with patch("server.app.core_tool.core.sticker_processor.random.choice", side_effect=lambda seq: seq[0]):
        output = process_stickers(text, mood_category=None)
    matches = RESOLVED_RE.findall(output)
    assert len(matches) == 1, f"expected short text capped to 1, got {matches}"


def test_around_200_chars_caps_to_two_stickers() -> None:
    text = ("a" * 200) + " [:smile:] [:shy:] [:cheer:]"
    with patch("server.app.core_tool.core.sticker_processor.random.choice", side_effect=lambda seq: seq[0]):
        output = process_stickers(text, mood_category=None)
    matches = RESOLVED_RE.findall(output)
    assert len(matches) == 2, f"expected around 200 chars capped to 2, got {matches}"


def test_long_text_allows_three_stickers() -> None:
    text = ("a" * 280) + " [:smile:] [:shy:] [:cheer:]"
    with patch("server.app.core_tool.core.sticker_processor.random.choice", side_effect=lambda seq: seq[0]):
        output = process_stickers(text, mood_category=None)
    matches = RESOLVED_RE.findall(output)
    assert len(matches) == 3, f"expected long text to allow 3, got {matches}"


def test_code_block_untouched() -> None:
    text = "```txt\n[:smile:]\n:shy:\n```\n正文"
    output = process_stickers(text, mood_category=None)
    assert output == text, f"code block content changed: {output}"


def test_fallback_append() -> None:
    with patch("server.app.core_tool.core.sticker_processor.random.random", return_value=0.0):
        with patch("server.app.core_tool.core.sticker_processor.random.choice", side_effect=lambda seq: seq[0]):
            output = process_stickers("plain text", mood_category="calm")
    matches = RESOLVED_RE.findall(output)
    assert len(matches) == 1, f"expected 1 fallback sticker, got {matches}"


def show_prompt_report(registry: Dict[str, object]) -> None:
    print("Prompt report")
    for mood in DEFAULT_MOODS:
        prompt = build_sticker_prompt(mood)
        keys = available_keys(registry, mood)
        print(f"\n[{mood}] len={len(prompt)} keys={len(keys)}")
        print(prompt.strip())


def main() -> int:
    registry = load_registry()

    test_prompt_compact_and_covers_keys(registry)
    test_marker_resolution()
    test_compat_colon_marker()
    test_compat_missing_tail_colon_marker()
    test_invalid_marker_removed()
    test_medium_text_keeps_two_stickers()
    test_short_text_caps_to_one_sticker()
    test_around_200_chars_caps_to_two_stickers()
    test_long_text_allows_three_stickers()
    test_code_block_untouched()
    test_fallback_append()

    show_prompt_report(registry)
    print("\nAll sticker prompt tests passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
