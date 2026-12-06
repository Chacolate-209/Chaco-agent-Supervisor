"""Regression for the per-CLI recent-special-ability cache."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.delegate_agent import special_ability_cache as cache
from server.app.core_tool.delegate_agent.ability_aliases import ABILITY_ALIASES


def main() -> None:
    # Every alias resolves to its canonical key, and no alias is claimed twice.
    seen: dict[str, str] = {}
    for key, aliases in ABILITY_ALIASES.items():
        for alias in aliases:
            resolved = cache._ability_key(alias)
            assert resolved == key, (alias, key, resolved)
            normalized = cache._normalize(alias).replace(" ", "")
            previous = seen.get(normalized)
            assert previous in (None, key), (alias, previous, key)
            seen[normalized] = key
    for generic in ("读写文件", "运行命令", "网页搜索", "Shell", "terminal"):
        assert cache._is_generic(generic), generic

    path = Path(tempfile.mkdtemp()) / "special-abilities.json"
    for index in range(10):
        cache.record(
            "codex",
            f"任务{index}",
            [f"能力{index}：说明"],
            at=f"2026-01-{index + 1:02d}T00:00:00Z",
            path=path,
        )
    rows = cache.recent("codex", path=path)
    assert len(rows) == cache.MAX_ENTRIES_PER_PROVIDER, rows
    assert rows[0]["task"] == "任务2", rows
    assert rows[-1]["task"] == "任务9", rows
    assert cache.recent_names("codex", path=path)[0] == "能力9"

    cache.record(
        "codex",
        "在 B 站找视频",
        ["电脑控制：控制桌面", "电脑控制：重复项", "图像生成：生成配图"],
        path=path,
    )
    names = cache.recent_names("codex", limit=4, path=path)
    assert {"电脑控制", "图像生成"} <= set(names[:2]), names

    # Aliases for the same tool collapse into one entry.
    cache.record(
        "codex",
        "桌面任务",
        ["桌面控制：点击与输入", "文生图：生成插图"],
        path=path,
    )
    names = cache.recent_names("codex", limit=4, path=path)
    assert names[0] == "电脑控制", names
    assert names[1] == "图像生成", names

    # Generic capabilities are rejected at intake.
    before = len(cache.recent("codex", path=path))
    cache.record(
        "codex",
        "B 站找视频",
        ["读写文件：读写本地文件", "运行命令：执行 shell", "网页搜索：搜索网页"],
        path=path,
    )
    assert len(cache.recent("codex", path=path)) == before
    cache.record("codex", "空", [], path=path)
    assert len(cache.recent("codex", path=path)) == before

    ranked = cache.ranked_tools("codex", "控制桌面找视频", limit=8, path=path)
    assert ranked and ranked[0]["key"] == "computer_control", ranked
    labels = cache.short_labels("codex", "控制桌面找视频", limit=8, path=path)
    assert labels and all(len(item) <= cache.MAX_PROMPT_ITEM_CHARS for item in labels), labels
    print("special ability cache tests passed")


if __name__ == "__main__":
    main()
