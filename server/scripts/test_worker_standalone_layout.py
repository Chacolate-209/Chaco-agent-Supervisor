#!/usr/bin/env python3
"""Guard the Worker's standalone boundaries.

The Worker runs both beside the main system (same checkout) and as a lone node
on another machine.  Three things must stay true for the second case:

1. no ``server.*`` import inside the shipped Worker package;
2. a default data root that does not follow the current directory (identity and
   run history live there, so moving it looks like a new device to the master);
3. the floating panel keeps a configurable Worker endpoint.
"""

from __future__ import annotations

import os
import re
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
WORKER_PROJECT = ROOT / "chaco_worker"
PACKAGE = WORKER_PROJECT / "chaco_worker"
if str(WORKER_PROJECT) not in sys.path:
    sys.path.insert(0, str(WORKER_PROJECT))

from chaco_worker import config as worker_config  # noqa: E402


def check_no_server_imports() -> None:
    pattern = re.compile(r"^\s*(from|import)\s+server(\.|\s|$)", re.MULTILINE)
    offenders = []
    for path in sorted(PACKAGE.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        if pattern.search(text):
            offenders.append(path.name)
    assert not offenders, f"worker package imports the main system: {offenders}"
    print("NO_SERVER_IMPORTS_OK", len(list(PACKAGE.glob('*.py'))), "modules")


def check_data_root() -> None:
    with tempfile.TemporaryDirectory(prefix="worker-layout-") as tmp:
        tmp_path = Path(tmp)
        # A directory that is not a checkout must never become the data root.
        plain_root = tmp_path / "installed"
        plain_root.mkdir()
        with patch.dict(os.environ, {"CHACO_DATA_PATH": ""}, clear=False):
            first = worker_config._default_data_root(plain_root)
            # Resolution must not depend on where the process was started.
            previous = Path.cwd()
            try:
                os.chdir(tmp_path)
                second = worker_config._default_data_root(plain_root)
            finally:
                os.chdir(previous)
        assert first == second, (first, second)
        assert first == worker_config._user_data_root(), first
        assert plain_root.resolve() not in first.parents, first
        print("STANDALONE_DATA_ROOT_OK", first)

        # A checkout keeps the familiar <repo>/data/worker layout.
        checkout = tmp_path / "Chaco"
        (checkout / "server" / "app").mkdir(parents=True)
        (checkout / "data").mkdir()
        repo_root = worker_config._default_data_root(checkout)
        assert repo_root == checkout / "data" / "worker", repo_root
        print("CHECKOUT_DATA_ROOT_OK", repo_root)

        # An explicit deployment root wins, mirroring the main system.
        with patch.dict(os.environ, {"CHACO_DATA_PATH": str(tmp_path / "custom")}, clear=False):
            custom = worker_config._default_data_root(plain_root)
        assert custom == tmp_path / "custom" / "worker", custom
        print("CHACO_DATA_PATH_OK", custom)


def check_panel_endpoint_is_configurable() -> None:
    source = (WORKER_PROJECT / "desktop" / "src" / "App.vue").read_text(encoding="utf-8")
    assert "DEFAULT_WORKER_URL" in source
    assert "settings.workerUrl" in source, "panel settings must expose the Worker endpoint"
    # The saved endpoint must not be overwritten by the loopback default.
    assert 'String(saved.workerUrl || "").trim() || DEFAULT_WORKER_URL' in source
    print("PANEL_ENDPOINT_OK")


def check_no_removed_native_entrypoints() -> None:
    for path in sorted(PACKAGE.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        assert "native-terminal" not in text, path.name
        assert "agent repl" not in text, path.name
    print("NO_NATIVE_ENTRYPOINT_OK")


def main() -> int:
    check_no_server_imports()
    check_data_root()
    check_panel_endpoint_is_configurable()
    check_no_removed_native_entrypoints()
    print("ALL_STANDALONE_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
