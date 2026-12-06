"""ffmpeg 音频规范化."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


def ffmpeg_bin() -> str | None:
    for cand in (
        shutil.which("ffmpeg"),
        str(Path(__file__).resolve().parents[2] / "tools" / "ffmpeg"),
        "/usr/bin/ffmpeg",
    ):
        if cand and Path(cand).is_file():
            return cand
    return None


def has_ffmpeg() -> bool:
    return ffmpeg_bin() is not None


def to_wav_16k_mono(src: Path, dest: Path) -> Path:
    ff = ffmpeg_bin()
    if not ff:
        raise RuntimeError("未找到 ffmpeg，请先安装: sudo apt install ffmpeg")
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ff,
        "-y",
        "-i",
        str(src),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(dest),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg 失败: {proc.stderr[-500:]}")
    return dest
