from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import numpy as np


REPO_ROOT = Path(__file__).resolve().parents[2]
os.environ.setdefault("CHACO_DATA_PATH", str(REPO_ROOT / "data"))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.core.main_manager.onnx_embedding import (  # noqa: E402
    MODEL_DIMENSION,
    MODEL_PROFILE,
    is_onnx_embedding_model,
)
from server.app.core_tool.core.main_manager.resource_manager import resource_manager  # noqa: E402
from server.app.core_tool.core.main_manager.vector_store import LocalSearchIndex  # noqa: E402


def main() -> None:
    model_dir = REPO_ROOT / "data" / "model_embedding"
    assert is_onnx_embedding_model(model_dir), f"missing verified ONNX model at {model_dir}"
    encoder = resource_manager.get_encoder()
    vectors = encoder.encode(["Chaco 管理项目资料", "今天安排项目评审"], normalize_embeddings=True)
    assert vectors.shape == (2, MODEL_DIMENSION), vectors.shape
    assert np.allclose(np.linalg.norm(vectors, axis=1), 1.0, atol=1e-5)
    assert resource_manager.EMBEDDING_PROFILE == MODEL_PROFILE
    assert resource_manager.EMBEDDING_DIM == MODEL_DIMENSION

    # The local SQLite index is derived data. Switching from the former 768-d
    # profile must discard incompatible vectors before the normal warm-up job
    # rebuilds it with the new 512-dimension model.
    with tempfile.TemporaryDirectory(prefix="chaco-onnx-migration-") as temp_dir:
        db_path = Path(temp_dir) / "search.db"
        legacy = LocalSearchIndex(dim=3, db_path=db_path)
        legacy.upsert("memory", "legacy", "旧模型的派生向量", {}, [1, 0, 0])
        connection = legacy._connect()
        connection.execute(
            "UPDATE search_metadata SET value='legacy-bge-base-zh' WHERE key='embedding_profile'"
        )
        connection.commit()
        legacy.close()

        migrated = LocalSearchIndex(dim=MODEL_DIMENSION, db_path=db_path)
        assert migrated.ids("memory") == []
        profile = migrated._connect().execute(
            "SELECT value FROM search_metadata WHERE key='embedding_profile'"
        ).fetchone()["value"]
        assert profile == MODEL_PROFILE
        migrated.close()

    print(f"ONNX embedding runtime passed; profile={MODEL_PROFILE}; shape={vectors.shape}")


if __name__ == "__main__":
    main()
