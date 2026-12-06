from __future__ import annotations

import argparse
import fnmatch
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Iterable


PROJECT_ROOT = Path(__file__).resolve().parents[2]
CHAT_ROOT = PROJECT_ROOT / "chat"
SERVER_ROOT = PROJECT_ROOT / "server"
DATA_ROOT = PROJECT_ROOT / "data"
DEFAULT_MANIFEST = Path(__file__).with_name("competition_web_data_manifest.json")
DEFAULT_OUTPUT = PROJECT_ROOT / "release" / "Chaco-Competition-Web"

SERVER_EXCLUDE_NAMES = {
    "__pycache__",
    ".git",
    ".idea",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "node_modules",
}
SERVER_EXCLUDE_GLOBS = (
    "*.pyc",
    "*.pyo",
    "*.log",
    ".env",
)

ENV_DEFAULTS = {
    "CHACO_AUTO_START_FLOATING_ASSISTANT": "false",
    "CHACO_EAGER_VECTOR_WARMUP": "false",
    "CHACO_EAGER_KNOWLEDGE_INIT": "false",
    "CHACO_SERVER_DEBUG": "false",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build a competition-ready local Web package for Chaco."
    )
    parser.add_argument(
        "--output-dir",
        default=str(DEFAULT_OUTPUT),
        help="Package output directory. Defaults to release/Chaco-Competition-Web",
    )
    parser.add_argument(
        "--manifest",
        default=str(DEFAULT_MANIFEST),
        help="Data manifest JSON that controls which data files/dirs are copied",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=7000,
        help="Port used by the packaged local backend",
    )
    parser.add_argument(
        "--skip-frontend-build",
        action="store_true",
        help="Reuse the current chat/dist instead of running npm run build",
    )
    parser.add_argument(
        "--skip-python-env",
        action="store_true",
        help="Reuse the current chat/.desktop/python-env instead of preparing it again",
    )
    parser.add_argument(
        "--skip-zip",
        action="store_true",
        help="Do not create a sibling zip archive after the package folder is ready",
    )
    parser.add_argument(
        "--skip-model-embedding",
        action="store_true",
        help="Do not include data/model_embedding in the package",
    )
    return parser.parse_args()


def run_command(command: list[str], *, cwd: Path) -> None:
    printable = " ".join(command)
    print(f"[build] {printable}")
    subprocess.run(command, cwd=str(cwd), check=True)


def ensure_chat_dependencies() -> None:
    node_modules = CHAT_ROOT / "node_modules"
    if node_modules.exists():
        return
    run_command(["npm", "install"], cwd=CHAT_ROOT)


def load_manifest(manifest_path: Path) -> dict:
    if not manifest_path.exists():
        raise FileNotFoundError(f"Manifest not found: {manifest_path}")
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Manifest must be a JSON object.")
    payload.setdefault("files", [])
    payload.setdefault("dirs", [])
    return payload


def remove_tree(path: Path) -> None:
    if not path.exists():
        return

    def _handle_rmtree_error(func, target, exc_info):
        del exc_info
        try:
            os.chmod(target, 0o700)
        except OSError:
            pass

        if os.path.isdir(target):
            for child in Path(target).iterdir():
                if child.is_dir():
                    shutil.rmtree(child, onerror=_handle_rmtree_error)
                else:
                    try:
                        os.chmod(child, 0o700)
                    except OSError:
                        pass
                    try:
                        child.unlink()
                    except FileNotFoundError:
                        pass
        func(target)

    last_error: Exception | None = None
    for attempt in range(8):
        try:
            shutil.rmtree(path, onerror=_handle_rmtree_error)
            return
        except FileNotFoundError:
            return
        except Exception as exc:
            last_error = exc
            time.sleep(0.3 * (attempt + 1))

    if last_error is not None:
        raise last_error


def should_exclude_name(name: str) -> bool:
    lower = name.lower()
    if lower in SERVER_EXCLUDE_NAMES:
        return True
    return any(fnmatch.fnmatch(lower, pattern.lower()) for pattern in SERVER_EXCLUDE_GLOBS)


def server_copy_ignore(_src: str, names: list[str]) -> set[str]:
    ignored = set()
    for name in names:
        if should_exclude_name(name):
            ignored.add(name)
    return ignored


def copy_tree(src: Path, dst: Path, *, ignore=None) -> None:
    if not src.exists():
        raise FileNotFoundError(f"Missing required path: {src}")
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst, ignore=ignore)


def copy_file_if_exists(src: Path, dst: Path) -> bool:
    if not src.exists():
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return True


def copy_dir_if_exists(src: Path, dst: Path) -> bool:
    if not src.exists():
        return False
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)
    return True



def resolve_model_embedding_source() -> Path:
    seeded = CHAT_ROOT / ".desktop" / "data-seed" / "model_embedding"
    if seeded.exists():
        return seeded
    return DATA_ROOT / "model_embedding"


def copy_data_items(
    manifest: dict,
    runtime_data_root: Path,
    *,
    include_model_embedding: bool,
) -> dict:
    copied_files: list[str] = []
    copied_dirs: list[str] = []
    missing: list[str] = []

    files: Iterable[str] = manifest.get("files", [])
    dirs: Iterable[str] = manifest.get("dirs", [])

    for name in files:
        src = DATA_ROOT / str(name)
        dst = runtime_data_root / str(name)
        if copy_file_if_exists(src, dst):
            copied_files.append(str(name))
        else:
            missing.append(str(name))

    for name in dirs:
        item = str(name)
        if item == "model_embedding" and not include_model_embedding:
            continue
        src = resolve_model_embedding_source() if item == "model_embedding" else (DATA_ROOT / item)
        dst = runtime_data_root / item
        if copy_dir_if_exists(src, dst):
            copied_dirs.append(item)
        else:
            missing.append(item)

    return {
        "copied_files": copied_files,
        "copied_dirs": copied_dirs,
        "missing": missing,
    }


def render_env_file() -> str:
    base_env_path = SERVER_ROOT / ".env"
    lines: list[str] = []

    if base_env_path.exists():
        content = base_env_path.read_text(encoding="utf-8", errors="ignore").strip()
        if content:
            lines.append(content)

    if lines and lines[-1] != "":
        lines.append("")

    lines.append("# Competition defaults written by build_competition_web_package.py")
    for key, value in ENV_DEFAULTS.items():
        lines.append(f"{key}={value}")
    lines.append("")
    return "\n".join(lines)


def render_start_bat(port: int) -> str:
    return (
        "@echo off\r\n"
        "setlocal\r\n"
        "cd /d %~dp0\r\n"
        "set \"CHACO_ROOT=%cd%\"\r\n"
        "set \"CHACO_HOST=127.0.0.1\"\r\n"
        f"set \"CHACO_PORT={port}\"\r\n"
        "set \"CHACO_RUNTIME_ROOT=%CHACO_ROOT%\\runtime\"\r\n"
        "set \"CHACO_DATA_PATH=%CHACO_RUNTIME_ROOT%\\data\"\r\n"
        "set \"CHACO_LOG_DIR=%CHACO_RUNTIME_ROOT%\\logs\"\r\n"
        "set \"CHACO_ENV_PATH=%CHACO_RUNTIME_ROOT%\\config\\desktop.env\"\r\n"
        "set \"CHACO_FRONTEND_DIST=%CHACO_ROOT%\\frontend-dist\"\r\n"
        "set \"CHACO_PROJECT_ROOT=%CHACO_ROOT%\"\r\n"
        "set \"CHACO_SERVER_HOST=%CHACO_HOST%\"\r\n"
        "set \"CHACO_SERVER_PORT=%CHACO_PORT%\"\r\n"
        "set \"CHACO_DESKTOP_MODE=true\"\r\n"
        "if not exist \"%CHACO_ROOT%\\python-env\\python.exe\" (\r\n"
        "  echo [ERROR] python-env\\python.exe not found\r\n"
        "  pause\r\n"
        "  exit /b 1\r\n"
        ")\r\n"
        "if not exist \"%CHACO_FRONTEND_DIST%\\index.html\" (\r\n"
        "  echo [ERROR] frontend-dist\\index.html not found\r\n"
        "  pause\r\n"
        "  exit /b 1\r\n"
        ")\r\n"
        "if not exist \"%CHACO_RUNTIME_ROOT%\" mkdir \"%CHACO_RUNTIME_ROOT%\"\r\n"
        "if not exist \"%CHACO_DATA_PATH%\" mkdir \"%CHACO_DATA_PATH%\"\r\n"
        "if not exist \"%CHACO_LOG_DIR%\" mkdir \"%CHACO_LOG_DIR%\"\r\n"
        "if not exist \"%CHACO_RUNTIME_ROOT%\\config\" mkdir \"%CHACO_RUNTIME_ROOT%\\config\"\r\n"
        "start \"Chaco Web Backend\" cmd /c \"\"%CHACO_ROOT%\\python-env\\python.exe\" \"%CHACO_ROOT%\\server\\desktop_entry.py\"\"\r\n"
        "powershell -NoProfile -ExecutionPolicy Bypass -Command \"$health='http://127.0.0.1:"
        f"{port}"
        "/api/system/health'; $deadline=(Get-Date).AddSeconds(90); while((Get-Date)-lt $deadline){ try { $resp=Invoke-WebRequest -UseBasicParsing $health -TimeoutSec 2; if($resp.StatusCode -eq 200){ Start-Process 'http://127.0.0.1:"
        f"{port}"
        "/'; exit 0 } } catch {} Start-Sleep -Milliseconds 700 }; Start-Process 'http://127.0.0.1:"
        f"{port}"
        "/'\"\r\n"
        "echo Chaco Web package is starting. If the browser did not open, visit http://127.0.0.1:"
        f"{port}"
        "/\r\n"
        "exit /b 0\r\n"
    )


def render_package_readme(port: int, include_model_embedding: bool) -> str:
    model_lines = [
        f"- 内置 `model_embedding`：{'是' if include_model_embedding else '否'}",
    ]
    return "\n".join(
        [
            "# Chaco 比赛版 Web 包",
            "",
            "## 启动",
            "1. 双击 `start_chaco_web.bat`",
            f"2. 浏览器会自动打开 `http://127.0.0.1:{port}/`",
            "3. 如果需要登录，默认密码通常是 `123`，以 `runtime/config/desktop.env` 中配置为准",
            "",
            "## 包结构",
            "- `server/`: 本地后端",
            "- `frontend-dist/`: 已构建好的 Web 前端",
            "- `python-env/`: 可携带 Python 运行时",
            "- `runtime/data/`: 比赛演示数据",
            "- `runtime/config/desktop.env`: 运行配置和 API Key",
            "- `runtime/logs/`: 启动后的日志",
            "",
            "## 当前包内容",
            *model_lines,
            "",
            "## 说明",
            "- 这是本地 Web 包，不是公网部署包。评委看到的仍然是网页界面。",
            "- 不要公开分发这个目录；`runtime/config/desktop.env` 可能包含密钥。",
            "- 如果关闭浏览器后还要彻底结束服务，直接关闭名为 `Chaco Web Backend` 的命令行窗口即可。",
            "",
        ]
    ) + "\n"


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def create_zip(package_root: Path) -> Path:
    archive_base = package_root.parent / package_root.name
    archive_path = archive_base.with_suffix(".zip")
    if archive_path.exists():
        archive_path.unlink()
    shutil.make_archive(str(archive_base), "zip", root_dir=str(package_root.parent), base_dir=package_root.name)
    return archive_path


def main() -> int:
    args = parse_args()
    output_dir = Path(args.output_dir).expanduser().resolve()
    manifest_path = Path(args.manifest).expanduser().resolve()

    manifest = load_manifest(manifest_path)

    if not args.skip_frontend_build:
        ensure_chat_dependencies()
        run_command(["npm", "run", "build"], cwd=CHAT_ROOT)

    if not args.skip_python_env:
        run_command(["node", "scripts/prepare-python-env.js"], cwd=CHAT_ROOT)

    frontend_dist = CHAT_ROOT / "dist"
    python_env_root = CHAT_ROOT / ".desktop" / "python-env"

    if not frontend_dist.exists():
        raise FileNotFoundError(
            f"Frontend build output not found: {frontend_dist}. Run without --skip-frontend-build first."
        )
    if not python_env_root.exists():
        raise FileNotFoundError(
            f"Prepared python runtime not found: {python_env_root}. Run without --skip-python-env first."
        )

    remove_tree(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    runtime_root = output_dir / "runtime"
    runtime_data_root = runtime_root / "data"
    runtime_config_root = runtime_root / "config"
    runtime_log_root = runtime_root / "logs"

    runtime_data_root.mkdir(parents=True, exist_ok=True)
    runtime_config_root.mkdir(parents=True, exist_ok=True)
    runtime_log_root.mkdir(parents=True, exist_ok=True)

    print("[build] Copying packaged resources")
    copy_tree(SERVER_ROOT, output_dir / "server", ignore=server_copy_ignore)
    copy_tree(frontend_dist, output_dir / "frontend-dist")
    copy_tree(python_env_root, output_dir / "python-env")

    data_summary = copy_data_items(
        manifest,
        runtime_data_root,
        include_model_embedding=not args.skip_model_embedding,
    )

    env_path = runtime_config_root / "desktop.env"
    env_path.write_text(render_env_file(), encoding="utf-8")
    (output_dir / "start_chaco_web.bat").write_text(render_start_bat(args.port), encoding="utf-8")
    (output_dir / "README-competition-web.md").write_text(
        render_package_readme(
            args.port,
            include_model_embedding=not args.skip_model_embedding,
        ),
        encoding="utf-8",
    )

    build_info = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "project_root": str(PROJECT_ROOT),
        "output_dir": str(output_dir),
        "port": args.port,
        "manifest": str(manifest_path),
        "data": data_summary,
        "options": {
            "skip_frontend_build": args.skip_frontend_build,
            "skip_python_env": args.skip_python_env,
            "skip_model_embedding": args.skip_model_embedding,
        },
    }
    write_json(output_dir / "build-info.json", build_info)

    archive_path = None
    if not args.skip_zip:
        print("[build] Creating zip archive")
        archive_path = create_zip(output_dir)

    print("")
    print(f"Package ready: {output_dir}")
    if archive_path is not None:
        print(f"Zip ready: {archive_path}")
    print(f"Open with: {output_dir / 'start_chaco_web.bat'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
