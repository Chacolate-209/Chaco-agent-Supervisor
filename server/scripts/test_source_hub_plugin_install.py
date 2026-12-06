"""Source Hub plugin install/uninstall: local zip, private deps, no id clashes."""

from __future__ import annotations

import sys
import tempfile
import zipfile
from pathlib import Path
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.extend_util.source_hub import plugin_installer
from server.app.extend_util.source_hub import registry as registry_module
from server.app.extend_util.source_hub.registry import SourceHubRegistry


def assert_true(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def _write_zip(path: Path, members: dict[str, str | bytes]) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in members.items():
            zf.writestr(name, content)


def test_template_install_action_and_uninstall() -> None:
    with tempfile.TemporaryDirectory() as temp_dir:
        root = Path(temp_dir)
        builtin = root / "builtin"
        installed = root / "installed"
        deps = root / "deps"
        state = root / "state"
        for path in (builtin, installed, deps, state):
            path.mkdir(parents=True, exist_ok=True)
        registry = SourceHubRegistry(auto_discover=False)
        with (
            patch.object(plugin_installer, "installed_plugins_dir", lambda: installed),
            patch.object(plugin_installer, "plugin_deps_dir", lambda plugin_id: deps / plugin_id),
            patch.object(plugin_installer, "plugin_state_dir", lambda: state),
            patch.object(registry_module, "installed_plugins_dir", lambda: installed),
            patch.object(registry_module, "builtin_plugins_dir", lambda: builtin),
            patch.object(registry_module, "plugin_deps_dir", lambda plugin_id: deps / plugin_id),
            patch.object(registry_module, "get_source_hub_registry", lambda: registry),
        ):
            zip_path = root / "demo.zip"
            zip_path.write_bytes(plugin_installer.build_template_zip("demo_channel", "演示插件"))
            result = plugin_installer.install_from_zip(zip_path)
            assert_true(result.get("ok") is True, f"install failed: {result}")
            assert_true((installed / "demo_channel" / "manifest.json").is_file(), "plugin files missing")

            registry.reload()
            loaded = registry.get_plugin("demo_channel")
            assert_true(loaded is not None, "installed plugin was not discovered")
            assert_true(loaded.source == "installed", f"wrong source: {loaded.source}")
            action = registry.run_action("demo_channel", "collect", {"query": "AI"})
            assert_true(action.ok is True, f"action failed: {action.to_dict()}")

            again = plugin_installer.install_from_zip(zip_path)
            assert_true(again.get("ok") is False, "same-id install was not rejected")

            removed = plugin_installer.uninstall("demo_channel")
            assert_true(removed.get("ok") is True, f"uninstall failed: {removed}")
            assert_true(not (installed / "demo_channel").exists(), "plugin directory survived uninstall")
            registry.reload()
            assert_true(registry.get_plugin("demo_channel") is None, "uninstalled plugin is still loaded")


def test_zip_traversal_is_rejected() -> None:
    with tempfile.TemporaryDirectory() as temp_dir:
        root = Path(temp_dir)
        installed = root / "installed"
        installed.mkdir(parents=True, exist_ok=True)
        zip_path = root / "bad.zip"
        _write_zip(
            zip_path,
            {
                "manifest.json": '{"plugin_id":"bad","name":"bad","entry":"plugin:Plugin"}',
                "../../evil.txt": "boom",
            },
        )
        with (
            patch.object(plugin_installer, "installed_plugins_dir", lambda: installed),
            patch.object(plugin_installer, "plugin_state_dir", lambda: root / "state"),
        ):
            result = plugin_installer.install_from_zip(zip_path)
        assert_true(result.get("ok") is False, "path traversal zip was accepted")
        assert_true("非法路径" in str(result.get("error") or ""), f"unexpected error: {result}")


def test_template_zip_contains_manifest_and_entry() -> None:
    data = plugin_installer.build_template_zip("sample_plugin", "示例")
    with tempfile.TemporaryDirectory() as temp_dir:
        zip_path = Path(temp_dir) / "t.zip"
        zip_path.write_bytes(data)
        with zipfile.ZipFile(zip_path) as zf:
            names = set(zf.namelist())
        assert_true("sample_plugin/manifest.json" in names, f"manifest missing: {names}")
        assert_true("sample_plugin/plugin.py" in names, f"entry missing: {names}")


def main() -> int:
    test_template_install_action_and_uninstall()
    test_zip_traversal_is_rejected()
    test_template_zip_contains_manifest_and_entry()
    print("source hub plugin install tests passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
