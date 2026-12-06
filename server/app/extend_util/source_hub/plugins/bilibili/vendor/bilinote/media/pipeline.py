"""媒体管线：字幕优先 → 下载音频 → 规范化 → ASR."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from bilinote.bilibili.client import BiliClient, parse_bvid
from bilinote.config import AppConfig
from bilinote.media.asr import get_transcriber, list_available_engines, resolve_engine
from bilinote.media.fetchers import fetch_audio
from bilinote.media.normalize import has_ffmpeg, to_wav_16k_mono
from bilinote.models import Transcript, VideoStatus, utcnow
from bilinote.warehouse.store import Warehouse


class MediaPipeline:
    def __init__(
        self,
        config: AppConfig,
        warehouse: Optional[Warehouse] = None,
        client: Optional[BiliClient] = None,
    ):
        self.config = config
        self.warehouse = warehouse or Warehouse(config.warehouse_db)
        self.client = client or BiliClient(config)
        self.audio_dir = config.audio_dir
        self.transcript_dir = config.transcript_dir
        self.audio_dir.mkdir(parents=True, exist_ok=True)
        self.transcript_dir.mkdir(parents=True, exist_ok=True)

    def _discover_cached_media(self, bvid: str) -> Optional[Path]:
        """在 audio_dir 中查找已下载的音视频，避免重复拉取."""
        prefer = {
            ".wav": 0,
            ".m4a": 1,
            ".mp3": 2,
            ".webm": 3,
            ".opus": 4,
            ".mp4": 5,
            ".m4s": 6,
        }
        found: list[Path] = []
        if not self.audio_dir.is_dir():
            return None
        for p in self.audio_dir.iterdir():
            if not p.is_file():
                continue
            if p.name.startswith(bvid) and p.suffix.lower() in prefer:
                found.append(p)
        if not found:
            return None
        found.sort(key=lambda p: prefer.get(p.suffix.lower(), 99))
        return found[0]

    def save_transcript(self, tr: Transcript) -> Path:
        path = self.transcript_dir / f"{tr.bvid}.json"
        data = tr.model_dump(mode="json")
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        # srt + txt
        txt_path = self.transcript_dir / f"{tr.bvid}.txt"
        txt_path.write_text(tr.full_text, encoding="utf-8")
        if tr.segments:
            srt_path = self.transcript_dir / f"{tr.bvid}.srt"
            srt_path.write_text(self._to_srt(tr), encoding="utf-8")
        return path

    @staticmethod
    def _to_srt(tr: Transcript) -> str:
        def fmt(t: float) -> str:
            h = int(t // 3600)
            m = int((t % 3600) // 60)
            s = int(t % 60)
            ms = int((t - int(t)) * 1000)
            return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

        lines = []
        for i, seg in enumerate(tr.segments, 1):
            lines.append(str(i))
            lines.append(f"{fmt(seg.start)} --> {fmt(seg.end)}")
            lines.append(seg.text)
            lines.append("")
        return "\n".join(lines)

    def fetch_audio_only(self, bvid: str) -> Path:
        bvid = parse_bvid(bvid) or bvid
        result = fetch_audio(self.config, bvid, self.audio_dir)
        self.warehouse.update_paths(bvid, audio=str(result.path))
        meta = self.warehouse.get(bvid)
        if meta:
            meta.status = VideoStatus.AUDIO_READY
            meta.extra = {**(meta.extra or {}), "downloader": result.downloader}
            self.warehouse.add(meta)
        return result.path

    def transcribe(
        self,
        bvid: str,
        *,
        local_path: Optional[str] = None,
        engine: Optional[str] = None,
        model: Optional[str] = None,
        skip_subtitle: bool = False,
    ) -> Transcript:
        bvid = parse_bvid(bvid) or bvid
        tc = self.config.transcribe
        engine = engine or tc.engine
        model = model or tc.model

        # 确保仓库有条目
        meta = self.warehouse.get(bvid)
        if not meta:
            try:
                meta = self.client.get_video(bvid)
                self.warehouse.add(meta)
            except Exception:
                from bilinote.models import VideoMeta

                meta = VideoMeta(bvid=bvid, title=bvid)
                self.warehouse.add(meta)

        # 1) 官方字幕
        if tc.prefer_subtitle and not skip_subtitle and engine != "subtitle_only":
            try:
                sub = self.client.get_subtitles(bvid)
            except Exception:
                sub = None
            if sub and sub.full_text.strip():
                sub.bvid = bvid
                path = self.save_transcript(sub)
                self.warehouse.set_transcript(bvid, str(path))
                return sub

        if engine == "subtitle_only":
            raise RuntimeError("无可用官方字幕，且 engine=subtitle_only")

        # 2) 解析媒体
        media_path: Optional[Path] = None
        downloader = "local"
        if local_path:
            media_path = Path(local_path)
            if not media_path.is_file():
                raise FileNotFoundError(local_path)
            self.warehouse.update_paths(
                bvid,
                video=str(media_path)
                if media_path.suffix.lower() in {".mp4", ".mkv", ".flv"}
                else None,
                audio=str(media_path),
            )
        else:
            meta = self.warehouse.get(bvid)
            if meta and meta.local_audio_path and Path(meta.local_audio_path).is_file():
                media_path = Path(meta.local_audio_path)
            elif meta and meta.local_video_path and Path(meta.local_video_path).is_file():
                media_path = Path(meta.local_video_path)
            else:
                # 自动发现缓存：data/audio/{bvid}.*
                media_path = self._discover_cached_media(bvid)
                if media_path:
                    self.warehouse.update_paths(bvid, audio=str(media_path))
            if media_path is None:
                if tc.allow_download:
                    result = fetch_audio(self.config, bvid, self.audio_dir)
                    media_path = result.path
                    downloader = result.downloader
                    self.warehouse.update_paths(bvid, audio=str(media_path))
                else:
                    raise RuntimeError("无本地音视频且 allow_download=false")

        assert media_path is not None

        # 3) 规范化
        wav_path = self.audio_dir / f"{bvid}.wav"
        if media_path.suffix.lower() == ".wav" and media_path.stat().st_size > 0:
            # 仍可再规范化
            try:
                to_wav_16k_mono(media_path, wav_path)
                audio_for_asr = wav_path
            except Exception:
                audio_for_asr = media_path
        else:
            audio_for_asr = to_wav_16k_mono(media_path, wav_path)

        # 4) ASR
        resolved = resolve_engine(engine)
        tr = get_transcriber(resolved).transcribe(
            audio_for_asr, language=tc.language, model=model
        )
        tr.bvid = bvid
        tr.downloader = downloader
        tr.created_at = utcnow()
        path = self.save_transcript(tr)
        self.warehouse.set_transcript(bvid, str(path))

        if not tc.keep_audio:
            for p in (wav_path, media_path):
                try:
                    if p.exists() and self.audio_dir in p.resolve().parents:
                        p.unlink()
                except Exception:
                    pass
        return tr

    def doctor(self) -> dict:
        from bilinote.config import write_netscape_cookies

        info = {
            "ffmpeg": has_ffmpeg(),
            "yt_dlp": False,
            "bbdown": bool(shutil_which_bbdown()),
            "asr_engines": list_available_engines(),
            "logged_in": self.config.bilibili.is_logged_in(),
            "cookies_file": None,
            "audio_dir_writable": False,
        }
        try:
            import yt_dlp  # noqa: F401

            info["yt_dlp"] = True
            try:
                info["yt_dlp_version"] = yt_dlp.version.__version__
            except Exception:
                info["yt_dlp_version"] = "unknown"
        except ImportError:
            pass
        cp = write_netscape_cookies(self.config)
        info["cookies_file"] = str(cp) if cp else None
        try:
            self.audio_dir.mkdir(parents=True, exist_ok=True)
            test = self.audio_dir / ".write_test"
            test.write_text("ok", encoding="utf-8")
            test.unlink()
            info["audio_dir_writable"] = True
        except Exception:
            info["audio_dir_writable"] = False
        return info


def shutil_which_bbdown() -> bool:
    import shutil

    return bool(shutil.which("BBDown") or shutil.which("bbdown"))
