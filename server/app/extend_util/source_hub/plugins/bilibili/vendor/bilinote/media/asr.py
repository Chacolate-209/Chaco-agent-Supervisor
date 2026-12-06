"""ASR providers：faster-whisper / openai-whisper / sensevoice."""

from __future__ import annotations

from pathlib import Path
from typing import Optional, Protocol

from bilinote.models import Transcript, TranscriptSegment, utcnow


class Transcriber(Protocol):
    name: str

    def transcribe(self, audio_path: Path, language: str = "zh", model: str = "base") -> Transcript:
        ...


def _segments_to_transcript(
    bvid: str,
    segments: list[TranscriptSegment],
    *,
    engine: str,
    model: str,
    language: str,
) -> Transcript:
    full = "\n".join(s.text for s in segments if s.text.strip())
    return Transcript(
        bvid=bvid,
        language=language,
        engine=engine,
        model=model,
        source="asr",
        full_text=full,
        segments=segments,
        created_at=utcnow(),
    )


def _cuda_runtime_ok() -> bool:
    """部分机器有残缺 CUDA（加载模型成功但 encode 缺 libcublas）."""
    import ctypes

    for name in ("libcublas.so.12", "libcublas.so.11", "libcublas.so"):
        try:
            ctypes.CDLL(name)
            return True
        except OSError:
            continue
    return False


class FasterWhisperASR:
    name = "faster-whisper"

    def __init__(self, device: str = "auto", compute_type: str = "auto"):
        self.device = device
        self.compute_type = compute_type

    def _iter_device_options(self) -> list[tuple[str, str]]:
        if self.device != "auto":
            ct = self.compute_type
            if ct == "auto":
                ct = "float16" if self.device == "cuda" else "int8"
            return [(self.device, ct)]
        opts: list[tuple[str, str]] = []
        # 残缺 CUDA 会在 encode 阶段缺 libcublas，直接跳过
        if _cuda_runtime_ok():
            opts.extend([("cuda", "float16"), ("cuda", "int8")])
        opts.extend([("cpu", "int8"), ("cpu", "default")])
        return opts

    def _run_once(
        self,
        audio_path: Path,
        language: str,
        model: str,
        device: str,
        compute_type: str,
        vad_filter: bool = False,
    ) -> tuple[list[TranscriptSegment], str]:
        from faster_whisper import WhisperModel

        wm = WhisperModel(model, device=device, compute_type=compute_type)
        segs_iter, info = wm.transcribe(
            str(audio_path),
            language=language or None,
            vad_filter=vad_filter,
            beam_size=3,
        )
        segments: list[TranscriptSegment] = []
        for s in segs_iter:
            text = (s.text or "").strip()
            if text:
                segments.append(
                    TranscriptSegment(start=float(s.start), end=float(s.end), text=text)
                )
        # VAD 有时会把人声误杀成空结果，自动关闭再跑一遍
        if not segments and vad_filter:
            segs_iter, info = wm.transcribe(
                str(audio_path),
                language=language or None,
                vad_filter=False,
                beam_size=3,
            )
            for s in segs_iter:
                text = (s.text or "").strip()
                if text:
                    segments.append(
                        TranscriptSegment(
                            start=float(s.start), end=float(s.end), text=text
                        )
                    )
        lang = getattr(info, "language", None) or language or "zh"
        return segments, lang

    def transcribe(self, audio_path: Path, language: str = "zh", model: str = "base") -> Transcript:
        try:
            import faster_whisper  # noqa: F401
        except ImportError as e:
            raise RuntimeError(
                "未安装 faster-whisper。请执行: pip install -r requirements-asr.txt"
            ) from e

        last_err: Exception | None = None
        used_device = "cpu"
        for device, compute_type in self._iter_device_options():
            try:
                segments, lang = self._run_once(
                    audio_path, language, model, device, compute_type
                )
                used_device = device
                bvid = audio_path.stem.split(".")[0]
                return _segments_to_transcript(
                    bvid,
                    segments,
                    engine=self.name,
                    model=f"{model}@{used_device}",
                    language=lang,
                )
            except Exception as e:
                last_err = e
                # 仅在 CUDA 相关失败时继续尝试下一档
                msg = str(e).lower()
                if device.startswith("cuda") and (
                    "cublas" in msg or "cuda" in msg or "cudnn" in msg
                ):
                    continue
                if device != "cpu":
                    continue
                raise
        raise RuntimeError(f"faster-whisper 转写失败: {last_err}")


class OpenAIWhisperASR:
    name = "openai-whisper"

    def transcribe(self, audio_path: Path, language: str = "zh", model: str = "base") -> Transcript:
        try:
            import whisper
        except ImportError as e:
            raise RuntimeError("未安装 openai-whisper: pip install openai-whisper") from e

        m = whisper.load_model(model)
        result = m.transcribe(str(audio_path), language=language or None)
        segments: list[TranscriptSegment] = []
        for s in result.get("segments") or []:
            text = (s.get("text") or "").strip()
            if text:
                segments.append(
                    TranscriptSegment(
                        start=float(s.get("start") or 0),
                        end=float(s.get("end") or 0),
                        text=text,
                    )
                )
        bvid = audio_path.stem.split(".")[0]
        return _segments_to_transcript(
            bvid,
            segments,
            engine=self.name,
            model=model,
            language=result.get("language") or language or "zh",
        )


class SenseVoiceASR:
    name = "sensevoice"

    def transcribe(self, audio_path: Path, language: str = "zh", model: str = "base") -> Transcript:
        try:
            from funasr import AutoModel
        except ImportError as e:
            raise RuntimeError(
                "未安装 SenseVoice/funasr。请执行: pip install -r requirements-asr-zh.txt"
            ) from e

        # SenseVoiceSmall 常用 id
        model_id = "iic/SenseVoiceSmall"
        am = AutoModel(model=model_id, disable_update=True)
        res = am.generate(input=str(audio_path), language=language or "zh")
        text = ""
        if isinstance(res, list) and res:
            item = res[0]
            if isinstance(item, dict):
                text = item.get("text") or item.get("preds") or str(item)
            else:
                text = str(item)
        else:
            text = str(res)
        # SenseVoice 常带情感标签，简单清理
        import re

        text = re.sub(r"<\|[^|]+\|>", "", text).strip()
        bvid = audio_path.stem.split(".")[0]
        segs = [TranscriptSegment(start=0.0, end=0.0, text=text)] if text else []
        return _segments_to_transcript(
            bvid, segs, engine=self.name, model=model_id, language=language or "zh"
        )


def get_transcriber(engine: str) -> Transcriber:
    engine = (engine or "faster-whisper").lower()
    if engine in ("faster-whisper", "faster_whisper", "fw"):
        return FasterWhisperASR()
    if engine in ("openai-whisper", "whisper", "openai_whisper"):
        return OpenAIWhisperASR()
    if engine in ("sensevoice", "funasr"):
        return SenseVoiceASR()
    raise RuntimeError(f"未知 ASR 引擎: {engine}")


def resolve_engine(configured: str) -> str:
    """auto → 优先 faster-whisper，若配置 sense 且已装则中文可切."""
    configured = (configured or "auto").lower()
    if configured != "auto":
        return configured
    # 探测 faster-whisper
    try:
        import faster_whisper  # noqa: F401

        return "faster-whisper"
    except ImportError:
        pass
    try:
        import whisper  # noqa: F401

        return "openai-whisper"
    except ImportError:
        pass
    try:
        import funasr  # noqa: F401

        return "sensevoice"
    except ImportError:
        pass
    raise RuntimeError(
        "未安装任何 ASR 引擎。请: pip install -r requirements-asr.txt"
    )


def list_available_engines() -> list[str]:
    found = []
    for name, mod in [
        ("faster-whisper", "faster_whisper"),
        ("openai-whisper", "whisper"),
        ("sensevoice", "funasr"),
    ]:
        try:
            __import__(mod)
            found.append(name)
        except ImportError:
            pass
    return found
