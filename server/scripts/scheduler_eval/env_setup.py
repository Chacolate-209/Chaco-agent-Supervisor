"""Isolate the scheduler evaluation from the user's real Chaco data.

Everything the supervisor touches — memory database, scheduler config,
conversation workspaces, task packages, history — is resolved from
``CHACO_DATA_PATH`` at import time.  Pointing it at a dedicated directory keeps
the evaluation honest (real storage, real retrieval) without polluting the
running product.

Import this module and call :func:`prepare` **before** importing any
``server.app`` module.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_STATE = REPO_ROOT / "server" / "scripts" / "generated" / "scheduler_eval" / "state"


def _sanitize_proxy_env() -> None:
    """httpx rejects bracketed IPv6 entries such as ``[::1]`` in NO_PROXY."""
    for key in ("NO_PROXY", "no_proxy"):
        if key not in os.environ:
            continue
        parts = [part.strip() for part in os.environ[key].split(",") if part.strip()]
        os.environ[key] = ",".join(part for part in parts if not part.startswith("["))


def prepare(*, reset: bool = False, state_dir: Path | None = None) -> Path:
    """Create/point at the isolated state dir and export the env the app reads."""
    state = Path(os.getenv("SCHEDULER_EVAL_STATE") or state_dir or DEFAULT_STATE).resolve()
    data = state / "data"
    if reset and data.exists():
        shutil.rmtree(data, ignore_errors=True)
    data.mkdir(parents=True, exist_ok=True)

    os.environ["CHACO_DATA_PATH"] = str(data)
    os.environ["CHACO_PROJECT_ROOT"] = str(REPO_ROOT)
    os.environ["CHACO_LOG_DIR"] = str(state / "logs")
    # Keep the embedded model cache inside the state dir so repeated runs do not
    # re-download the embedding model.
    os.environ.setdefault("HF_HOME", str(state / "hf_home"))
    # A missing embedding model degrades retrieval to lexical matching; do not
    # spend the run retrying the download on every write.
    os.environ.setdefault("CHACO_DISABLE_EMBEDDING_DOWNLOAD", "1")
    _sanitize_proxy_env()

    if str(REPO_ROOT) not in os.sys.path:
        os.sys.path.insert(0, str(REPO_ROOT))
    return state


def state_paths(state: Path) -> dict[str, Path]:
    data = state / "data"
    return {
        "state": state,
        "data": data,
        "memory_db": data / "graphbase" / "knowledge_base.json",
        "scheduler_config": data / "external_agents" / "config.json",
        "materials": data / "chaco" / "supervisor" / "materials",
        "workspaces": data / "chaco" / "workspaces",
    }
