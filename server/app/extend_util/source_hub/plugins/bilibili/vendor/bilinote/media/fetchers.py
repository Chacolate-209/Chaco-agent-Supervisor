"""音频下载：yt-dlp 主路径 + BBDown 回退."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Optional

from bilinote.config import AppConfig, write_netscape_cookies


class FetchResult:
    def __init__(self, path: Path, downloader: str):
        self.path = path
        self.downloader = downloader


def _find_ffmpeg() -> Optional[str]:
    import shutil

    for cand in (
        shutil.which("ffmpeg"),
        str(Path(__file__).resolve().parents[2] / "tools" / "ffmpeg"),
        "/usr/bin/ffmpeg",
    ):
        if cand and Path(cand).is_file():
            return cand
    return None


def fetch_audio_ytdlp(config: AppConfig, bvid: str, out_dir: Path) -> FetchResult:
    try:
        import yt_dlp
    except ImportError as e:
        raise RuntimeError("未安装 yt-dlp，请 pip install yt-dlp") from e

    out_dir.mkdir(parents=True, exist_ok=True)
    url = f"https://www.bilibili.com/video/{bvid}"
    outtmpl = str(out_dir / f"{bvid}.%(ext)s")
    ffmpeg_path = _find_ffmpeg()

    ydl_opts: dict = {
        # 优先纯音频流，避免必须后处理
        "format": "bestaudio/best",
        "outtmpl": outtmpl,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "retries": 5,
        "fragment_retries": 5,
        "socket_timeout": 30,
        "http_headers": {
            "Referer": "https://www.bilibili.com",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        },
    }
    if ffmpeg_path:
        ydl_opts["ffmpeg_location"] = str(Path(ffmpeg_path).parent)
        ydl_opts["postprocessors"] = [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "m4a",
                "preferredquality": "192",
            }
        ]

    cookie_path = write_netscape_cookies(config)
    if cookie_path and cookie_path.is_file():
        ydl_opts["cookiefile"] = str(cookie_path)

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.download([url])

    prefer = {".m4a": 0, ".mp3": 1, ".wav": 2, ".webm": 3, ".opus": 4, ".m4s": 5, ".mp4": 6}
    candidates = [
        p
        for p in out_dir.glob(f"{bvid}.*")
        if p.is_file() and p.suffix.lower() in prefer
    ]
    if not candidates:
        # 有时扩展名带双重后缀
        candidates = [p for p in out_dir.iterdir() if p.is_file() and bvid in p.name]
    if not candidates:
        raise RuntimeError(f"yt-dlp 完成但未找到 {bvid} 音频文件")
    candidates.sort(key=lambda p: prefer.get(p.suffix.lower(), 99))
    return FetchResult(candidates[0], "ytdlp")


def fetch_audio_bbdown(config: AppConfig, bvid: str, out_dir: Path) -> FetchResult:
    bb = shutil.which("BBDown") or shutil.which("bbdown")
    if not bb:
        raise RuntimeError("系统未安装 BBDown")
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [bb, bvid, "--audio-only", "--work-dir", str(out_dir)]
    # cookie
    cookie_path = write_netscape_cookies(config)
    if cookie_path:
        cmd.extend(["-c", str(cookie_path)])
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"BBDown 失败: {proc.stderr or proc.stdout}")
    # 在 out_dir 里找最新音频
    audio_exts = {".m4a", ".mp3", ".aac", ".flac", ".wav", ".mp4"}
    files = [p for p in out_dir.rglob("*") if p.suffix.lower() in audio_exts and p.is_file()]
    if not files:
        raise RuntimeError("BBDown 完成但未找到音频文件")
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return FetchResult(files[0], "bbdown")


def fetch_audio(
    config: AppConfig,
    bvid: str,
    out_dir: Path,
    backends: Optional[list[str]] = None,
) -> FetchResult:
    backends = backends or config.transcribe.downloaders or ["ytdlp", "bbdown"]
    errors: list[str] = []
    for name in backends:
        name = name.lower().strip()
        try:
            if name in ("ytdlp", "yt-dlp"):
                return fetch_audio_ytdlp(config, bvid, out_dir)
            if name == "bbdown":
                return fetch_audio_bbdown(config, bvid, out_dir)
        except Exception as e:
            errors.append(f"{name}: {e}")
    raise RuntimeError("音频下载失败:\n" + "\n".join(errors))
