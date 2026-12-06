"""Load a function package and resolve tool handlers."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .store import function_package_store


def _load_python_module(package_dir: Path, module_name: str) -> Any:
    module_file = (package_dir / f"{module_name}.py").resolve()
    if not module_file.is_file():
        raise FileNotFoundError(f"function package module missing: {module_file}")
    # Keep imports isolated per package path.
    sys.path.insert(0, str(package_dir))
    try:
        spec = importlib.util.spec_from_file_location(
            f"chaco_function_package_{package_dir.name}_{module_name}",
            module_file,
        )
        if spec is None or spec.loader is None:
            raise RuntimeError(f"cannot load module {module_file}")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        try:
            sys.path.remove(str(package_dir))
        except ValueError:
            pass


def load_function_package(package_id: str) -> Dict[str, Any]:
    """Return {manifest, tools:[{name,description,parameters,handler,tool_key}]}."""
    manifest = function_package_store.get(package_id)
    if not manifest:
        raise FileNotFoundError(f"function package not found: {package_id}")
    if manifest.get("enabled") is False:
        raise ValueError(f"function package disabled: {package_id}")

    runtime = manifest.get("runtime") if isinstance(manifest.get("runtime"), dict) else {}
    kind = str(runtime.get("kind") or "python_module").strip().lower()
    if kind != "python_module":
        raise ValueError(f"unsupported function package runtime: {kind}")

    package_dir = Path(str(manifest.get("path") or "")).resolve()
    module_name = str(runtime.get("module") or "main").strip() or "main"
    register_name = str(runtime.get("register") or "register").strip() or "register"
    mod = _load_python_module(package_dir, module_name)

    registered: List[Dict[str, Any]] = []
    register_fn = getattr(mod, register_name, None)
    if callable(register_fn):
        raw = register_fn()
        if isinstance(raw, list):
            registered = [item for item in raw if isinstance(item, dict)]
    handlers_map = getattr(mod, "HANDLERS", None)
    if not registered and isinstance(handlers_map, dict):
        for tool in list(manifest.get("tools") or []):
            name = str(tool.get("name") or "").strip()
            if not name:
                continue
            handler = handlers_map.get(name)
            if not callable(handler):
                continue
            registered.append(
                {
                    "name": name,
                    "description": tool.get("description") or "",
                    "parameters": tool.get("parameters") if isinstance(tool.get("parameters"), dict) else {},
                    "handler": handler,
                }
            )

    pid = str(manifest.get("id") or package_id).strip()
    tools: List[Dict[str, Any]] = []
    for item in registered:
        name = str(item.get("name") or "").strip()
        handler = item.get("handler")
        if not name or not callable(handler):
            continue
        tool_key_name = f"{pid}__{name}".replace(".", "_")
        tools.append(
            {
                "name": name,
                "tool_name": tool_key_name,
                "description": str(item.get("description") or "").strip(),
                "parameters": item.get("parameters") if isinstance(item.get("parameters"), dict) else {},
                "handler": handler,
                "tool_key": f"function_package---{tool_key_name}",
                "package_id": pid,
            }
        )
    if not tools:
        raise ValueError(f"function package has no callable tools: {package_id}")

    return {
        "manifest": manifest,
        "package_id": pid,
        "tools": tools,
        "tool_keys": [str(item.get("tool_key")) for item in tools],
    }
