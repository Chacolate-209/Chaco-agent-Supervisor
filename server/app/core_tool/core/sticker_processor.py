"""
Sticker prompt + post-processing helpers.

- `build_sticker_prompt(mood_category)`
  Build a compact prompt snippet describing how to use sticker keys.
- `process_stickers(text, mood_category=None)`
  Normalize model sticker syntax, resolve keys to files, and filter overflow.
"""
from __future__ import annotations

import json
import os
import random
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

def stickers_enabled() -> bool:
    """Stickers are parked for now; the whole feature is off unless opted in."""
    return str(os.getenv("CHACO_STICKERS_ENABLED", "")).strip().lower() in {"1", "true", "yes", "on"}


_REGISTRY: Optional[Dict[str, Any]] = None
_REGISTRY_PATH: Optional[str] = None

_MARKER_RE = re.compile(r"\[:(\w+):\]")
_RESOLVED_RE = re.compile(r"\[:(\w+):([^:\]]+):\]")
_COMBINED_MARKER_RE = re.compile(
    r"\[:(?P<resolved_key>\w+):(?P<resolved_file>[^:\]]+):\]"
    r"|\[:(?P<simple_key>\w+):\]"
)
_CODE_BLOCK_RE = re.compile(r"```[\s\S]*?```")
_CODE_PLACEHOLDER_RE = re.compile(r"\x00CODE_\d+\x00")
_WHITESPACE_RE = re.compile(r"\s+")

_SHORT_TEXT_STICKER_THRESHOLD = 80
_MEDIUM_TEXT_STICKER_THRESHOLD = 220
_LONG_TEXT_STICKER_THRESHOLD = 360
_FALLBACK_STICKER_PROBABILITY = 0.15

_PROMPT_SCENE_GROUPS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("问候收尾", ("greet", "cheer")),
    ("温和轻松", ("smile", "shy", "chill")),
    ("开心喜欢", ("happy", "proud", "love")),
    ("思考疑问", ("think", "confused", "speechless")),
    ("惊讶", ("shock",)),
    ("委屈疲惫", ("sad", "tired")),
    ("不满", ("angry",)),
)


def _get_registry() -> Dict[str, Any]:
    """Load and cache the sticker registry."""
    global _REGISTRY, _REGISTRY_PATH
    if _REGISTRY is not None:
        return _REGISTRY

    candidates: List[str] = []
    base = os.path.dirname(os.path.abspath(__file__))
    for up in range(6):
        parent = os.path.normpath(os.path.join(base, *[".."] * up))
        candidates.append(os.path.join(parent, "data", "sticker_registry.json"))

    for path in candidates:
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data.get("categories"), dict):
                    _REGISTRY = data
                    _REGISTRY_PATH = path
                    return _REGISTRY
            except Exception:
                continue

    _REGISTRY = {"version": 1, "categories": {}}
    return _REGISTRY


def _get_categories() -> Dict[str, Any]:
    reg = _get_registry()
    categories = reg.get("categories")
    return categories if isinstance(categories, dict) else {}


def _collect_available_keys(mood_category: str) -> List[str]:
    cats = _get_categories()
    if not cats:
        return []

    mood = str(mood_category or "calm").strip().lower()
    keys: List[str] = []
    for key, info in cats.items():
        if not isinstance(info, dict):
            continue
        moods = info.get("mood")
        if not isinstance(moods, list):
            continue
        if mood in moods:
            key_text = str(key).strip()
            if key_text:
                keys.append(key_text)
    return keys


def _build_scene_hint(keys: Sequence[str]) -> str:
    key_set = set(keys)
    grouped_keys: set[str] = set()
    parts: List[str] = []

    for label, group_keys in _PROMPT_SCENE_GROUPS:
        present = [key for key in group_keys if key in key_set]
        if not present:
            continue
        grouped_keys.update(present)
        parts.append(f"{label}:{','.join(present)}")

    extras = [key for key in keys if key not in grouped_keys]
    if extras:
        parts.append(f"其他:{','.join(extras)}")

    return "；".join(parts)


def _build_known_key_pattern(keys: Sequence[str]) -> str:
    escaped = [re.escape(key) for key in keys if key]
    escaped.sort(key=len, reverse=True)
    return "|".join(escaped)


def _normalize_marker_variants(text: str, keys: Sequence[str]) -> str:
    """Normalize loose model outputs such as `:smile:` or `[:smile]`."""
    pattern = _build_known_key_pattern(keys)
    if not pattern:
        return text

    text = re.sub(
        rf"\[:({pattern})\]",
        lambda match: f"[:{match.group(1)}:]",
        text,
    )
    text = re.sub(
        rf"(?<![\w\[])[:：]({pattern})[:：](?!\w)",
        lambda match: f"[:{match.group(1)}:]",
        text,
    )
    return text


def _count_visible_chars(text: str) -> int:
    stripped = _CODE_PLACEHOLDER_RE.sub("", text)
    stripped = _RESOLVED_RE.sub("", stripped)
    stripped = _MARKER_RE.sub("", stripped)
    stripped = _WHITESPACE_RE.sub("", stripped)
    return len(stripped)


def _compute_max_stickers(visible_chars: int) -> int:
    visible = max(0, int(visible_chars or 0))
    if visible <= _SHORT_TEXT_STICKER_THRESHOLD:
        return 1
    if visible <= _MEDIUM_TEXT_STICKER_THRESHOLD:
        return 2
    if visible <= _LONG_TEXT_STICKER_THRESHOLD:
        return 3

    extra = (visible - _LONG_TEXT_STICKER_THRESHOLD + 179) // 180
    return min(5, 3 + extra)


def build_sticker_prompt(mood_category: str = "calm") -> str:
    """Build a compact sticker hint with conservative sticker density."""
    if not stickers_enabled():
        return ""
    keys = _collect_available_keys(mood_category)
    if not keys:
        return ""

    scene_hint = _build_scene_hint(keys)
    return (
        "\n可插入表情[:key:]，只在语气明显时少量放句末或段末。"
        f"可选：{scene_hint}。"
        "默认整段0-2个，约200字最多2-3个；不要每句都加、不要连续堆叠、不要单独成行。"
        "严肃分析、代码、步骤说明通常不加。\n"
    )


def process_stickers(text: str, mood_category: Optional[str] = None) -> str:
    """
    Normalize sticker markers, resolve them to files, and filter overflow.

    Supported loose input formats:
    - `[:key:]`
    - `[:key]`
    - `:key:`
    - `：key：`
    """
    if not text or not isinstance(text, str):
        return text or ""

    if not stickers_enabled():
        # Stickers are hidden: drop any marker the model or history still carries
        # so raw `[:key:]` tokens never leak into the conversation text.
        return _COMBINED_MARKER_RE.sub("", text).strip()

    cats = _get_categories()
    if not cats:
        return text

    code_blocks: List[str] = []

    def _save_code(match: re.Match) -> str:
        code_blocks.append(match.group(0))
        return f"\x00CODE_{len(code_blocks) - 1}\x00"

    working = _CODE_BLOCK_RE.sub(_save_code, text)
    working = _normalize_marker_variants(working, cats.keys())
    matches = list(_COMBINED_MARKER_RE.finditer(working))
    visible_chars = _count_visible_chars(working)

    normalized_markers: List[Dict[str, Any]] = []
    for match in matches:
        key = match.group("resolved_key") or match.group("simple_key") or ""
        resolved_file = match.group("resolved_file") or ""
        info = cats.get(key)

        replacement = ""
        is_valid = False
        if isinstance(info, dict):
            files = info.get("files")
            if isinstance(files, list) and files:
                chosen_file = (
                    resolved_file
                    if resolved_file and resolved_file in files
                    else random.choice(files)
                )
                replacement = f"[:{key}:{chosen_file}:]"
                is_valid = True

        normalized_markers.append(
            {
                "start": match.start(),
                "end": match.end(),
                "replacement": replacement,
                "valid": is_valid,
            }
        )

    valid_count = sum(1 for item in normalized_markers if item["valid"])
    keep_limit = min(valid_count, _compute_max_stickers(visible_chars))

    rebuilt: List[str] = []
    last_index = 0
    kept_count = 0
    for item in normalized_markers:
        rebuilt.append(working[last_index:item["start"]])
        if item["valid"] and kept_count < keep_limit:
            rebuilt.append(item["replacement"])
            kept_count += 1
        last_index = item["end"]
    rebuilt.append(working[last_index:])
    working = "".join(rebuilt)

    if kept_count == 0 and mood_category:
        mood_keys = _collect_available_keys(mood_category)
        if mood_keys and random.random() < _FALLBACK_STICKER_PROBABILITY:
            chosen_key = random.choice(mood_keys)
            info = cats.get(chosen_key) or {}
            files = info.get("files")
            if isinstance(files, list) and files:
                chosen_file = random.choice(files)
                working = working.rstrip() + f" [:{chosen_key}:{chosen_file}:]"

    for index, block in enumerate(code_blocks):
        working = working.replace(f"\x00CODE_{index}\x00", block)

    return working
