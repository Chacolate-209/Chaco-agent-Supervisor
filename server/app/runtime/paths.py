from __future__ import annotations

import os
from pathlib import Path


def _truthy(value: str | None) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def get_project_root() -> Path:
    configured = str(os.getenv("CHACO_PROJECT_ROOT", "")).strip()
    if configured:
        return Path(configured).expanduser().resolve()
    return Path(__file__).resolve().parents[3]


def get_runtime_root() -> Path:
    configured = str(os.getenv("CHACO_RUNTIME_ROOT", "")).strip()
    if configured:
        return Path(configured).expanduser().resolve()
    return get_project_root()


def get_data_path() -> Path:
    configured = str(os.getenv("CHACO_DATA_PATH", "")).strip()
    if configured:
        return Path(configured).expanduser().resolve()
    return (get_runtime_root() / "data").resolve()


def get_log_dir() -> Path:
    configured = str(os.getenv("CHACO_LOG_DIR", "")).strip()
    if configured:
        return Path(configured).expanduser().resolve()
    return (get_runtime_root() / "logs").resolve()


def get_env_path() -> Path:
    configured = str(os.getenv("CHACO_ENV_PATH", "")).strip()
    if configured:
        return Path(configured).expanduser().resolve()
    return (get_project_root() / "server" / ".env").resolve()


def get_frontend_dist_path() -> Path | None:
    configured = str(os.getenv("CHACO_FRONTEND_DIST", "")).strip()
    if not configured:
        return None
    path = Path(configured).expanduser().resolve()
    return path if path.exists() else None


def is_desktop_mode() -> bool:
    return _truthy(os.getenv("CHACO_DESKTOP_MODE"))


def is_knowledge_base_enabled() -> bool:
    """The retired generic KB/Milvus route is no longer part of the product."""
    return False


def is_browser_automation_enabled() -> bool:
    configured = str(os.getenv("CHACO_ENABLE_BROWSER_AUTOMATION", "")).strip()
    if configured:
        return _truthy(configured)
    return False


def should_eager_vector_warmup() -> bool:
    configured = str(os.getenv("CHACO_EAGER_VECTOR_WARMUP", "")).strip()
    if configured:
        return _truthy(configured)
    # The embedded search index needs no service. Keep model warmup opt-in.
    return False


def should_eager_knowledge_init() -> bool:
    configured = str(os.getenv("CHACO_EAGER_KNOWLEDGE_INIT", "")).strip()
    if configured:
        return _truthy(configured)
    # Keep application launch independent from optional external services.
    return False


def ensure_runtime_layout() -> None:
    for path in (
        get_runtime_root(),
        get_data_path(),
        get_log_dir(),
        get_env_path().parent,
    ):
        path.mkdir(parents=True, exist_ok=True)
