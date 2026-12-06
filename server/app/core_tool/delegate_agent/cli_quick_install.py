"""Whitelisted local CLI installation jobs.

The web UI may only submit a canonical provider id.  Commands and download
locations live in the bundled PowerShell script so the API can never be used as
an arbitrary shell endpoint.
"""

from __future__ import annotations

import os
import re
import subprocess
import threading
import time
import uuid
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict

from .providers import normalize_provider_id


_SCRIPT_PATH = Path(__file__).resolve().parent / "scripts" / "install_cli.ps1"
_DIRECT_PROVIDERS = {
    "codex",
    "claude",
    "opencode",
    "antigravity",
    "qwen",
}

_INSTALL_OPTIONS: Dict[str, Dict[str, Any]] = {
    "codex": {
        "method": "npm",
        "command_preview": "npm install -g @openai/codex@latest",
        "requirements": ["Node.js 18+", "npm"],
        "official_url": "https://developers.openai.com/codex/cli",
        "after_install": "首次启动 codex 时按提示登录。",
    },
    "claude": {
        "method": "npm",
        "command_preview": "npm install -g @anthropic-ai/claude-code",
        "requirements": ["Node.js 18+", "npm", "Windows 建议安装 Git for Windows"],
        "official_url": "https://docs.anthropic.com/en/docs/claude-code/getting-started",
        "after_install": "脚本会自动登记已发现的 Git Bash；首次启动 claude 时完成登录。",
    },
    "opencode": {
        "method": "npm",
        "command_preview": "npm install -g @opencode/cli",
        "requirements": ["Node.js 20+", "npm"],
        "official_url": "https://opencode.ai/docs/",
        "after_install": "启动 opencode，并用 /connect 或 opencode auth login 配置模型。",
    },
    "antigravity": {
        "method": "official_script",
        "command_preview": "irm https://antigravity.google/cli/install.ps1 | iex",
        "requirements": ["PowerShell", "可访问 antigravity.google"],
        "official_url": "https://antigravity.google/docs/cli-getting-started",
        "after_install": "首次启动 agy 时完成终端配置与账号登录。",
    },
    "deepseek_harness": {
        "method": "bundled_or_manual",
        "command_preview": "",
        "requirements": ["DeepSeek Harness Desktop，或手动选择 dsh 可执行文件"],
        "official_url": "",
        "after_install": "桌面版附带时会自动发现；其他版本请使用下方手动登记。",
    },
    "qwen": {
        "method": "npm",
        "command_preview": "npm install -g @qwen-code/qwen-code@latest",
        "requirements": ["Node.js 22+", "npm"],
        "official_url": "https://qwenlm.github.io/qwen-code-docs/en/users/quickstart/",
        "after_install": "首次启动 qwen 并运行 /auth 选择账号或模型服务。",
    },
    "hermes": {
        "method": "official_script",
        "command_preview": "iex (irm https://hermes-agent.nousresearch.com/install.ps1)",
        "requirements": ["PowerShell", "Git", "可访问 hermes-agent.nousresearch.com"],
        "official_url": "https://hermes-agent.nousresearch.com/docs/getting-started/installation",
        "after_install": "安装后运行 hermes setup --portal 或 hermes model 配置模型。",
    },
}


def list_cli_install_options() -> Dict[str, Dict[str, Any]]:
    windows_ready = os.name == "nt" and _SCRIPT_PATH.is_file()
    result = deepcopy(_INSTALL_OPTIONS)
    for provider, item in result.items():
        item["direct_install"] = bool(windows_ready and provider in _DIRECT_PROVIDERS)
        item["platform"] = "windows" if os.name == "nt" else os.name
    return result


def _now_ms() -> int:
    return int(time.time() * 1000)


def _tail(text: str, limit: int = 18000) -> str:
    value = str(text or "")
    return value[-limit:]


class CliInstallJobStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: Dict[str, Dict[str, Any]] = {}

    def start(self, provider: str) -> Dict[str, Any]:
        key = normalize_provider_id(provider)
        option = list_cli_install_options().get(key) or {}
        if not option:
            raise ValueError("不支持的 CLI")
        if not option.get("direct_install"):
            raise ValueError("该 CLI 仅支持打开官方下载页或手动登记")

        with self._lock:
            for job in self._jobs.values():
                if job.get("provider") == key and job.get("status") in {"queued", "running"}:
                    return deepcopy(job)
            job_id = f"cli-install-{uuid.uuid4().hex[:12]}"
            job = {
                "job_id": job_id,
                "provider": key,
                "status": "queued",
                "message": "等待安装",
                "output": "",
                "created_at": _now_ms(),
                "updated_at": _now_ms(),
            }
            self._jobs[job_id] = job

        threading.Thread(
            target=self._run,
            args=(job_id, key),
            name=f"chaco-install-{key}",
            daemon=True,
        ).start()
        return deepcopy(job)

    def get(self, job_id: str) -> Dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(str(job_id or "").strip())
            return deepcopy(job) if job else None

    def _update(self, job_id: str, **changes: Any) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return
            job.update(changes)
            job["updated_at"] = _now_ms()
            if len(self._jobs) > 32:
                terminal = [
                    value for value in self._jobs.values()
                    if value.get("status") in {"completed", "failed"}
                ]
                terminal.sort(key=lambda value: int(value.get("updated_at") or 0))
                for stale in terminal[: max(0, len(self._jobs) - 32)]:
                    self._jobs.pop(str(stale.get("job_id") or ""), None)

    def _run(self, job_id: str, provider: str) -> None:
        self._update(job_id, status="running", message="正在安装，请勿关闭主程序")
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        command = [
            "powershell.exe",
            "-NoLogo",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(_SCRIPT_PATH),
            "-Provider",
            provider,
        ]
        try:
            completed = subprocess.run(
                command,
                cwd=str(_SCRIPT_PATH.parent),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=1200,
                check=False,
                creationflags=creation_flags,
            )
            output = _tail("\n".join(value for value in (completed.stdout, completed.stderr) if value))
            if completed.returncode != 0:
                self._update(
                    job_id,
                    status="failed",
                    message=f"安装失败（退出码 {completed.returncode}）",
                    output=output,
                )
                return
            install = self._register_detected_provider(provider, output)
            self._update(
                job_id,
                status="completed",
                message="安装完成，已刷新本机 CLI 登记",
                output=output,
                install=install,
            )
        except subprocess.TimeoutExpired as exc:
            output = _tail("\n".join(filter(None, [str(exc.stdout or ""), str(exc.stderr or "")])))
            self._update(job_id, status="failed", message="安装超时（20 分钟）", output=output)
        except Exception as exc:
            self._update(job_id, status="failed", message=f"无法启动安装：{exc}")

    @staticmethod
    def _register_detected_provider(provider: str, output: str) -> Dict[str, Any]:
        from .cli_install import detect_cli_installs, ensure_default_providers
        from .config import DEFAULT_CONFIG, DelegateAgentConfigStore

        info = dict((detect_cli_installs().get(provider) or {}))
        marker = re.search(r"(?im)^CHACO_BINARY_PATH=(.+?)\s*$", str(output or ""))
        marked_path = str(marker.group(1) if marker else "").strip()
        if marked_path:
            try:
                binary = Path(marked_path).expanduser()
                if binary.is_file():
                    info.update(
                        {
                            "binary_path": str(binary),
                            "binary_available": True,
                            "binary_source": "quick_install",
                            "callable": True,
                            "detected": True,
                        }
                    )
            except OSError:
                pass
        if not info.get("callable"):
            raise RuntimeError("安装命令已结束，但仍未找到可执行文件；请重新打开程序后刷新")

        store = DelegateAgentConfigStore()
        cfg = store.load()
        providers = ensure_default_providers(
            cfg.get("providers") if isinstance(cfg.get("providers"), dict) else {},
            defaults=DEFAULT_CONFIG.get("providers"),
        )
        current = providers.get(provider) if isinstance(providers.get(provider), dict) else {}
        merged = dict(current)
        if info.get("home_dir"):
            merged["homeDir"] = info["home_dir"]
        if info.get("binary_path"):
            merged["binaryPath"] = info["binary_path"]
        merged["enabled"] = True
        providers[provider] = merged
        cfg["providers"] = providers
        store.save(cfg)
        return info


cli_install_job_store = CliInstallJobStore()

