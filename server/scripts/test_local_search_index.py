from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.core.main_manager.vector_store import LocalSearchIndex
from server.app.prompt.supervisor_prompt_v2 import render_task_processing_prompt


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="chaco-local-search-") as temp_dir:
        store = LocalSearchIndex(dim=3, db_path=Path(temp_dir) / "search.db")
        store.upsert("fact", "preference", "用户喜欢蓝色笔记本", {"kind": "preference"}, [1, 0, 0])
        store.upsert("fact", "routine", "用户每周跑步三次", {"kind": "routine"}, [0, 1, 0])
        store.upsert("entity", "blue", "蓝色项目", {}, [1, 0, 0])

        lexical = store.search("fact", "蓝色笔记本", None, 3)
        assert lexical and lexical[0]["id"] == "preference", lexical

        semantic = store.search("fact", "偏好", [1, 0, 0], 3)
        assert semantic and semantic[0]["id"] == "preference", semantic
        assert all(item["id"] != "blue" for item in semantic), semantic

        store.delete("fact", ["preference"])
        assert store.ids("fact") == ["routine"]
        print(json.dumps({"backend": store.vector_backend, "lexical": lexical[0], "semantic": semantic[0]}, ensure_ascii=False))
        store.close()

    prompt = render_task_processing_prompt({"retrieve_context", "delegate_agent", "final_answer"})
    assert "web_capability(" not in prompt
    print("local search index and optional web contract tests passed")


if __name__ == "__main__":
    main()
