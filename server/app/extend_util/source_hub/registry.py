from __future__ import annotations

"""
Fixed channel registry: loads only built-in packages under plugins/.

No runtime zip/dir import, uninstall, or remote UI serving.
"""

import importlib
import importlib.util
import json
import sys
import types
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from typing import Any, Dict, List, Optional, Type

from .kb_gateway import SourceHubKBGateway, source_hub_kb_gateway
from .models import PluginDescriptor, PluginManifest, PluginUISpec
from .paths import builtin_plugins_dir, installed_plugins_dir, plugin_deps_dir, registry_state_path
from .plugin_base import SourceHubPlugin


SUPPORTED_API_VERSIONS = {"1"}


@dataclass
class LoadedPlugin:
    manifest: PluginManifest
    plugin: SourceHubPlugin
    root: Path
    source: str = "builtin"
    enabled: bool = True
    error: str = ""

    def descriptor(self) -> PluginDescriptor:
        return PluginDescriptor(
            plugin_id=self.manifest.plugin_id,
            name=self.manifest.name,
            version=self.manifest.version,
            description=self.manifest.description,
            kind=self.manifest.kind,
            icon=self.manifest.icon,
            tags=list(self.manifest.tags),
            capabilities=list(self.manifest.capabilities),
            enabled=self.enabled,
            builtin=self.source == "builtin",
            source=self.source,
            install_path=str(self.root),
            ui=self.manifest.ui,
            ui_url="",
            status="error" if self.error else ("disabled" if not self.enabled else "ready"),
            error=self.error,
        )


class SourceHubRegistry:
    def __init__(
        self,
        *,
        kb_gateway: SourceHubKBGateway | None = None,
        auto_discover: bool = True,
    ) -> None:
        self.kb_gateway = kb_gateway or source_hub_kb_gateway
        self._lock = RLock()
        self._plugins: Dict[str, LoadedPlugin] = {}
        self._state: Dict[str, Any] = {"disabled": [], "enabled": []}
        self._loaded = False
        if auto_discover:
            self.reload()

    def reload(self) -> None:
        with self._lock:
            self._unload_all()
            self._state = self._read_state()
            disabled = {str(item) for item in self._state.get("disabled") or []}
            enabled_set = {str(item) for item in self._state.get("enabled") or []}

            seen: set[str] = set()
            for root, source in self._discover_plugin_roots():
                if root.name in seen:
                    continue
                seen.add(root.name)
                try:
                    loaded = self._load_plugin_from_root(root, source=source)
                except Exception as exc:
                    plugin_id = root.name
                    manifest = PluginManifest(
                        plugin_id=plugin_id,
                        name=plugin_id,
                        description=f"加载失败: {exc}",
                        builtin=source == "builtin",
                    )
                    loaded = LoadedPlugin(
                        manifest=manifest,
                        plugin=_BrokenPlugin(manifest, str(exc)),
                        root=root,
                        source=source,
                        enabled=False,
                        error=str(exc),
                    )
                plugin_id = loaded.manifest.plugin_id
                if loaded.error:
                    loaded.enabled = False
                elif plugin_id in disabled:
                    loaded.enabled = False
                elif plugin_id in enabled_set:
                    loaded.enabled = True
                else:
                    loaded.enabled = bool(loaded.manifest.enabled_by_default)
                self._plugins[plugin_id] = loaded
            self._loaded = True

    def list_plugins(self, *, include_disabled: bool = True) -> List[PluginDescriptor]:
        with self._lock:
            self._ensure_loaded()
            rows: List[PluginDescriptor] = []
            for plugin_id, loaded in sorted(self._plugins.items(), key=lambda item: item[0]):
                if not include_disabled and not loaded.enabled:
                    continue
                rows.append(loaded.descriptor())
            return rows

    def get_plugin(self, plugin_id: str) -> Optional[LoadedPlugin]:
        with self._lock:
            self._ensure_loaded()
            return self._plugins.get(str(plugin_id or "").strip())

    def get_descriptor(self, plugin_id: str) -> Optional[PluginDescriptor]:
        loaded = self.get_plugin(plugin_id)
        return loaded.descriptor() if loaded else None

    def set_enabled(self, plugin_id: str, enabled: bool) -> PluginDescriptor:
        with self._lock:
            self._ensure_loaded()
            key = str(plugin_id or "").strip()
            loaded = self._plugins.get(key)
            if loaded is None:
                raise KeyError(f"channel not found: {key}")
            disabled = {str(item) for item in self._state.get("disabled") or []}
            enabled_set = {str(item) for item in self._state.get("enabled") or []}
            if enabled:
                disabled.discard(key)
                enabled_set.add(key)
            else:
                disabled.add(key)
                enabled_set.discard(key)
            self._state["disabled"] = sorted(disabled)
            self._state["enabled"] = sorted(enabled_set)
            self._write_state()
            loaded.enabled = bool(enabled) and not loaded.error
            return loaded.descriptor()

    def run_action(self, plugin_id: str, action: str, payload: Optional[Dict[str, Any]] = None):
        loaded = self.get_plugin(plugin_id)
        if loaded is None:
            raise KeyError(f"channel not found: {plugin_id}")
        if not loaded.enabled:
            raise RuntimeError(f"channel disabled: {plugin_id}")
        return loaded.plugin.run_action(action, payload)

    def _discover_plugin_roots(self) -> List[tuple[Path, str]]:
        roots: List[tuple[Path, str]] = []
        for base, source in ((builtin_plugins_dir(), "builtin"), (installed_plugins_dir(), "installed")):
            if not base.is_dir():
                continue
            for child in sorted(base.iterdir()):
                if not child.is_dir() or child.name.startswith((".", "_")):
                    continue
                if (child / "manifest.json").exists() or (child / "plugin.py").exists():
                    roots.append((child, source))
        return roots

    def _load_plugin_from_root(self, root: Path, *, source: str = "builtin") -> LoadedPlugin:
        manifest = self._read_manifest(root, source=source)
        if manifest.api_version not in SUPPORTED_API_VERSIONS:
            raise ValueError(f"unsupported api_version: {manifest.api_version}")
        plugin_cls = self._import_plugin_class(root, manifest, source=source)
        plugin = plugin_cls()
        plugin.manifest = manifest
        plugin.on_load()
        return LoadedPlugin(
            manifest=manifest,
            plugin=plugin,
            root=root,
            source=source,
            enabled=True,
        )

    def _import_plugin_class(
        self,
        root: Path,
        manifest: PluginManifest,
        *,
        source: str = "builtin",
    ) -> Type[SourceHubPlugin]:
        if source == "installed":
            return self._import_installed_plugin_class(root, manifest)
        entry = str(manifest.entry or "plugin:Plugin").strip()
        module_part, _, class_part = entry.partition(":")
        module_part = module_part.strip() or "plugin"
        class_part = class_part.strip() or "Plugin"

        package = f"server.app.extend_util.source_hub.plugins.{root.name}"
        if module_part.startswith("."):
            module_name = package + module_part
        elif module_part.startswith("server."):
            module_name = module_part
        else:
            module_name = f"{package}.{module_part}"
        module = importlib.import_module(module_name)
        plugin_cls = getattr(module, class_part, None)
        if plugin_cls is None:
            raise AttributeError(f"{class_part} not found in {module_name}")
        if not issubclass(plugin_cls, SourceHubPlugin):
            raise TypeError(f"{class_part} must subclass SourceHubPlugin")
        return plugin_cls

    def _import_installed_plugin_class(
        self,
        root: Path,
        manifest: PluginManifest,
    ) -> Type[SourceHubPlugin]:
        """Load a user-installed plugin as a package so relative imports work."""
        plugin_id = str(manifest.plugin_id or root.name).strip() or root.name
        deps = plugin_deps_dir(plugin_id)
        if deps.is_dir() and str(deps) not in sys.path:
            sys.path.insert(0, str(deps))
        entry = str(manifest.entry or "plugin:Plugin").strip()
        module_part, _, class_part = entry.partition(":")
        module_part = module_part.strip() or "plugin"
        class_part = class_part.strip() or "Plugin"
        rel = Path(*module_part.split("."))
        target = root / f"{rel}.py"
        if not target.is_file():
            target = root / rel / "__init__.py"
        if not target.is_file():
            raise FileNotFoundError(f"plugin entry not found: {module_part}")

        pkg_name = f"_chaco_source_hub_plugins.{plugin_id}"
        if pkg_name not in sys.modules:
            package = types.ModuleType(pkg_name)
            package.__path__ = [str(root)]  # type: ignore[attr-defined]
            sys.modules[pkg_name] = package
        module_name = f"{pkg_name}.{module_part}"
        spec = importlib.util.spec_from_file_location(
            module_name,
            target,
            submodule_search_locations=[str(root / rel)] if target.name == "__init__.py" else None,
        )
        if spec is None or spec.loader is None:
            raise ImportError(f"cannot load plugin module: {target}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
        plugin_cls = getattr(module, class_part, None)
        if plugin_cls is None:
            raise AttributeError(f"{class_part} not found in {module_name}")
        if not issubclass(plugin_cls, SourceHubPlugin):
            raise TypeError(f"{class_part} must subclass SourceHubPlugin")
        return plugin_cls

    def _read_manifest(self, root: Path, *, source: str = "builtin") -> PluginManifest:
        path = root / "manifest.json"
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("manifest.json must be an object")
            data.setdefault("plugin_id", root.name)
            if source == "builtin":
                data["builtin"] = True
                # Force builtin UI meta; frontend uses fixed Vue routes.
                ui = data.get("ui") if isinstance(data.get("ui"), dict) else {}
                ui = dict(ui)
                ui["mode"] = "builtin"
                ui.setdefault("builtin_key", root.name)
                data["ui"] = ui
            else:
                data["builtin"] = False
            return PluginManifest.from_dict(data)
        return PluginManifest(
            plugin_id=root.name,
            name=root.name,
            builtin=True,
            entry="plugin:Plugin",
            ui=PluginUISpec(mode="builtin", builtin_key=root.name),
        )

    def _read_state(self) -> Dict[str, Any]:
        path = registry_state_path()
        if not path.exists():
            return {"disabled": [], "enabled": []}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return {"disabled": [], "enabled": []}
        if not isinstance(data, dict):
            return {"disabled": [], "enabled": []}
        data.setdefault("disabled", [])
        data.setdefault("enabled", [])
        return data

    def _write_state(self) -> None:
        path = registry_state_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._state, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)

    def _ensure_loaded(self) -> None:
        if not self._loaded:
            self.reload()

    def _unload_all(self) -> None:
        for loaded in self._plugins.values():
            try:
                loaded.plugin.on_unload()
            except Exception:
                pass
        self._plugins.clear()
        self._loaded = False


class _BrokenPlugin(SourceHubPlugin):
    def __init__(self, manifest: PluginManifest, error: str) -> None:
        self.manifest = manifest
        self._error = error

    def run_action(self, action: str, payload: Optional[Dict[str, Any]] = None):
        from .models import PluginActionResult

        return PluginActionResult(ok=False, error=self._error)


source_hub_registry = SourceHubRegistry(auto_discover=False)


def get_source_hub_registry() -> SourceHubRegistry:
    global source_hub_registry
    if not source_hub_registry._loaded:  # noqa: SLF001
        source_hub_registry.reload()
    return source_hub_registry
