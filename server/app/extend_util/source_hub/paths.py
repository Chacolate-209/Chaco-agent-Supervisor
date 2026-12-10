from __future__ import annotations

from pathlib import Path


def project_root() -> Path:
    """Resolve the project root, honouring the packaged runtime layout.

    In a packaged install the code lives under ``resources/server`` and that
    directory is read-only (Program Files), so the data location must come from
    the runtime configuration instead of being inferred from the code path.
    """
    try:
        from server.app.runtime import get_project_root

        return Path(get_project_root())
    except Exception:
        here = Path(__file__).resolve()
        for parent in here.parents:
            if (parent / "data").is_dir() and (parent / "server" / "app").is_dir():
                return parent
        return here.parents[4]


def data_root() -> Path:
    """Writable data root (``CHACO_DATA_PATH`` in a packaged install)."""
    try:
        from server.app.runtime import get_data_path

        return Path(get_data_path())
    except Exception:
        return project_root() / "data"


def server_root() -> Path:
    return project_root() / "server"


def source_hub_package_dir() -> Path:
    return Path(__file__).resolve().parent


def builtin_plugins_dir() -> Path:
    return source_hub_package_dir() / "plugins"


def source_hub_data_dir() -> Path:
    path = data_root() / "source_hub"
    path.mkdir(parents=True, exist_ok=True)
    return path


def installed_plugins_dir() -> Path:
    """User-installed plugins (persisted across app upgrades)."""
    path = source_hub_data_dir() / "plugins"
    path.mkdir(parents=True, exist_ok=True)
    return path


def plugin_deps_dir(plugin_id: str) -> Path:
    path = source_hub_data_dir() / "plugin_deps" / _safe_name(plugin_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


def plugin_state_dir() -> Path:
    path = source_hub_data_dir() / "plugin_state"
    path.mkdir(parents=True, exist_ok=True)
    return path


def registry_state_path() -> Path:
    return source_hub_data_dir() / "registry.json"


def interest_profile_dir() -> Path:
    path = source_hub_data_dir() / "interest_profile"
    path.mkdir(parents=True, exist_ok=True)
    return path


def global_interest_profile_path() -> Path:
    return interest_profile_dir() / "global.json"


def channel_specialty_path(channel_id: str) -> Path:
    safe = "".join(ch if ch.isalnum() or ch in "._-" else "-" for ch in str(channel_id or "").strip())
    safe = safe.strip(".-_") or "default"
    return interest_profile_dir() / "channels" / f"{safe}.json"


def materials_root() -> Path:
    """Unified materials root for news archives, project library, notes, collections."""
    path = source_hub_data_dir() / "materials"
    path.mkdir(parents=True, exist_ok=True)
    return path


def materials_library_dir() -> Path:
    path = materials_root() / "library"
    path.mkdir(parents=True, exist_ok=True)
    return path


def materials_notes_dir() -> Path:
    path = materials_root() / "notes"
    path.mkdir(parents=True, exist_ok=True)
    return path


def materials_collections_dir() -> Path:
    path = materials_root() / "collections"
    path.mkdir(parents=True, exist_ok=True)
    return path


def materials_archives_dir() -> Path:
    path = materials_root() / "archives"
    path.mkdir(parents=True, exist_ok=True)
    return path


def materials_archive_channel_dir(channel_id: str) -> Path:
    path = materials_archives_dir() / _safe_name(channel_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _safe_name(value: str) -> str:
    import re

    raw = str(value or "").strip()
    raw = re.sub(r"[^A-Za-z0-9_.-]+", "-", raw).strip("-._")
    return raw[:120] or "default"
