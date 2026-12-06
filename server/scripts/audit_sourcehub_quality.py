from __future__ import annotations

"""Audit source artifacts that can be validated without an LLM.

The first check covers Bilibili title/transcript mix-ups.  Results are written
back to both the materials item and already-published warehouse summaries, so
the UI can show the warning and agent retrieval can exclude questionable data.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server.app.core_tool.file.file_summary_manager import file_summary_manager
from server.app.extend_util.source_hub.materials import materials_service
from server.app.extend_util.source_hub.plugins.bilibili.service import (
    _title_transcript_quality,
    _transcript_from_path,
)

MATERIAL_ROOT = ROOT / "data" / "source_hub" / "materials"


def _transcript_path(item: dict[str, Any]) -> Path | None:
    payload = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    raw_path = str(payload.get("transcript_path") or "").strip()
    candidates: list[Path] = []
    if raw_path:
        candidates.append(Path(raw_path))
    bvid = str(payload.get("bvid") or str(item.get("item_id") or "").split(":")[-1]).strip()
    if bvid:
        candidates.append(MATERIAL_ROOT / "archives" / "bilibili" / "transcripts" / f"{bvid}.json")
    for candidate in candidates:
        try:
            resolved = candidate.expanduser().resolve()
        except Exception:
            continue
        if resolved.is_file():
            return resolved
    return None


def audit(*, apply_changes: bool) -> dict[str, Any]:
    rows = materials_service.list_items(channel="bilibili", media_type="video", limit=10000)
    summaries = file_summary_manager.get_all_summaries() or {}
    results: list[dict[str, Any]] = []
    updated_summaries = 0
    for item in rows:
        path = _transcript_path(item)
        if path is None:
            continue
        transcript = _transcript_from_path(path)
        quality = _title_transcript_quality(
            str(item.get("title") or ""),
            str(transcript.get("text") or ""),
        )
        item_id = str(item.get("item_id") or "")
        results.append(
            {
                "item_id": item_id,
                "title": str(item.get("title") or ""),
                "transcript_path": str(path),
                **quality,
            }
        )
        if not apply_changes:
            continue
        payload = dict(item.get("payload") or {})
        payload["content_quality"] = quality
        item["payload"] = payload
        materials_service.save_item(item, status=str(item.get("status") or "saved"))

        folder_marker = item_id.replace(":", "-")
        for key, summary in summaries.items():
            if not isinstance(summary, dict):
                continue
            rel_path = str(summary.get("file_path") or key or "").replace("\\", "/")
            if str(summary.get("item_id") or "") != item_id and folder_marker not in rel_path:
                continue
            if file_summary_manager.update_summary_metadata(
                rel_path,
                item_id=item_id,
                quality_status=str(quality.get("status") or ""),
                quality_reason=str(quality.get("reason") or ""),
            ):
                updated_summaries += 1
    return {
        "ok": True,
        "apply": apply_changes,
        "checked": len(results),
        "needs_review": sum(row.get("status") == "needs_review" for row in results),
        "updated_summaries": updated_summaries,
        "items": results,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="persist quality metadata")
    args = parser.parse_args()
    print(json.dumps(audit(apply_changes=bool(args.apply)), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
