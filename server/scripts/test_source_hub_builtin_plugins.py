"""Built-in Source Hub plugins conform to the plugin package contract."""

from __future__ import annotations

import json
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.extend_util.source_hub.paths import builtin_plugins_dir
from server.app.extend_util.source_hub.registry import get_source_hub_registry


def assert_true(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def _entry_file(root: Path, entry: str) -> Path:
    module_part = str(entry or "plugin:Plugin").partition(":")[0].strip() or "plugin"
    rel = Path(*module_part.split("."))
    return root / f"{rel}.py"


def test_builtin_manifests_and_actions() -> None:
    registry = get_source_hub_registry()
    registry.reload()
    plugins = {item.plugin_id: item for item in registry.list_plugins()}
    expected = {"bilibili", "github", "skills", "topic_news"}
    assert_true(expected.issubset(plugins), f"missing builtin plugins: {sorted(plugins)}")

    for plugin_id in sorted(expected):
        root = builtin_plugins_dir() / plugin_id
        manifest_path = root / "manifest.json"
        assert_true(manifest_path.is_file(), f"{plugin_id}: manifest.json missing")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert_true(str(manifest.get("api_version")) == "1", f"{plugin_id}: api_version")
        assert_true(_entry_file(root, str(manifest.get("entry") or "")).is_file(), f"{plugin_id}: entry file missing")
        assert_true(isinstance(manifest.get("dependencies"), list), f"{plugin_id}: dependencies must be a list")
        assert_true(isinstance(manifest.get("actions"), list) and manifest["actions"], f"{plugin_id}: actions metadata missing")
        ui = manifest.get("ui") if isinstance(manifest.get("ui"), dict) else {}
        assert_true(str(ui.get("builtin_key") or "") == plugin_id, f"{plugin_id}: builtin_key mismatch")

        loaded = plugins[plugin_id]
        assert_true(loaded.builtin is True and loaded.source == "builtin", f"{plugin_id}: wrong source")
        assert_true(loaded.status == "ready", f"{plugin_id}: status={loaded.status} error={loaded.error}")
        live = registry.get_plugin(plugin_id)
        assert_true(live is not None, f"{plugin_id}: not loaded")
        available = set(live.plugin.list_actions())
        for action in manifest["actions"]:
            name = str(action.get("name") or "").strip()
            assert_true(name in available, f"{plugin_id}: declared action {name!r} is not implemented ({sorted(available)})")


def test_builtin_plugin_health_actions() -> None:
    registry = get_source_hub_registry()
    for plugin_id in ("bilibili", "github", "skills", "topic_news"):
        result = registry.run_action(plugin_id, "health", {})
        assert_true(result.ok is True, f"{plugin_id}: health failed: {result.to_dict()}")


def main() -> int:
    test_builtin_manifests_and_actions()
    test_builtin_plugin_health_actions()
    print("source hub builtin plugin tests passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
