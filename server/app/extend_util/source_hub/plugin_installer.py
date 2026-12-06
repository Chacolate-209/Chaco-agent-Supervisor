"""Install / uninstall Source Hub channel plugins from a local zip.

Scope is intentionally small: local zip only, one plugin per package, private
``pip --target`` dependencies, and a JSON state file the UI can poll.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .paths import (
    installed_plugins_dir,
    plugin_deps_dir,
    plugin_state_dir,
    source_hub_data_dir,
)

_PLUGIN_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
_MAX_UNCOMPRESSED = 50 * 1024 * 1024
_MAX_FILES = 2000
_SUPPORTED_API = {"1"}


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _state_path(plugin_id: str) -> Path:
    return plugin_state_dir() / f"{plugin_id}.json"


def _read_state(plugin_id: str) -> Dict[str, Any]:
    path = _state_path(plugin_id)
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) else {}
    except Exception:
        return {}


def _write_state(plugin_id: str, payload: Dict[str, Any]) -> None:
    path = _state_path(plugin_id)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def get_install_status(plugin_id: str) -> Dict[str, Any]:
    key = str(plugin_id or "").strip()
    state = _read_state(key) if key else {}
    installed = (installed_plugins_dir() / key).is_dir() if key else False
    return {
        "plugin_id": key,
        "installed": installed,
        "status": str(state.get("status") or ("ready" if installed else "missing")),
        "version": str(state.get("version") or ""),
        "error": str(state.get("error") or ""),
        "log": str(state.get("log") or "")[-4000:],
        "dependencies": list(state.get("dependencies") or []),
        "updated_at": str(state.get("updated_at") or ""),
    }


def _safe_members(zf: zipfile.ZipFile) -> List[zipfile.ZipInfo]:
    """Reject traversal, symlinks, oversized or overly many entries."""
    members = zf.infolist()
    if len(members) > _MAX_FILES:
        raise ValueError(f"插件包文件过多（>{_MAX_FILES}）")
    total = 0
    safe: List[zipfile.ZipInfo] = []
    for info in members:
        name = str(info.filename or "").replace("\\", "/")
        if not name or name.endswith("/"):
            continue
        if name.startswith("/") or name.startswith("../") or "/../" in f"/{name}/":
            raise ValueError(f"插件包含非法路径：{name}")
        if ":" in name.split("/")[0]:
            raise ValueError(f"插件包含盘符路径：{name}")
        mode = (info.external_attr >> 16) & 0o170000
        if mode == 0o120000:
            raise ValueError(f"插件包含符号链接：{name}")
        total += int(info.file_size or 0)
        if total > _MAX_UNCOMPRESSED:
            raise ValueError("插件包解压后超过 50MB")
        safe.append(info)
    if not safe:
        raise ValueError("插件包为空")
    return safe


def _package_prefix(members: List[zipfile.ZipInfo]) -> str:
    """Support both a bare package and one wrapping top-level folder."""
    names = [str(info.filename).replace("\\", "/") for info in members]
    if any(name == "manifest.json" for name in names):
        return ""
    tops = {name.split("/", 1)[0] for name in names if "/" in name}
    if len(tops) == 1:
        top = next(iter(tops))
        if f"{top}/manifest.json" in names:
            return f"{top}/"
    raise ValueError("插件包根目录缺少 manifest.json")


def _extract(members: List[zipfile.ZipInfo], zf: zipfile.ZipFile, target: Path, prefix: str) -> None:
    for info in members:
        name = str(info.filename).replace("\\", "/")
        if prefix:
            if not name.startswith(prefix):
                continue
            name = name[len(prefix):]
        dest = (target / name).resolve()
        try:
            dest.relative_to(target.resolve())
        except ValueError as exc:
            raise ValueError(f"插件包含非法路径：{name}") from exc
        dest.parent.mkdir(parents=True, exist_ok=True)
        with zf.open(info) as src, dest.open("wb") as out:
            shutil.copyfileobj(src, out)


def _validate_manifest(root: Path) -> Dict[str, Any]:
    path = root / "manifest.json"
    if not path.is_file():
        raise ValueError("缺少 manifest.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("manifest.json 必须是对象")
    plugin_id = str(data.get("plugin_id") or "").strip()
    if not _PLUGIN_ID_RE.match(plugin_id):
        raise ValueError("plugin_id 只能是小写字母开头，允许 a-z 0-9 _ -，最长 64")
    api_version = str(data.get("api_version") or "1").strip()
    if api_version not in _SUPPORTED_API:
        raise ValueError(f"不支持的 api_version: {api_version}")
    entry = str(data.get("entry") or "plugin:Plugin").strip()
    module_part = entry.partition(":")[0].strip() or "plugin"
    rel = Path(*module_part.split("."))
    if not (root / f"{rel}.py").is_file() and not (root / rel / "__init__.py").is_file():
        raise ValueError(f"入口模块不存在: {module_part}")
    data["plugin_id"] = plugin_id
    return data


def _install_dependencies(plugin_id: str, dependencies: List[str], state: Dict[str, Any]) -> None:
    """Install into a private --target dir; update state when done."""
    target = plugin_deps_dir(plugin_id)
    req = Path(tempfile.mkdtemp(prefix=f"chaco-plugin-{plugin_id}-")) / "requirements.txt"
    req.write_text("\n".join(dependencies) + "\n", encoding="utf-8")
    try:
        state.update({"status": "installing", "log": "正在安装依赖…", "updated_at": _now()})
        _write_state(plugin_id, state)
        proc = subprocess.run(
            [sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--target", str(target), "-r", str(req)],
            capture_output=True,
            text=True,
            timeout=900,
        )
        log = ((proc.stdout or "") + "\n" + (proc.stderr or ""))[-4000:]
        if proc.returncode != 0:
            state.update({"status": "failed", "error": f"依赖安装失败 (exit {proc.returncode})", "log": log})
        else:
            state.update({"status": "ready", "error": "", "log": log})
    except Exception as exc:
        state.update({"status": "failed", "error": f"依赖安装失败: {exc}", "log": ""})
    finally:
        state["updated_at"] = _now()
        _write_state(plugin_id, state)
        try:
            from .registry import get_source_hub_registry

            get_source_hub_registry().reload()
        except Exception:
            pass
        shutil.rmtree(req.parent, ignore_errors=True)


def install_from_zip(zip_path: str | Path) -> Dict[str, Any]:
    """Validate and install one plugin zip.  Dependencies run in background."""
    source = Path(zip_path)
    if not source.is_file():
        return {"ok": False, "error": "插件包不存在"}
    try:
        with zipfile.ZipFile(source) as zf:
            members = _safe_members(zf)
            prefix = _package_prefix(members)
            with tempfile.TemporaryDirectory(prefix="chaco-plugin-unpack-") as temp_dir:
                root = Path(temp_dir) / "plugin"
                root.mkdir(parents=True, exist_ok=True)
                _extract(members, zf, root, prefix)
                manifest = _validate_manifest(root)
                plugin_id = str(manifest["plugin_id"])

                dest = installed_plugins_dir() / plugin_id
                if dest.exists():
                    return {"ok": False, "error": f"插件 {plugin_id} 已存在；同 id 安装会被拒绝"}
                try:
                    from .registry import get_source_hub_registry

                    if get_source_hub_registry().get_plugin(plugin_id) is not None:
                        return {"ok": False, "error": f"插件 {plugin_id} 与内置插件冲突"}
                except Exception:
                    pass

                version = str(manifest.get("version") or "")
                dependencies = manifest.get("dependencies")
                if not isinstance(dependencies, list):
                    req_path = root / "requirements.txt"
                    dependencies = []
                    if req_path.is_file():
                        dependencies = [
                            line.strip()
                            for line in req_path.read_text(encoding="utf-8").splitlines()
                            if line.strip() and not line.strip().startswith("#")
                        ]
                dependencies = [str(item).strip() for item in dependencies if str(item).strip()]

                shutil.move(str(root), str(dest))
                state = {
                    "plugin_id": plugin_id,
                    "version": version,
                    "dependencies": dependencies,
                    "status": "ready" if not dependencies else "installing",
                    "error": "",
                    "log": "",
                    "installed_at": _now(),
                    "updated_at": _now(),
                }
                _write_state(plugin_id, state)
                if dependencies:
                    thread = threading.Thread(
                        target=_install_dependencies,
                        args=(plugin_id, dependencies, state),
                        daemon=True,
                    )
                    thread.start()
                else:
                    try:
                        from .registry import get_source_hub_registry

                        get_source_hub_registry().reload()
                    except Exception:
                        pass
                return {
                    "ok": True,
                    "plugin_id": plugin_id,
                    "status": state["status"],
                    "version": version,
                    "dependencies": dependencies,
                    "install_path": str(dest),
                }
    except zipfile.BadZipFile:
        return {"ok": False, "error": "不是有效的 zip 文件"}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def uninstall(plugin_id: str) -> Dict[str, Any]:
    key = str(plugin_id or "").strip()
    if not _PLUGIN_ID_RE.match(key):
        return {"ok": False, "error": "无效的 plugin_id"}
    dest = installed_plugins_dir() / key
    try:
        from .registry import get_source_hub_registry

        registry = get_source_hub_registry()
        loaded = registry.get_plugin(key)
        if loaded is not None and loaded.source == "builtin":
            return {"ok": False, "error": "内置插件不可卸载"}
        if loaded is not None:
            try:
                loaded.plugin.on_unload()
            except Exception:
                pass
    except Exception:
        pass
    if not dest.exists():
        return {"ok": False, "error": "插件未安装"}
    shutil.rmtree(dest, ignore_errors=True)
    shutil.rmtree(plugin_deps_dir(key), ignore_errors=True)
    _state_path(key).unlink(missing_ok=True)
    for name in [n for n in list(sys.modules) if n == f"_chaco_source_hub_plugins.{key}" or n.startswith(f"_chaco_source_hub_plugins.{key}.")]:
        sys.modules.pop(name, None)
    try:
        from .registry import get_source_hub_registry

        get_source_hub_registry().reload()
    except Exception:
        pass
    return {"ok": True, "plugin_id": key}


def build_template_zip(plugin_id: str = "my_channel", name: str = "我的信源") -> bytes:
    """A minimal, installable plugin skeleton."""
    import io

    key = plugin_id if _PLUGIN_ID_RE.match(plugin_id) else "my_channel"
    manifest = {
        "plugin_id": key,
        "name": name,
        "version": "0.1.0",
        "description": "自定义信源插件",
        "kind": "source_channel",
        "api_version": "1",
        "entry": "plugin:Plugin",
        "enabled_by_default": True,
        "builtin": False,
        "dependencies": [],
        "ui": {"mode": "generic"},
        "actions": [{"name": "collect", "label": "采集", "fields": [{"name": "query", "type": "text", "required": True}]}],
    }
    plugin_py = '''from __future__ import annotations

from typing import Any, Dict

from server.app.extend_util.source_hub.models import PluginActionResult, PluginManifest
from server.app.extend_util.source_hub.plugin_base import SourceHubPlugin


class Plugin(SourceHubPlugin):
    manifest = PluginManifest(plugin_id="%s", name="%s", version="0.1.0")

    def action_collect(self, payload: Dict[str, Any]) -> PluginActionResult:
        query = str((payload or {}).get("query") or "").strip()
        if not query:
            return PluginActionResult(ok=False, error="query is required")
        return PluginActionResult(ok=True, data={"query": query, "items": []})
''' % (key, name)
    readme = f"# {name}\n\nplugin_id: `{key}`\n\n开发时放在 `data/source_hub/plugins/{key}/`，或压成 zip 从信源插件页安装。\n"
    test_py = '''from plugin import Plugin


def test_collect_requires_query():
    result = Plugin().action_collect({})
    assert result.ok is False
'''
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"{key}/manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        zf.writestr(f"{key}/plugin.py", plugin_py)
        zf.writestr(f"{key}/requirements.txt", "")
        zf.writestr(f"{key}/actions.json", json.dumps(manifest["actions"], ensure_ascii=False, indent=2))
        zf.writestr(f"{key}/README.md", readme)
        zf.writestr(f"{key}/tests/test_plugin.py", test_py)
    return buffer.getvalue()
