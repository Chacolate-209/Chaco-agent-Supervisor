from __future__ import annotations

import importlib.util
import json
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
BUILD_SCRIPT = PROJECT_ROOT / "chat" / "scripts" / "build-python-env.py"


def _load_builder():
    spec = importlib.util.spec_from_file_location("chaco_desktop_runtime_builder", BUILD_SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load desktop runtime builder: {BUILD_SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> None:
    builder = _load_builder()
    reachable = {
        path.relative_to(PROJECT_ROOT).as_posix()
        for path in builder.collect_scan_files(PROJECT_ROOT)
    }
    imports = builder.collect_import_roots(PROJECT_ROOT)

    expected_reachable = {
        "server/desktop_entry.py",
        "server/app/__init__.py",
        "server/app/core_tool/core/task_processor.py",
        "server/app/core_tool/agent_toolkit/api.py",
        "server/app/views/browser.py",
    }
    unexpected_reachable = {
        "server/app/extend_util/standalone_ocr_translator.py",
        "server/app/extend_util/source_hub/plugins/bilibili/vendor/bilinote/web/app.py",
    }

    assert expected_reachable <= reachable, sorted(expected_reachable - reachable)
    assert not (unexpected_reachable & reachable), sorted(unexpected_reachable & reachable)
    assert not ({"PyQt6", "PySide6", "cv2", "easyocr", "modelscope", "paddleocr", "browser_use", "torch", "sentence_transformers", "transformers"} & imports), sorted(
        {"PyQt6", "PySide6", "cv2", "easyocr", "modelscope", "paddleocr", "browser_use", "torch", "sentence_transformers", "transformers"} & imports
    )

    package = json.loads((PROJECT_ROOT / "chat" / "package.json").read_text(encoding="utf-8"))
    build = package["build"]
    assert "node_modules/**/*" not in build["files"]
    # xterm is the only Electron-side runtime dependency; the web stack is
    # bundled by Vite and must not leak back into the packaged dependency tree.
    assert set(package.get("dependencies") or {}) <= {"@xterm/xterm", "@xterm/addon-fit"}
    assert "electron-dev" not in package.get("devDependencies", {})

    server_resource = next(
        item for item in build["extraResources"] if item.get("to") == "server"
    )
    filters = set(server_resource.get("filter") or [])
    assert {"!scripts/**", "!.agent_toolkit/**", "!output/**"} <= filters

    prepare_source = (PROJECT_ROOT / "chat" / "scripts" / "prepare-python-env.js").read_text(
        encoding="utf-8"
    )
    assert "'PyQt6'" not in prepare_source
    assert "'PySide6'" not in prepare_source

    packaged_lock = (
        PROJECT_ROOT / "chat" / "desktop-env" / "requirements-desktop-lock.txt"
    ).read_text(encoding="utf-8")
    retired_distributions = (
        "PyQt6==",
        "PySide6==",
        "paddleocr==",
        "paddlepaddle==",
        "modelscope==",
        "browser-use==",
        "funasr==",
        "librosa==",
        "easyocr==",
        "opencv-python-headless==",
        "torchvision==",
        "torch==",
        "sentence-transformers==",
        "transformers==",
    )
    assert not any(name.lower() in packaged_lock.lower() for name in retired_distributions)
    assert "onnxruntime==" in packaged_lock.lower()

    source_descriptor = (
        PROJECT_ROOT / "chat" / "desktop-env" / "environment-source.yml"
    ).read_text(encoding="utf-8")
    assert "packaged_requirements: requirements-desktop-lock.txt" in source_descriptor
    assert "pyqt" not in source_descriptor.lower()

    print(
        json.dumps(
            {
                "reachable_python_files": len(reachable),
                "import_roots": len(imports),
                "status": "ok",
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
