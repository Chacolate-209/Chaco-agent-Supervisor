"""信源周报：每频道每周一份，只含描述与清单，不复制全文。"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.extend_util.source_hub.materials import publish as publish_module


def assert_true(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


class _FakeItem:
    def __init__(self, payload):
        self._payload = payload

    def to_dict(self):
        return dict(self._payload)


class _FakeChacoManager:
    def __init__(self, root: Path):
        self.chaco_folder = str(root)
        self.summaries = []

    def generate_file_summaries_for_new_files(self, paths, metadata=None):
        self.summaries.extend(paths)

    def _clear_file_search_cache(self):
        return None


def _item(item_id, channel, title, week_date, summary):
    return _FakeItem(
        {
            "item_id": item_id,
            "channel": channel,
            "title": title,
            "summary": summary,
            "url": f"https://example.com/{item_id}",
            "created_at": week_date,
            "status": "saved",
            "tags": ["AI", "Agent"],
        }
    )


def test_digest_markdown_has_description_and_list_without_full_text() -> None:
    full_text = "这是整篇原文。" * 500
    markdown = publish_module._digest_markdown(
        channel="bilibili",
        week="2026-W46",
        items=[
            {
                "title": "视频一",
                "summary": full_text,
                "url": "https://example.com/v1",
                "created_at": "2026-11-12T08:00:00+00:00",
                "status": "saved",
            }
        ],
    )
    assert_true(markdown.startswith("# 知识周报 · B站 · 2026-W46"), "digest title is wrong")
    assert_true("该周共收录 1 条" in markdown, "digest lost the description")
    assert_true("## 清单" in markdown, "digest lost the list")
    assert_true("**视频一**" in markdown, "digest lost the item title")
    assert_true(full_text not in markdown, "digest inlined the full article text")
    assert_true(len(markdown) < 2000, f"digest is unexpectedly large: {len(markdown)}")


def test_publish_groups_one_digest_per_channel_per_week() -> None:
    items = {
        "a": _item("a", "topic_news", "新闻A", "2026-11-10T08:00:00+00:00", "摘要A"),
        "b": _item("b", "topic_news", "新闻B", "2026-11-12T08:00:00+00:00", "摘要B"),
        "c": _item("c", "github", "仓库C", "2026-11-11T08:00:00+00:00", "摘要C"),
        "d": _item("d", "topic_news", "上周新闻", "2026-11-02T08:00:00+00:00", "摘要D"),
    }
    with tempfile.TemporaryDirectory() as temp_dir:
        root = Path(temp_dir)
        fake_manager = _FakeChacoManager(root)
        with (
            patch.object(publish_module, "chaco_manager", fake_manager),
            patch.object(
                publish_module.materials_library_store,
                "get_item",
                side_effect=lambda item_id: items.get(str(item_id)),
            ),
            patch.object(publish_module, "record_recent_imports", side_effect=lambda rows: None),
        ):
            result = publish_module.publish_items_to_chaco(
                ["a", "b", "c", "d"],
                destination="source_hub",
                as_digest=True,
            )
        files = sorted(str(path.relative_to(root)).replace("\\", "/") for path in root.rglob("*.md"))
        assert_true(result["published_count"] == 3, f"expected three digests, got {result['published_count']}")
        assert_true(
            files
            == [
                "weekly_reports/source_hub/2026-W45/topic_news.md",
                "weekly_reports/source_hub/2026-W46/github.md",
                "weekly_reports/source_hub/2026-W46/topic_news.md",
            ],
            f"digest files are not grouped correctly: {files}",
        )
        topic_digest = (root / "weekly_reports/source_hub/2026-W46/topic_news.md").read_text(encoding="utf-8")
        assert_true("新闻A" in topic_digest and "新闻B" in topic_digest, "topic digest lost items")
        assert_true("仓库C" not in topic_digest, "channel digests were mixed")
        assert_true(bool(fake_manager.summaries), "digest was not indexed for search")


def test_incremental_publish_merges_by_item_id() -> None:
    items = {
        "a": _item("a", "topic_news", "新闻A", "2026-11-10T08:00:00+00:00", "摘要A"),
        "b": _item("b", "topic_news", "新闻B", "2026-11-11T08:00:00+00:00", "摘要B"),
        "c": _item("c", "topic_news", "新闻C", "2026-11-12T08:00:00+00:00", "摘要C"),
    }
    with tempfile.TemporaryDirectory() as temp_dir:
        root = Path(temp_dir)
        fake_manager = _FakeChacoManager(root)
        with (
            patch.object(publish_module, "chaco_manager", fake_manager),
            patch.object(
                publish_module.materials_library_store,
                "get_item",
                side_effect=lambda item_id: items.get(str(item_id)),
            ),
            patch.object(publish_module, "record_recent_imports", side_effect=lambda rows: None),
        ):
            first = publish_module.publish_items_to_chaco(["a", "b"], destination="source_hub")
            second = publish_module.publish_items_to_chaco(["c", "a"], destination="source_hub")
        digest = (root / "weekly_reports/source_hub/2026-W46/topic_news.md").read_text(encoding="utf-8")
        sidecar = json.loads((root / "weekly_reports/source_hub/2026-W46/topic_news.json").read_text(encoding="utf-8"))
        assert_true(first["published_count"] == 1 and second["published_count"] == 1, "weekly digest should be one file")
        assert_true(all(title in digest for title in ("新闻A", "新闻B", "新闻C")), "later batch dropped earlier items")
        assert_true(digest.count("**新闻A**") == 1, "duplicate item was rendered twice")
        assert_true(len(sidecar["items"]) == 3, f"sidecar did not merge by item_id: {sidecar}")
        assert_true(second["published"][0]["item_count"] == 3, "published item_count is not the merged total")


def test_weekly_report_groups_cache_by_channel() -> None:
    from server.app.extend_util.source_hub.materials import service as service_module

    rows = [
        {"item_id": "a", "channel": "topic_news", "title": "新闻A", "summary": "摘要A", "url": "https://a", "created_at": "2026-11-10T08:00:00+00:00", "status": "saved", "media_type": "article", "tags": ["AI"], "extra": {}},
        {"item_id": "b", "channel": "topic_news", "title": "新闻B", "summary": "摘要B", "url": "https://b", "created_at": "2026-11-12T08:00:00+00:00", "status": "saved", "media_type": "article", "tags": [], "extra": {"last_pushed_at": "2026-11-13T00:00:00+00:00"}},
        {"item_id": "c", "channel": "github", "title": "仓库C", "summary": "摘要C", "url": "https://c", "created_at": "2026-11-11T08:00:00+00:00", "status": "saved", "media_type": "repo", "tags": [], "extra": {}},
        {"item_id": "d", "channel": "topic_news", "title": "上周", "summary": "摘要D", "url": "https://d", "created_at": "2026-11-02T08:00:00+00:00", "status": "saved", "media_type": "article", "tags": [], "extra": {}},
    ]
    with patch.object(service_module.materials_service, "list_items", return_value=rows):
        result = service_module.materials_service.weekly_report(week="2026-W46")
    channels = {row["channel"]: row for row in result["channels"]}
    assert_true(result["week"] == "2026-W46", f"week mismatch: {result}")
    assert_true(result["total"] == 3, f"unexpected total: {result['total']}")
    assert_true(set(channels) == {"topic_news", "github"}, f"channel grouping wrong: {set(channels)}")
    assert_true(channels["topic_news"]["count"] == 2, "topic_news count wrong")
    assert_true(bool(channels["topic_news"]["description"]), "weekly description missing")
    pushed = {item["item_id"] for item in channels["topic_news"]["items"] if item.get("pushed_at")}
    assert_true(pushed == {"b"}, f"pushed marker missing: {pushed}")


def test_default_publish_is_digest_only() -> None:
    with patch.object(publish_module, "publish_weekly_digests_to_chaco", return_value={"ok": True, "published_count": 1}) as digest:
        result = publish_module.publish_items_to_chaco(["x"], destination="source_hub")
        assert_true(result["published_count"] == 1, "digest route was not used")
        digest.assert_called_once()


def main() -> int:
    test_digest_markdown_has_description_and_list_without_full_text()
    test_publish_groups_one_digest_per_channel_per_week()
    test_default_publish_is_digest_only()
    test_weekly_report_groups_cache_by_channel()
    test_incremental_publish_merges_by_item_id()
    print("source hub digest tests passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
