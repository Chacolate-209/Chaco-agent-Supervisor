from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.project_memory.node_review import ensure_node_review


def main() -> None:
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        review_path = root / "node_review.json"
        review_path.write_text(json.dumps({"status": "pending", "candidates": []}), encoding="utf-8")
        out = ensure_node_review(
            {"success": True, "result": {"report": {"key_decisions": ["采用稳定任务包，因为续接需要保留目标，影响是每轮只写增量"]}}},
            node_review_path=str(review_path),
            fallback_extractor=lambda _context: (_ for _ in ()).throw(AssertionError("should not supplement")),
        )
        stored = json.loads(review_path.read_text(encoding="utf-8"))
        assert stored["status"] == "reviewed" and stored["source"] == "executor_report"
        assert out["result"]["node_review"]["candidate_count"] == 1

        empty_path = root / "empty.json"
        empty_path.write_text(json.dumps({"status": "reviewed", "candidates": []}), encoding="utf-8")
        empty = ensure_node_review(
            {"success": True, "message": "完成"},
            node_review_path=str(empty_path),
            fallback_extractor=lambda _context: (_ for _ in ()).throw(AssertionError("reviewed empty is valid")),
        )
        assert empty["result"]["node_review"]["candidate_count"] == 0

        fallback_path = root / "fallback.json"
        fallback_path.write_text(json.dumps({"status": "pending", "candidates": []}), encoding="utf-8")
        supplemented = ensure_node_review(
            {"success": True, "message": "完成了需要后续复用的方案"},
            node_review_path=str(fallback_path),
            fallback_extractor=lambda _context: {
                "checked": True,
                "candidates": [{"type": "work_lesson", "content": "恢复旧任务前先读取完整合同，避免仅凭当前增量误判范围"}],
            },
        )
        stored = json.loads(fallback_path.read_text(encoding="utf-8"))
        assert stored["status"] == "reviewed" and stored["source"] == "supplement_llm"
        assert supplemented["result"]["report"]["reusable_lessons"]

        digest_path = root / "digest.json"
        digest_path.write_text(json.dumps({"status": "pending", "candidates": []}), encoding="utf-8")
        seen_context = []
        digest_result = ensure_node_review(
            {
                "success": True,
                "message": "已完成",
                "result": {
                    "execution_digest": {
                        "dispatch": {"selection_basis": "需要可验证的文档交付"},
                        "outcome": {"success": True, "summary": "渲染检查通过"},
                    }
                },
            },
            node_review_path=str(digest_path),
            fallback_extractor=lambda context: (
                seen_context.append(context)
                or {"checked": True, "candidates": []}
            ),
        )
        assert "[执行摘要]" in seen_context[0]
        assert digest_result["result"]["node_review"]["candidate_count"] == 0

    print("project node review tests passed")


if __name__ == "__main__":
    main()
