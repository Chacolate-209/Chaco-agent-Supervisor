from __future__ import annotations

import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

os.environ["CHACO_ENABLE_KNOWLEDGE_BASE"] = "0"

from server.app.core_tool.core.main_manager.vector_store import knowledge_base_store
from server.app.core_tool.core.main_manager.vector_task_runner import vector_task_runner
from server.app.runtime import is_knowledge_base_enabled


def main() -> None:
    assert is_knowledge_base_enabled() is False, "knowledge base feature should be disabled by default"

    try:
        import server.app as server_app

        server_app.apps = None
        app = server_app.create_app()
        rules = {rule.rule for rule in app.url_map.iter_rules()}
        assert not any(rule.startswith("/api/kb") for rule in rules), "kb routes should not be registered"
    except ModuleNotFoundError as exc:
        if exc.name != "quart":
            raise
        print("skip route check: quart is not installed in this environment")

    assert knowledge_base_store.list_knowledge_bases() == [], "disabled kb store should expose no knowledge bases"
    assert knowledge_base_store.search_across_knowledge_bases(["demo"], "hello", top_k=3) == []

    enqueue_result = knowledge_base_store.enqueue_documents(
        "demo",
        [{"source": "test", "chunk_id": "0", "text": "hello", "extra_tags": ""}],
    )
    assert enqueue_result.get("status") == "disabled", enqueue_result

    runner_result = vector_task_runner.submit_knowledge_base_documents(
        "demo",
        [{"source": "test", "chunk_id": "0", "text": "hello", "extra_tags": ""}],
    )
    assert runner_result.get("status") == "disabled", runner_result

    print("knowledge base isolation smoke passed")


if __name__ == "__main__":
    main()
