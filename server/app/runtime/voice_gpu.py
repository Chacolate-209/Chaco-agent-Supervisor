"""Hardware gate and pinned downloads for the Windows CUDA voice plugin."""

import csv
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
MIN_FREE_MIB = 3072
BUNDLE_NAME = "cuda12-2.0.4"
GPU_READY = "CHACO_VOICE_CUDA_READY"
FILES_HOST = "https://files.pythonhosted.org/packages/"
ASR_HOST = ("https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/"
            "resolve/2365baeacb507f821a0c8120fcee3d484dba7a07/")
ASSETS = (
    ("https://huggingface.co/csukuangfj2/sherpa-onnx-wheels/resolve/5a9479cfc15686923ce28136f5871bc1f7d2707b/"
     "cuda/2.0.4/sherpa_onnx-2.0.4%2Bcuda12.cudnn9-cp311-cp311-win_amd64.whl",
     214654572, "228c5ab4e9eb62a2a2aefebecda4d073ce1f5fa6b32aa6c075a2e3d00c47593e", "runtime"),
    (FILES_HOST + "70/61/7d7b3c70186fb651d0fbd35b01dbfc8e755f69fd58f817f3d0f642df20c3/nvidia_cublas_cu12-12.8.4.1-py3-none-win_amd64.whl",
     567544208, "47e9b82132fa8d2b4944e708049229601448aaad7e6f296f630f2d1a32de35af", "runtime"),
    (FILES_HOST + "30/a5/a515b7600ad361ea14bfa13fb4d6687abf500adc270f19e89849c0590492/nvidia_cuda_runtime_cu12-12.8.90-py3-none-win_amd64.whl",
     944318, "c0c6027f01505bfed6c3b21ec546f69c687689aad5f1a377554bc6ca4aa993a8", "runtime"),
    (FILES_HOST + "39/6a/5e9910b2b2c9dcddee9aaef372b3db0f08b9f7eaf1d462f859461a79caf9/nvidia_cudnn_cu12-9.8.0.87-py3-none-win_amd64.whl",
     684630375, "b4b5cfddc32aa4180f9d390ee99e9a9f55a89e7087329b41aba4319327e22466", "runtime"),
    (FILES_HOST + "7d/ec/ce1629f1e478bb5ccd208986b5f9e0316a78538dd6ab1d0484f012f8e2a1/nvidia_cufft_cu12-11.3.3.83-py3-none-win_amd64.whl",
     192216559, "7a64a98ef2a7c47f905aaf8931b69a3a43f27c55530c698bb2ed7c75c0b42cb7", "runtime"),
    (FILES_HOST + "ed/d7/34f02dad2e30c31b10a51f6b04e025e5dd60e5f936af9045a9b858a05383/nvidia_nvjitlink_cu12-12.8.93-py3-none-win_amd64.whl",
     268553710, "bd93fbeeee850917903583587f4fc3a4eafa022e34572251368238ab5e6bd67f", "runtime"),
    (FILES_HOST + "45/51/52a3d84baa2136cc8df15500ad731d74d3a1114d4c123e043cb608d4a32b/nvidia_cuda_nvrtc_cu12-12.8.93-py3-none-win_amd64.whl",
     73586838, "7a4b6b2904850fe78e0bd179c4b655c404d4bb799ef03ddc60804247099ae909", "runtime"),
    (ASR_HOST + "model.onnx",
     937617178, "977016bd9c79f9eb343430b5cc305e07ab64d5212dff41b0dcfa1694bee9a8cb", "asr/model.onnx"),
    (ASR_HOST + "tokens.txt",
     315894, "f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc", "asr/tokens.txt"),
    (ASR_HOST + "test_wavs/zh.wav",
     178988, "b77f1794fe374a0ba1ee1dc458bfaf9349496cbbfc32780c50ba3c5a7ad8e373", "asr/probe.wav"),
    ("https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/kokoro-multi-lang-v1_1.tar.bz2",
     364855331, "b78e1ac42b852e839cceaafbe88f66806bf5860992d1d7b9a3f2ad1198427aed", "tts"),
)


@dataclass(frozen=True)
class VoiceGpu:
    uuid: str
    name: str
    driver: str
    total_mib: int
    free_mib: int


def detect_gpu(*, preferred: str | None = None) -> tuple[VoiceGpu | None, str]:
    program_files = Path(os.environ.get("ProgramW6432") or os.environ.get("ProgramFiles", r"C:\Program Files"))
    system = Path(os.environ.get("SystemRoot", r"C:\Windows"))
    smi = next((path for path in (
        system / "System32" / "nvidia-smi.exe",
        program_files / "NVIDIA Corporation" / "NVSMI" / "nvidia-smi.exe",
    ) if path.is_file()), None) or shutil.which("nvidia-smi.exe")
    if not smi:
        return None, "未检测到可用的 NVIDIA CUDA 显卡或驱动。"
    try:
        output = subprocess.run(
            [str(smi), "--query-gpu=uuid,name,driver_version,memory.total,memory.free,compute_cap",
             "--format=csv,noheader,nounits"], check=True, capture_output=True,
            encoding="utf-8", errors="replace", timeout=4, creationflags=FLAGS,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None, "无法读取 NVIDIA 显卡状态，请检查显卡驱动。"
    candidates = []
    visible = os.getenv("CUDA_VISIBLE_DEVICES")
    allowed = {item.strip() for item in visible.split(",")} if visible is not None else None
    for index, row in enumerate(csv.reader(output.splitlines(), skipinitialspace=True)):
        try:
            uuid, name, driver, total, free, capability = [item.strip() for item in row]
            if not uuid.startswith("GPU-") or (allowed is not None and str(index) not in allowed and uuid not in allowed):
                continue
            if tuple(map(int, driver.split("."))) < (572, 61) or float(capability) < 7.5:
                continue
            candidates.append(VoiceGpu(uuid, name, driver, int(total), int(free)))
        except ValueError:
            continue
    if not candidates:
        return None, "未检测到兼容的 CUDA 显卡。需要计算能力 7.5+ 和支持 CUDA 12.8 的 NVIDIA 驱动。"
    gpu = max(candidates, key=lambda item: (item.uuid == preferred, item.free_mib, item.total_mib))
    return gpu, ""


def worker_env(gpu: VoiceGpu, bundle: Path) -> dict[str, str]:
    library_roots = [bundle / "runtime" / "sherpa_onnx" / "lib"]
    library_roots += sorted((bundle / "runtime" / "nvidia").glob("*/bin"))
    return {
        **os.environ,
        "CUDA_VISIBLE_DEVICES": gpu.uuid,
        "PATH": os.pathsep.join([*(str(root) for root in library_roots), os.environ.get("PATH", "")]),
    }
