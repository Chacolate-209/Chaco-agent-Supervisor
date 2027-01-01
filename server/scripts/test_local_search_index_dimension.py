from __future__ import annotations

import sys
from pathlib import Path
from tempfile import TemporaryDirectory


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.core.main_manager.vector_store import LocalSearchIndex


def main() -> int:
    with TemporaryDirectory() as directory:
        db_path = Path(directory) / "search.db"
        stale = LocalSearchIndex(dim=768, db_path=db_path)
        try:
            stale._connect()
            if not stale._vec_enabled:
                print("sqlite-vec unavailable; dimension migration test skipped")
                return 0
            stale.upsert("dimension_test", "stale-doc", "旧索引内容", {}, [0.1] * 768)
            assert stale.ids("dimension_test") == ["stale-doc"]
        finally:
            stale.close()

        current = LocalSearchIndex(dim=512, db_path=db_path)
        try:
            connection = current._connect()
            schema_row = connection.execute(
                "SELECT sql FROM sqlite_master WHERE name='search_vectors'"
            ).fetchone()
            schema = str(schema_row["sql"] if schema_row else "")
            assert "float[512]" in schema, schema
            assert current.ids("dimension_test") == [], "stale derived rows should be cleared"
            current.upsert("dimension_test", "fresh-doc", "当前索引内容", {}, [0.1] * 512)
            assert current.ids("dimension_test") == ["fresh-doc"]
        finally:
            current.close()
    print("local search index dimension migration passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
