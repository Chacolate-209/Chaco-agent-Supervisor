from __future__ import annotations

import json
import os
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

from .paths import (
    get_data_path,
    get_env_path,
    get_frontend_dist_path,
    get_log_dir,
    get_project_root,
    get_runtime_root,
    is_desktop_mode,
)

SETTINGS_EXPORT_FORMAT = "chaco-settings-export"
SETTINGS_EXPORT_VERSION = 1
MACHINE_BOUND_SETTING_KEYS = set()


def build_settings_export_payload(
    values: Mapping[str, Any],
    allowed_keys: Iterable[str],
) -> dict:
    allowed = {str(key) for key in allowed_keys}
    exported_settings: dict[str, Any] = {}

    for key in sorted(allowed):
        if key in MACHINE_BOUND_SETTING_KEYS:
            continue
        if key in values:
            exported_settings[key] = values[key]

    return {
        "type": SETTINGS_EXPORT_FORMAT,
        "version": SETTINGS_EXPORT_VERSION,
        "exported_at": datetime.now(tz=timezone.utc).isoformat(),
        "desktop_mode": is_desktop_mode(),
        "settings": exported_settings,
        "ignored_keys": sorted(MACHINE_BOUND_SETTING_KEYS & allowed),
    }


def sanitize_imported_settings(
    payload: Any,
    allowed_keys: Iterable[str],
) -> dict:
    allowed = {str(key) for key in allowed_keys}

    if isinstance(payload, dict):
        if isinstance(payload.get("settings"), dict):
            raw_settings = payload.get("settings") or {}
        elif isinstance(payload.get("values"), dict):
            raw_settings = payload.get("values") or {}
        else:
            raw_settings = payload
    else:
        raw_settings = {}

    sanitized: dict[str, Any] = {}
    ignored_keys: set[str] = set()
    unknown_keys: set[str] = set()

    for raw_key, value in raw_settings.items():
        key = str(raw_key or "").strip()
        if not key:
            continue
        if key in MACHINE_BOUND_SETTING_KEYS:
            ignored_keys.add(key)
            continue
        if key not in allowed:
            unknown_keys.add(key)
            continue
        sanitized[key] = value

    return {
        "settings": sanitized,
        "ignored_keys": sorted(ignored_keys),
        "unknown_keys": sorted(unknown_keys),
    }


def collect_desktop_readiness() -> dict:
    issues: list[str] = []
    warnings: list[str] = []

    frontend_dist = _resolve_frontend_dist_path()
    current_python = Path(sys.executable).resolve()
    python_runtime_root, python_runtime_source = _resolve_inspected_python_runtime_root(current_python)
    runtime_manifest_path = python_runtime_root / ".chaco-python-env.json"
    runtime_validation_path = python_runtime_root / ".chaco-runtime-validation.json"

    path_statuses = [
        _build_path_status(
            key="runtime_root",
            label="Runtime Root",
            path=get_runtime_root(),
            kind="dir",
            require_writable=True,
        ),
        _build_path_status(
            key="data_root",
            label="Data Root",
            path=get_data_path(),
            kind="dir",
            require_writable=True,
        ),
        _build_path_status(
            key="log_dir",
            label="Log Dir",
            path=get_log_dir(),
            kind="dir",
            require_writable=True,
        ),
        _build_path_status(
            key="env_path",
            label="Env File",
            path=get_env_path(),
            kind="file",
            require_writable=True,
        ),
        _build_path_status(
            key="frontend_dist",
            label="Frontend Dist",
            path=frontend_dist,
            kind="dir",
            require_writable=False,
        ),
    ]

    for item in path_statuses:
        if not item["ready"]:
            issues.append(f'{item["label"]} is not ready: {item["path"] or "(missing)"}')

    python_manifest = _summarize_runtime_manifest(_read_json_file(runtime_manifest_path))
    python_validation = _summarize_runtime_validation(_read_json_file(runtime_validation_path))

    if not is_desktop_mode():
        warnings.append("Current server is not running in desktop mode.")

    if not runtime_manifest_path.exists():
        issues.append("Bundled python runtime manifest is missing.")

    if not runtime_validation_path.exists():
        issues.append("Bundled python runtime validation file is missing.")

    missing_required = python_validation.get("missing_required") or []
    if missing_required:
        issues.append(
            "Bundled python runtime is missing required modules: "
            + ", ".join(str(name) for name in missing_required)
        )

    source_python = str(python_manifest.get("source_python") or "").strip()
    if source_python and not Path(source_python).exists():
        warnings.append("Build-time source python path is not present on this machine. Bundled runtime should still be used.")

    return {
        "observed_at": datetime.now(tz=timezone.utc).isoformat(),
        "desktop_mode": is_desktop_mode(),
        "platform": {
            "system": platform.system(),
            "release": platform.release(),
            "python_version": platform.python_version(),
        },
        "paths": path_statuses,
        "python": {
            "executable": str(current_python),
            "runtime_root": str(python_runtime_root),
            "runtime_source": python_runtime_source,
            "manifest_path": str(runtime_manifest_path),
            "validation_path": str(runtime_validation_path),
            "manifest_exists": runtime_manifest_path.exists(),
            "validation_exists": runtime_validation_path.exists(),
            "manifest": python_manifest,
            "validation": python_validation,
        },
        "issues": issues,
        "warnings": warnings,
    }


def _resolve_frontend_dist_path() -> Path | None:
    configured = get_frontend_dist_path()
    if configured:
        return configured.resolve()

    fallback = (get_project_root() / "chat" / "dist").resolve()
    if fallback.exists():
        return fallback
    return fallback


def _resolve_python_runtime_root(executable: Path) -> Path:
    parent = executable.parent
    if parent.name.lower() == "bin":
        return parent.parent.resolve()
    return parent.resolve()


def _resolve_inspected_python_runtime_root(current_executable: Path) -> tuple[Path, str]:
    current_root = _resolve_python_runtime_root(current_executable)
    current_manifest = current_root / ".chaco-python-env.json"
    current_validation = current_root / ".chaco-runtime-validation.json"
    if current_manifest.exists() or current_validation.exists():
        return current_root, "current"

    prepared_root = (get_project_root() / "chat" / ".desktop" / "python-env").resolve()
    if prepared_root.exists():
        return prepared_root, "prepared"

    return current_root, "current"


def _read_json_file(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _build_path_status(
    *,
    key: str,
    label: str,
    path: Path | None,
    kind: str,
    require_writable: bool,
) -> dict:
    resolved = path.resolve() if isinstance(path, Path) else None
    exists = bool(resolved and resolved.exists())
    is_expected_kind = False
    writable = False
    creatable = False

    if resolved:
        if kind == "dir":
            is_expected_kind = resolved.is_dir()
        else:
            is_expected_kind = resolved.is_file()

        if exists and is_expected_kind:
            writable = os.access(resolved, os.W_OK)
        else:
            parent = resolved.parent
            creatable = parent.exists() and os.access(parent, os.W_OK)
    else:
        parent = None

    if not exists and resolved:
        parent = resolved.parent
        creatable = parent.exists() and os.access(parent, os.W_OK)
        writable = creatable if require_writable else False

    if not require_writable:
        ready = exists and is_expected_kind
    else:
        ready = is_expected_kind and ((exists and writable) or (not exists and creatable))

    return {
        "key": key,
        "label": label,
        "path": str(resolved) if resolved else "",
        "kind": kind,
        "exists": exists,
        "writable": writable,
        "creatable": creatable,
        "ready": ready,
    }


def _summarize_runtime_manifest(payload: Mapping[str, Any] | None) -> dict:
    if not isinstance(payload, Mapping):
        return {}
    return {
        "source_python": payload.get("source_python") or "",
        "source_root": payload.get("source_root") or "",
        "python_version": payload.get("python_version") or "",
        "distribution_count": len(payload.get("root_distributions") or []),
        "copied_distribution_count": len(payload.get("copied_distributions") or []),
        "missing_required_imports": list(payload.get("missing_required_imports") or []),
        "missing_optional_imports": list(payload.get("missing_optional_imports") or []),
        "unresolved_imports": list(payload.get("unresolved_imports") or []),
    }


def _summarize_runtime_validation(payload: Mapping[str, Any] | None) -> dict:
    if not isinstance(payload, Mapping):
        return {}

    validation = payload.get("validation") if isinstance(payload.get("validation"), Mapping) else payload
    return {
        "generated_at": payload.get("generatedAt") or payload.get("generated_at") or "",
        "installed": list(validation.get("installed") or []),
        "missing_required": list(validation.get("missingRequired") or validation.get("missing_required") or []),
        "missing_optional": list(validation.get("missingOptional") or validation.get("missing_optional") or []),
        "reuse_prepared_runtime": bool(payload.get("reusePreparedRuntime") or payload.get("reuse_prepared_runtime")),
    }
