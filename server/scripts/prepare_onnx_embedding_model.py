"""Fetch the pinned lightweight desktop embedding model into ``data/``.

Run this only while preparing a release.  The desktop application ships the
result as a seed and can also recover it on first run if the seed is absent.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from server.app.core_tool.core.main_manager.onnx_embedding import (  # noqa: E402
    MODEL_DIMENSION,
    MODEL_ID,
    MODEL_PROFILE,
    ensure_onnx_embedding_model,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare Chaco's lightweight ONNX embedding model.")
    parser.add_argument(
        "--model-dir",
        type=Path,
        default=PROJECT_ROOT / "data" / "model_embedding",
        help="Directory written as the desktop embedding seed.",
    )
    args = parser.parse_args()
    target = ensure_onnx_embedding_model(args.model_dir.resolve())
    model_bytes = sum(path.stat().st_size for path in target.rglob("*") if path.is_file())
    print(
        {
            "model_dir": str(target),
            "model_id": MODEL_ID,
            "profile": MODEL_PROFILE,
            "dimension": MODEL_DIMENSION,
            "size_mib": round(model_bytes / (1024 * 1024), 2),
        }
    )


if __name__ == "__main__":
    main()
