"""Optional local speech runtime for the desktop companion."""

from __future__ import annotations

import atexit
import hashlib
import json
import os
import platform
import queue
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

from .paths import get_runtime_root
from .voice_gpu import ASSETS, BUNDLE_NAME, FLAGS, GPU_READY, MIN_FREE_MIB, detect_gpu, worker_env

DOWNLOAD_SIZE = sum(asset[1] for asset in ASSETS)


class VoiceError(RuntimeError):
    pass


def supported() -> bool:
    return (sys.platform == "win32" and sys.version_info[:2] == (3, 11)
            and platform.machine().lower() in {"amd64", "x86_64"})


def _extract(archive: Path, target: Path, *, wheel: bool) -> None:
    """Copy regular files only, under a fresh staging directory."""
    expanded = 0
    with (zipfile.ZipFile(archive) if wheel else tarfile.open(archive, "r:bz2")) as contents:
        members = contents.infolist() if wheel else contents
        for member in members:
            if wheel and member.is_dir() or not wheel and not member.isfile():
                continue
            name = PurePosixPath(member.filename if wheel else member.name)
            if name.is_absolute() or ".." in name.parts or any(
                ":" in part or "\\" in part for part in name.parts
            ):
                raise VoiceError("语音包包含无效路径")
            parts = name.parts if wheel else name.parts[1:]
            if not parts or (wheel and parts[0].endswith(".data")):
                continue
            expanded += member.file_size if wheel else member.size
            if expanded > 1_800_000_000:
                raise VoiceError("语音包解压超过大小限制")
            output = target.joinpath(*parts)
            output.parent.mkdir(parents=True, exist_ok=True)
            source = contents.open(member) if wheel else contents.extractfile(member)
            with source, output.open("wb") as dest:
                shutil.copyfileobj(source, dest)


class VoicePlugin:
    def __init__(self, root: Path | None = None):
        self.root = root or get_runtime_root() / "plugins" / "voice-chat"
        self.bundle = self.root / BUNDLE_NAME
        self.preferences = self.root / "gpu-preferences.json"
        self.lock = threading.RLock()
        self.slot = threading.Lock()
        self.process = None
        self.results = None
        self.idle_timer = None
        self.installing = False
        self.downloaded = 0
        self.error = ""
        self.gpu_checked_at = float("-inf")
        self.gpu = None
        self.gpu_error = ""
        self.worker_gpu = None

    def _hardware(self, *, refresh=False):
        if not supported():
            return None, "语音插件需要 Windows x64 的 Chaco 桌面运行环境（Python 3.11）。"
        with self.lock:
            if refresh or time.monotonic() - self.gpu_checked_at >= 10:
                self.gpu, self.gpu_error = detect_gpu(preferred=self.worker_gpu or self._verification_stamp().split("/", 1)[0])
                self.gpu_checked_at = time.monotonic()
            return self.gpu, self.gpu_error

    @staticmethod
    def _identity(gpu) -> str:
        return f"{gpu.uuid}/{gpu.driver}"

    def _verification_stamp(self) -> str:
        try:
            return (self.bundle / ".ready").read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    def _verified(self, gpu) -> bool:
        return self._verification_stamp() == self._identity(gpu)

    def _prefs(self) -> dict:
        try:
            data = json.loads(self.preferences.read_text("utf-8"))
            if isinstance(data, dict):
                return data
        except (OSError, ValueError):
            pass
        return {}

    def status(self, *, refresh_gpu=False) -> dict:
        with self.lock:
            installed = (self.bundle / ".ready").is_file()
            prefs = self._prefs()
            gpu, reason = self._hardware(refresh=refresh_gpu)
            verified = bool(gpu and self._verified(gpu))
            running = self.process is not None and self.process.poll() is None
            if running and (not verified or self.worker_gpu != gpu.uuid):
                self.stop()
                running = False
            return {
                "supported": supported(), "installed": installed, "gpu_available": gpu is not None,
                "gpu_name": gpu.name if gpu else "", "gpu_free_mib": gpu.free_mib if gpu else None,
                "gpu_reason": reason or (f"启动语音至少需要 {MIN_FREE_MIB // 1024} GB 空闲显存。"
                                         if not running and gpu and gpu.free_mib < MIN_FREE_MIB else ""),
                "gpu_verified": verified,
                "legacy_installed": (self.root / "cpu-2.0.4" / ".ready").is_file(),
                "installing": self.installing, "error": self.error,
                "downloaded_bytes": self.downloaded, "download_bytes": DOWNLOAD_SIZE,
                "enabled": verified and prefs.get("enabled") is True,
                "input_enabled": prefs.get("input_enabled") is not False,
                "auto_read": prefs.get("auto_read") is True,
                "running": running,
            }

    def _require_startable_gpu(self):
        gpu, reason = self._hardware(refresh=True)
        if gpu is None:
            raise VoiceError(reason)
        if gpu.free_mib < MIN_FREE_MIB:
            raise VoiceError(f"当前空闲显存不足 {MIN_FREE_MIB // 1024} GB，请释放显存后重试。")
        return gpu

    def _verify_cuda(self, bundle: Path, gpu) -> None:
        try:
            probe = subprocess.run(
                self._command(bundle) + ["--probe"], capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=90, creationflags=FLAGS, env=worker_env(gpu, bundle),
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise VoiceError("CUDA 验证无法完成，请检查显卡驱动与空闲显存。") from exc
        if (probe.returncode != 0 or GPU_READY not in probe.stdout.splitlines()
                or "fallback to cpu" in probe.stderr.lower()):
            raise VoiceError("CUDA 转写或朗读验证失败，请检查显卡驱动与空闲显存。")
        (bundle / ".ready").write_text(self._identity(gpu), encoding="utf-8")

    def configure(self, changes: dict) -> dict:
        with self.lock:
            if changes.get("enabled") is True and not self.status()["enabled"]:
                if not (self.bundle / ".ready").is_file():
                    raise VoiceError("请先下载 GPU 语音插件")
                gpu = self._require_startable_gpu()
                if not self._verified(gpu):
                    self._verify_cuda(self.bundle, gpu)
            prefs = self._prefs()
            for key in ("enabled", "input_enabled", "auto_read"):
                if isinstance(changes.get(key), bool):
                    prefs[key] = changes[key]
            self.root.mkdir(parents=True, exist_ok=True)
            temporary = self.preferences.with_suffix(".tmp")
            temporary.write_text(json.dumps(prefs), encoding="utf-8")
            temporary.replace(self.preferences)
            if not prefs.get("enabled"):
                self.stop()
            return self.status()

    def install(self) -> dict:
        with self.lock:
            if self.installing or self.status()["installed"]:
                return self.status()
            self._require_startable_gpu()
            self.root.mkdir(parents=True, exist_ok=True)
            cached = sum(min(self._archive(index).stat().st_size, asset[1])
                         for index, asset in enumerate(ASSETS) if self._archive(index).is_file())
            if shutil.disk_usage(self.root).free + cached < 8_000_000_000:
                raise VoiceError("GPU 语音包需要至少 8 GB 可用磁盘空间进行下载和解压。")
            self.installing = True
            self.downloaded = 0
            self.error = ""
            threading.Thread(target=self._install, name="voice-install", daemon=True).start()
            return self.status()

    def _install(self):
        try:
            with tempfile.TemporaryDirectory(prefix="install-", dir=self.root) as directory:
                staging = Path(directory) / "bundle"
                for index, (url, size, expected, destination) in enumerate(ASSETS):
                    archive = self._archive(index)
                    self._download(url, size, expected, archive)
                    output = staging / destination
                    if "/" in destination:
                        output.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(archive, output)
                    else:
                        _extract(archive, output, wheel=destination == "runtime")
                self._verify_cuda(staging, self._require_startable_gpu())
                staging.rename(self.bundle)
            self._clear_downloads()
        except Exception as exc:
            with self.lock:
                self.error = f"下载或安装失败：{exc}"
        finally:
            with self.lock:
                self.installing = False

    def _download(self, url: str, size: int, expected: str, target: Path) -> None:
        size_read = target.stat().st_size if target.is_file() else 0
        if size_read > size:
            target.unlink()
            size_read = 0
        headers = {
            "Accept": "application/octet-stream", "User-Agent": "Chaco-Voice",
        }
        if size_read < size:
            if size_read:
                headers["Range"] = f"bytes={size_read}-"
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=35) as response:
                if response.status == 200:
                    size_read = 0
                elif not response.headers.get("Content-Range", "").startswith(f"bytes {size_read}-"):
                    raise VoiceError("下载服务器返回了无效的续传范围")
                with self.lock:
                    self.downloaded += size_read
                with target.open("ab" if size_read else "wb") as output:
                    while chunk := response.read(128 * 1024):
                        size_read += len(chunk)
                        if size_read > size:
                            raise VoiceError("下载文件大小不匹配")
                        output.write(chunk)
                        with self.lock:
                            self.downloaded += len(chunk)
        else:
            with self.lock:
                self.downloaded += size_read
        if size_read != size:
            raise VoiceError("下载未完成，可重试续传")
        with target.open("rb") as source:
            digest = hashlib.file_digest(source, "sha256").hexdigest()
        if digest != expected:
            target.unlink()
            raise VoiceError("下载文件校验失败")

    def _archive(self, index: int) -> Path:
        return self.root / f"{BUNDLE_NAME}-download-{index}.part"

    def _clear_downloads(self) -> None:
        for index in range(len(ASSETS)):
            self._archive(index).unlink(missing_ok=True)

    def uninstall(self) -> dict:
        with self.lock:
            if self.installing:
                raise VoiceError("请等待当前下载结束")
            self.stop()
            if self.bundle.exists():
                shutil.rmtree(self.bundle)
            legacy = self.root / "cpu-2.0.4"
            if legacy.is_dir():
                shutil.rmtree(legacy)
            for index in range(4):
                (self.root / f"cpu-2.0.4-download-{index}.part").unlink(missing_ok=True)
            self._clear_downloads()
            self.preferences.unlink(missing_ok=True)
            self.downloaded = 0
            self.error = ""
            return self.status()

    @staticmethod
    def _command(bundle: Path) -> list[str]:
        return [sys.executable, "-I", "-u", str(Path(__file__).with_name("voice_worker.py")), str(bundle)]

    def _start(self, gpu):
        self.process = subprocess.Popen(
            self._command(self.bundle), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
            creationflags=FLAGS, env=worker_env(gpu, self.bundle),
        )
        self.worker_gpu = gpu.uuid
        results = self.results = queue.Queue()
        process = self.process

        def read_output():
            try:
                with process.stdout:
                    for line in process.stdout:
                        if "fallback to cpu" in line.lower():
                            results.put(json.dumps({"ok": False, "error": "CUDA 初始化失败，语音推理已停止。"}))
                            if process.poll() is None:
                                process.kill()
                            break
                        if line.startswith('{"ok":'):
                            results.put(line)
            finally:
                results.put(None)

        threading.Thread(target=read_output, name="voice-output", daemon=True).start()

    def stop(self) -> None:
        with self.lock:
            if self.idle_timer:
                self.idle_timer.cancel()
                self.idle_timer = None
            if self.process:
                process, self.process = self.process, None
                self.worker_gpu = None
                if process.poll() is None:
                    process.kill()
                if process.stdin:
                    try:
                        process.stdin.close()
                    except OSError:
                        pass
                process.wait(timeout=3)

    def _stop_if_idle(self, process) -> None:
        with self.lock:
            if self.process is process and not self.slot.locked():
                self.stop()

    def infer(self, operation: str, payload: str) -> str:
        if not self.slot.acquire(blocking=False):
            raise VoiceError("语音插件正在处理，请稍后再试")
        process = None
        try:
            with self.lock:
                status = self.status()
                if status["gpu_reason"]:
                    raise VoiceError(status["gpu_reason"])
                if not status["enabled"] or (operation == "asr" and not status["input_enabled"]):
                    raise VoiceError("语音功能已关闭")
                if self.idle_timer:
                    self.idle_timer.cancel()
                    self.idle_timer = None
                if self.process is None or self.process.poll() is not None:
                    self.stop()
                    gpu = self._require_startable_gpu()
                    if not self._verified(gpu):
                        raise VoiceError("显卡或驱动已更换，请在设置重新验证 CUDA。")
                    self._start(gpu)
                process, results = self.process, self.results
            process.stdin.write(json.dumps({"operation": operation, "payload": payload}) + "\n")
            process.stdin.flush()
            line = results.get(timeout=75)
            if not line:
                raise OSError("voice process closed its output")
            result = json.loads(line)
            if not result.get("ok"):
                raise VoiceError(result.get("error") or "语音处理失败")
            return result["value"]
        except (OSError, ValueError, queue.Empty) as exc:
            with self.lock:
                if process is not None and self.process is process:
                    self.stop()
            raise VoiceError("语音进程中断或响应超时") from exc
        finally:
            with self.lock:
                self.slot.release()
                if self.process is not None:
                    self.idle_timer = threading.Timer(90, self._stop_if_idle, (self.process,))
                    self.idle_timer.daemon = True
                    self.idle_timer.start()


voice_plugin = VoicePlugin()
atexit.register(voice_plugin.stop)
