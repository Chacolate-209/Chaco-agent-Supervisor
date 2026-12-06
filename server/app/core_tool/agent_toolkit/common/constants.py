from __future__ import annotations

from pathlib import Path
from typing import Optional

DEFAULT_OUTPUT_DIR_NAME = "output"


def _resolve_from_global_params() -> Optional[Path]:
    try:
        from server.app.core_tool.core.global_params import CHACO_SUPERVISOR_DIR

        candidate = str(CHACO_SUPERVISOR_DIR or "").strip()
        if not candidate:
            return None
        return Path(candidate).resolve()
    except Exception:
        return None


def _resolve_repo_fallback() -> Path:
    return Path(__file__).resolve().parents[5] / DEFAULT_OUTPUT_DIR_NAME


def resolve_output_dir(preferred: Optional[str] = None) -> str:
    explicit = str(preferred or "").strip()
    if explicit:
        path = Path(explicit).expanduser().resolve()
        path.mkdir(parents=True, exist_ok=True)
        return str(path)

    for resolver in (_resolve_from_global_params,):
        path = resolver()
        if path is None:
            continue
        path.mkdir(parents=True, exist_ok=True)
        return str(path)

    fallback = _resolve_repo_fallback().resolve()
    fallback.mkdir(parents=True, exist_ok=True)
    return str(fallback)
