from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Tuple
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.file.file_agent.tools.file_tools import clear_search_doc_cache, smart_find_file
from server.app.core_tool.file.file_agent.tools.organizer import FileOrganizer


def _build_fixture(root: Path, file_count: int) -> Tuple[List[str], Dict[str, Dict[str, Any]]]:
    library_dir = root / "library"
    library_dir.mkdir(parents=True, exist_ok=True)

    rel_paths: List[str] = []
    summaries: Dict[str, Dict[str, Any]] = {}
    for index in range(file_count):
        if index % 50 == 0:
            file_name = f"alpha_revenue_report_{index:05d}.md"
            summary = "alpha revenue report customer order finance dashboard"
            preview = "alpha revenue report with customer order details and finance metrics"
            domain = "general"
            tags = ["alpha", "revenue", "finance"]
        elif index % 37 == 0:
            file_name = f"alpha_news_digest_{index:05d}.md"
            summary = "alpha revenue news digest market update"
            preview = "news article about alpha revenue market update"
            domain = "topic_news"
            tags = ["topic-news", "alpha"]
        else:
            file_name = f"generic_archive_note_{index:05d}.md"
            summary = f"generic archive note {index} project reference"
            preview = f"generic reference material {index}"
            domain = "general"
            tags = ["generic"]

        rel_path = f"library/{file_name}"
        (library_dir / file_name).write_text(f"# {file_name}\n\n{preview}\n", encoding="utf-8")
        rel_paths.append(rel_path)
        summaries[rel_path] = {
            "file_name": file_name,
            "file_path": rel_path,
            "file_type": "document",
            "summary": summary,
            "content_preview": preview,
            "library_domain": domain,
            "source_module": "perf-fixture",
            "content_kind": "source_material",
            "tags": tags,
            "usage_count": index % 7,
        }

    return rel_paths, summaries


class FakeSummaryManager:
    def __init__(self, db_path: Path, summaries: Dict[str, Dict[str, Any]]) -> None:
        self.db_path = str(db_path)
        self._summaries = summaries
        self.calls: Dict[str, int] = {
            "get_all_summaries": 0,
            "get_summary": 0,
            "has_summary": 0,
            "increment_usage_count": 0,
        }

    def get_all_summaries(self) -> Dict[str, Dict[str, Any]]:
        self.calls["get_all_summaries"] += 1
        return self._summaries

    def get_summary(self, path: str) -> Dict[str, Any]:
        self.calls["get_summary"] += 1
        return dict(self._summaries.get(str(path or "").replace("\\", "/"), {}))

    def has_summary(self, path: str) -> bool:
        self.calls["has_summary"] += 1
        return str(path or "").replace("\\", "/") in self._summaries

    def increment_usage_count(self, path: str) -> bool:
        self.calls["increment_usage_count"] += 1
        return str(path or "").replace("\\", "/") in self._summaries


def _make_fake_manager(root: Path, rel_paths: List[str]) -> Tuple[Any, Dict[str, int]]:
    calls = {"list_files": 0}

    def list_files(_directory: str = ".") -> List[str]:
        calls["list_files"] += 1
        return list(rel_paths)

    def normalize_path(path: str):
        rel_path = str(path or "").strip().replace("\\", "/").lstrip("./")
        return (root / rel_path).resolve(), rel_path

    return SimpleNamespace(
        chaco_folder=root,
        file_organizer=FileOrganizer(root),
        list_files=list_files,
        file_exists=lambda path: (root / str(path or "").replace("\\", "/")).is_file(),
        normalize_path=normalize_path,
        current_found_file=None,
    ), calls


def _compact(result: Dict[str, Any], limit: int = 5) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for item in (result.get("files") or [])[:limit]:
        out.append(
            {
                "file_name": item.get("file_name"),
                "file_path": item.get("file_path"),
                "domain": item.get("library_domain"),
                "confidence": item.get("confidence"),
                "source": item.get("source"),
            }
        )
    return out


def _timed_query(query: str, *, result_limit: int, recall_limit: int) -> Tuple[float, Dict[str, Any]]:
    started = time.perf_counter()
    result = smart_find_file(query, result_limit=result_limit, recall_limit=recall_limit)
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    return elapsed_ms, result


def run_perf(args: argparse.Namespace) -> Dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="chaco-file-perf-") as tmpdir:
        root = Path(tmpdir)
        rel_paths, summaries = _build_fixture(root, args.files)
        fake_manager, manager_calls = _make_fake_manager(root, rel_paths)
        fake_summary_manager = FakeSummaryManager(root / "file_summaries.json", summaries)
        (root / "file_summaries.json").write_text("{}", encoding="utf-8")

        timings: Dict[str, Any] = {}
        with patch("server.app.core_tool.file.chaco_file_manager.chaco_manager", fake_manager), patch(
            "server.app.core_tool.file.file_summary_manager.file_summary_manager", fake_summary_manager
        ), patch(
            "server.app.core_tool.file.file_agent.tools.file_tools._vector_search",
            return_value=[],
        ):
            clear_search_doc_cache()
            cold_ms, cold = _timed_query(
                args.query,
                result_limit=args.result_limit,
                recall_limit=args.recall_limit,
            )
            warm_runs: List[float] = []
            warm_result: Dict[str, Any] = {}
            for _ in range(args.repeats):
                warm_ms, warm_result = _timed_query(
                    args.query,
                    result_limit=args.result_limit,
                    recall_limit=args.recall_limit,
                )
                warm_runs.append(warm_ms)

            calls_after_warm = {
                "manager": dict(manager_calls),
                "summary": dict(fake_summary_manager.calls),
            }

            clear_search_doc_cache()
            after_clear_ms, after_clear = _timed_query(
                args.query,
                result_limit=args.result_limit,
                recall_limit=args.recall_limit,
            )

        if not cold.get("success"):
            raise AssertionError(f"cold query failed: {cold}")
        if warm_runs and not warm_result.get("success"):
            raise AssertionError(f"warm query failed: {warm_result}")
        if not after_clear.get("success"):
            raise AssertionError(f"after-clear query failed: {after_clear}")

        expected_calls_after_warm = 1
        if calls_after_warm["manager"]["list_files"] != expected_calls_after_warm:
            raise AssertionError(
                "path list cache missed during warm queries: "
                f"{calls_after_warm['manager']['list_files']} list_files calls"
            )
        if calls_after_warm["summary"]["get_all_summaries"] != expected_calls_after_warm:
            raise AssertionError(
                "search doc cache missed during warm queries: "
                f"{calls_after_warm['summary']['get_all_summaries']} get_all_summaries calls"
            )

        timings["cold_ms"] = round(cold_ms, 3)
        timings["warm_ms"] = [round(value, 3) for value in warm_runs]
        timings["warm_avg_ms"] = round(sum(warm_runs) / len(warm_runs), 3) if warm_runs else None
        timings["after_clear_ms"] = round(after_clear_ms, 3)

        return {
            "ok": True,
            "file_count": args.files,
            "query": args.query,
            "result_limit": args.result_limit,
            "recall_limit": args.recall_limit,
            "repeats": args.repeats,
            "timings": timings,
            "calls_after_warm": calls_after_warm,
            "final_calls": {
                "manager": dict(manager_calls),
                "summary": dict(fake_summary_manager.calls),
            },
            "cold_top": _compact(cold),
            "after_clear_top": _compact(after_clear),
        }

def parse_args(argv: List[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Benchmark file_manage large library lookup with fake data.")
    parser.add_argument("--files", type=int, default=5000, help="Number of fake archived files to generate.")
    parser.add_argument("--repeats", type=int, default=3, help="Warm-query repeat count.")
    parser.add_argument("--result-limit", type=int, default=5)
    parser.add_argument("--recall-limit", type=int, default=20)
    parser.add_argument("--query", default="alpha revenue report")
    args = parser.parse_args(argv)
    args.files = max(1, int(args.files))
    args.repeats = max(0, int(args.repeats))
    return args


def main(argv: List[str] | None = None) -> int:
    result = run_perf(parse_args(argv or sys.argv[1:]))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
