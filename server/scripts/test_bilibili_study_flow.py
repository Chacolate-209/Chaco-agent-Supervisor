"""Focused regression checks for retained Bilibili transcript study data."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from server.app.extend_util.source_hub.plugins.bilibili import service


def main() -> None:
    mismatch = service._title_transcript_quality(
        "鉴定程序员：Shell、Linux 与鸿蒙内核",
        "今天在贵阳品尝豆豉火锅、锅巴糍粑和刺梨汁。" * 20,
    )
    matched = service._title_transcript_quality(
        "知道这6个 AI Agent 术语",
        "这一段解释 AI Agent、工具调用和工作流的含义。" * 20,
    )
    assert mismatch["status"] == "needs_review"
    assert matched["status"] == "passed"
    with tempfile.TemporaryDirectory(prefix="bili-study-") as raw:
        root = Path(raw)
        transcripts = root / "transcripts"
        notes = root / "notes"
        audio = root / "audio"
        for directory in (transcripts, notes, audio):
            directory.mkdir()
        bvid = "BV1study"
        (transcripts / f"{bvid}.json").write_text(
            json.dumps(
                {
                    "full_text": "第一段内容\n\n第二段内容",
                    "engine": "test-asr",
                    "source": "asr",
                    "segments": [
                        {"start": 12, "end": 24, "text": "第一段内容"},
                        {"start": 36, "end": 48, "text": "第二段内容"},
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (notes / f"{bvid}.md").write_text("# 笔记\n\n保留原文后生成。", encoding="utf-8")
        cfg = SimpleNamespace(
            transcript_dir=str(transcripts),
            notes_dir=str(notes),
            transcribe=SimpleNamespace(audio_dir=str(audio)),
        )
        original_config = service.load_host_config
        original_channel_dir = service.channel_data_dir
        original_get_item = service.materials_service.get_item
        original_read = service.read_video_study
        original_model = service._ask_with_model
        original_study_model = service._study_model
        try:
            service.load_host_config = lambda: cfg
            service.channel_data_dir = lambda: root
            service.materials_service.get_item = lambda _item_id: {}
            study = service.read_video_study(bvid)
            assert study["transcript"]["text"] == "第一段内容\n\n第二段内容"
            assert study["transcript"]["segments"][0]["label"] == "00:00:12"
            assert study["notes"][0]["content"].startswith("# 笔记")

            service.read_video_study = lambda _bvid: study
            service._ask_with_model = lambda _q, context: f"依据转录回答 [S1]：{context[:8]}"
            answer = service.ask_video(bvid, "第一段讲了什么")
            assert answer["sources"][0]["ref"] == "S1"
            assert answer["transcript_version"] == study["transcript"]["version"]
            saved = json.loads((root / "studies" / f"{bvid}.json").read_text(encoding="utf-8"))
            assert saved["qa_history"][0]["question"] == "第一段讲了什么"

            service.read_video_study = original_read
            service._study_model = lambda _message, _prompt: json.dumps(
                {
                    "overall_summary": "先说明第一段，再说明第二段。",
                    "sections": [{"id": "O1", "summary": "介绍第一段内容。"}],
                },
                ensure_ascii=False,
            )
            outline = service.generate_outline(bvid)
            assert outline["sections"][0]["source_refs"] == ["S1", "S2"]
            assert outline["overall_summary"].startswith("先说明")
            record = service.save_learning_feedback(bvid, "我需要再确认第二段的前提。", source_refs=["S2"])
            assert record["sources"][0]["label"] == "00:00:36"
            service._study_model = lambda _message, _prompt: ""
            review = service.generate_review_note(bvid)
            assert "我需要再确认第二段的前提" in review["preview"]
            refreshed = service.read_video_study(bvid)
            assert refreshed["outline"]["sections"]
            assert refreshed["learning_records"][0]["record_id"] == record["record_id"]
            assert refreshed["review_notes"][0]["style"] == "interaction_review"
        finally:
            service.load_host_config = original_config
            service.channel_data_dir = original_channel_dir
            service.materials_service.get_item = original_get_item
            service.read_video_study = original_read
            service._ask_with_model = original_model
            service._study_model = original_study_model
    print('{"ok": true, "feature": "bilibili-study"}')


if __name__ == "__main__":
    main()
