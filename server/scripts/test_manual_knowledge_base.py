"""Isolated regression for explicit enrollment and direct-text retrieval."""

from __future__ import annotations

import tempfile
import sys
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.file.manual_knowledge_base import ManualKnowledgeBase


def main() -> int:
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        source = root / "library" / "policy.md"
        source.parent.mkdir(parents=True)
        source.write_text(
            "采购审批制度\n\n金额超过五万元时，需要财务负责人和业务负责人共同审批。",
            encoding="utf-8",
        )
        kb = ManualKnowledgeBase()
        kb._registry_path = root / "_internal" / "registry.json"
        kb._index_path = root / "_internal" / "chunks.json"

        def normalize_path(value: str):
            rel = str(value).replace("\\", "/").strip("/")
            return root / rel, rel

        with patch(
            "server.app.core_tool.file.manual_knowledge_base.chaco_manager.normalize_path",
            side_effect=normalize_path,
        ), patch.object(
            ManualKnowledgeBase,
            "build_query_plan",
            return_value={
                "question": "采购超过五万元如何审批",
                "queries": ["采购审批 五万元"],
                "keywords": ["采购", "审批", "五万元"],
            },
        ):
            enrolled = kb.enroll("library/policy.md")
            assert enrolled["enabled"] is True, enrolled
            assert enrolled["chunk_count"] >= 1, enrolled
            result = kb.search("采购超过五万元如何审批")
            assert result["enrolled_file_count"] == 1, result
            assert result["hits"], result
            assert "共同审批" in result["hits"][0]["text"], result
            source.write_text(
                "采购审批制度\n\n金额超过十万元时，需要财务负责人、业务负责人和法务共同审批。",
                encoding="utf-8",
            )
            refreshed = kb.search("十万元 法务 共同审批", use_query_model=False)
            assert refreshed["refresh"]["refreshed"] == ["library/policy.md"], refreshed
            assert "法务共同审批" in refreshed["hits"][0]["text"], refreshed

            source.unlink()
            missing = kb.search("采购审批", use_query_model=False)
            assert missing["refresh"]["removed"] == ["library/policy.md"], missing
            assert missing["hits"] == [], missing
            removed = kb.remove("library/policy.md")
            assert removed["enabled"] is False, removed
            assert kb.search("采购审批", use_query_model=False)["hits"] == []

    print("test_manual_knowledge_base: ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
