from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.file.file_agent.tools.file_tools import clear_search_doc_cache, smart_find_file
from server.app.core_tool.file.file_agent.tools.organizer import FileOrganizer


def _assert(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def _compact_files(result: Dict[str, Any]) -> List[Dict[str, Any]]:
    files = result.get("files") if isinstance(result, dict) else []
    out: List[Dict[str, Any]] = []
    for item in files if isinstance(files, list) else []:
        if not isinstance(item, dict):
            continue
        out.append(
            {
                "file_name": item.get("file_name"),
                "file_path": item.get("file_path"),
                "confidence": item.get("confidence"),
                "source": item.get("source"),
            }
        )
    return out


class _FixtureSummaryManager:
    def __init__(self, root: Path, summaries: Dict[str, Dict[str, Any]]) -> None:
        self.db_path = str(root / "file_summaries.json")
        self._summaries = summaries

    def get_all_summaries(self) -> Dict[str, Dict[str, Any]]:
        return self._summaries

    def get_summary(self, path: str) -> Dict[str, Any]:
        return dict(self._summaries.get(str(path or "").replace("\\", "/"), {}))

    def has_summary(self, path: str) -> bool:
        return str(path or "").replace("\\", "/") in self._summaries

    def increment_usage_count(self, path: str) -> bool:
        return self.has_summary(path)


def _build_fixture(root: Path) -> tuple[Any, _FixtureSummaryManager]:
    library = root / "library"
    notes = root / "notes"
    library.mkdir(parents=True)
    notes.mkdir(parents=True)
    fixture_rows = [
        ("library/paper_candidates-20261014.md", "paper candidate shortlist", "robotics paper candidates"),
        ("library/robotics-control-01.pdf", "机器人控制研究论文 PDF", "robot motion control research"),
        ("library/robotics-vision-02.pdf", "机器人视觉研究论文 PDF", "robot vision and navigation"),
        ("library/robotics-planning-03.pdf", "机器人规划研究论文 PDF", "robot task planning research"),
        ("library/general-handbook.pdf", "general employee handbook", "office policy reference"),
        ("notes/project-retrospective.md", "project retrospective", "engineering project lessons"),
        ("notes/meeting-notes.md", "weekly meeting notes", "team agenda and decisions"),
    ]
    summaries: Dict[str, Dict[str, Any]] = {}
    rel_paths: List[str] = []
    for rel_path, summary, preview in fixture_rows:
        path = root / rel_path
        path.write_text(f"{summary}\n{preview}\n", encoding="utf-8")
        rel_paths.append(rel_path)
        summaries[rel_path] = {
            "file_name": path.name,
            "file_path": rel_path,
            "file_type": "pdf" if path.suffix == ".pdf" else "document",
            "summary": summary,
            "content_preview": preview,
            "library_domain": "general",
            "source_module": "generated-fixture",
            "content_kind": "document",
            "tags": ["robotics"] if "robotics" in rel_path else ["general"],
            "usage_count": 0,
        }

    def normalize_path(path: str):
        rel_path = str(path or "").strip().replace("\\", "/").lstrip("./")
        return (root / rel_path).resolve(), rel_path

    manager = SimpleNamespace(
        chaco_folder=root,
        file_organizer=FileOrganizer(root),
        list_files=lambda _directory=".": list(rel_paths),
        file_exists=lambda path: (root / str(path or "").replace("\\", "/")).is_file(),
        normalize_path=normalize_path,
        current_found_file=None,
        current_found_files=[],
    )
    summary_manager = _FixtureSummaryManager(root, summaries)
    Path(summary_manager.db_path).write_text("{}", encoding="utf-8")
    return manager, summary_manager


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="chaco-file-quality-") as tmpdir:
        manager, summary_manager = _build_fixture(Path(tmpdir))
        with patch("server.app.core_tool.file.chaco_file_manager.chaco_manager", manager), patch(
            "server.app.core_tool.file.file_summary_manager.file_summary_manager", summary_manager
        ), patch("server.app.core_tool.file.file_agent.tools.file_tools._vector_search", return_value=[]):
            clear_search_doc_cache()
            anchor_query = "\u67e5\u627e\u5e76\u5b9a\u4f4d\u540d\u4e3a paper_candidates \u7684\u5f52\u6863\u6587\u4ef6"
            anchor_result = smart_find_file(anchor_query)
            anchor_files = anchor_result.get("files") if isinstance(anchor_result, dict) else []
            _assert(anchor_result.get("success") is True, "paper_candidates query should succeed")
            _assert(bool(anchor_files), "paper_candidates query should return files")
            _assert(
                str(anchor_files[0].get("file_name") or "").startswith("paper_candidates"),
                f"paper_candidates should rank first, got {anchor_files[0].get('file_name')!r}",
            )

            pdf_query = "\u67e5\u627e\u5e76\u5b9a\u4f4d\u8d44\u6599\u5e93\u4e2d\u5173\u4e8e\u673a\u5668\u4eba\u8bba\u6587\u7684 PDF \u5f52\u6863\u6587\u4ef6"
            pdf_result = smart_find_file(pdf_query)
            pdf_files = pdf_result.get("files") if isinstance(pdf_result, dict) else []
            _assert(pdf_result.get("success") is True, "PDF query should succeed")
            _assert(bool(pdf_files), "PDF query should return files")
            _assert(
                str(pdf_files[0].get("file_name") or "").lower().endswith(".pdf"),
                f"PDF query should rank a PDF first, got {pdf_files[0].get('file_name')!r}",
            )
            _assert(
                sum(1 for item in pdf_files[:5] if str(item.get("file_name") or "").lower().endswith(".pdf")) >= 3,
                "PDF query should keep PDF files in top results",
            )

            missing_topic_query = (
                "\u67e5\u627e\u5f52\u6863\u8d44\u6599\u5e93\u4e2d\u4e0e\u9500\u552e"
                "\u6570\u636e\u76f8\u5173\u7684\u6587\u4ef6\uff0c\u5982\u9500\u552e"
                "\u62a5\u8868\u3001\u4ea4\u6613\u8bb0\u5f55\u7b49"
            )
            missing_topic_result = smart_find_file(missing_topic_query)
    _assert(
        missing_topic_result.get("success") is False,
        "missing high-signal topic should not return generic documents",
    )

    print(
        json.dumps(
            {
                "ok": True,
                "checked_cases": [
                    "filename_anchor_first",
                    "extension_intent_pdf_first",
                    "missing_topic_rejects_generic_documents",
                ],
                "anchor_top": _compact_files(anchor_result)[:3],
                "pdf_top": _compact_files(pdf_result)[:5],
                "missing_topic": {
                    "success": missing_topic_result.get("success"),
                    "message": missing_topic_result.get("message"),
                },
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
