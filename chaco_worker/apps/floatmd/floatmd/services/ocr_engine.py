"""OCR via system PaddleOCR only (no RapidOCR fallback)."""

from __future__ import annotations

import io
import os
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable


@dataclass
class OcrResult:
    text: str
    engine: str


@dataclass
class OcrError(Exception):
    code: str
    message: str

    def __str__(self) -> str:
        return f"{self.code}: {self.message}"


_lock = threading.Lock()
_paddle_ocr = None
_paddle_init_error: str | None = None


def _prep_paddle_runtime() -> None:
    # Mitigate OneDNN / PIR crashes on some CPU wheels (Paddle 3.x).
    os.environ.setdefault("FLAGS_use_mkldnn", "0")
    os.environ.setdefault("FLAGS_onednn", "0")
    os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
    try:
        import paddle

        paddle.set_device("cpu")
        try:
            paddle.set_flags({"FLAGS_use_mkldnn": False})
        except Exception:
            pass
    except Exception:
        pass


def paddle_available() -> bool:
    try:
        import paddle  # noqa: F401
        import paddleocr  # noqa: F401

        return True
    except Exception:
        return False


def rapid_available() -> bool:
    """Deprecated: RapidOCR is disabled; kept for call-site compatibility."""
    return False


def engine_status() -> str:
    return "paddle" if paddle_available() else "none"


def _get_paddle():
    global _paddle_ocr, _paddle_init_error
    with _lock:
        if _paddle_ocr is not None:
            return _paddle_ocr
        if _paddle_init_error:
            raise OcrError("init_failed", _paddle_init_error)
        _prep_paddle_runtime()
        try:
            from paddleocr import PaddleOCR

            # enable_mkldnn=False is required on Paddle 3.x CPU to avoid OneDNN PIR crashes.
            attempts = [
                {
                    "lang": "ch",
                    "use_doc_orientation_classify": False,
                    "use_doc_unwarping": False,
                    "use_textline_orientation": False,
                    "enable_mkldnn": False,
                },
                {
                    "lang": "ch",
                    "use_textline_orientation": False,
                    "enable_mkldnn": False,
                },
                {"lang": "ch", "enable_mkldnn": False},
                # Older paddleocr 2.x kwargs (may raise TypeError on 3.x — skipped).
                {"lang": "ch", "use_angle_cls": True, "use_gpu": False, "enable_mkldnn": False},
                {"lang": "ch"},
            ]
            last_exc: Exception | None = None
            for kwargs in attempts:
                try:
                    _paddle_ocr = PaddleOCR(**kwargs)
                    return _paddle_ocr
                except (TypeError, ValueError) as exc:
                    last_exc = exc
                    continue
            raise last_exc or RuntimeError("PaddleOCR init failed")
        except Exception as exc:  # noqa: BLE001
            _paddle_init_error = str(exc)
            raise OcrError("init_failed", str(exc)) from exc


def _extract_rec_texts(item) -> list[str]:
    """PaddleOCR 3.x OCRResult is dict-like; attribute .rec_texts may be None."""
    texts = None
    if hasattr(item, "get"):
        try:
            texts = item.get("rec_texts")
        except Exception:
            texts = None
    if not texts and isinstance(item, dict):
        texts = item.get("rec_texts") or item.get("texts")
    if not texts:
        attr = getattr(item, "rec_texts", None)
        if attr:
            texts = attr
    if not texts:
        return []
    if isinstance(texts, str):
        return [texts] if texts.strip() else []
    return [str(t) for t in texts if t]


def _lines_from_paddle(raw) -> list[str]:
    lines: list[str] = []
    if raw is None:
        return lines

    # New paddlex Result objects / list thereof
    if isinstance(raw, list) and raw:
        first = raw[0]
        # Classic PP-OCR: [[box, (text, score)], ...]
        if isinstance(first, list):
            for item in first:
                try:
                    text = item[1][0]
                except Exception:
                    continue
                if text:
                    lines.append(str(text))
            return lines
        # predict() → list[OCRResult]
        for item in raw:
            lines.extend(_extract_rec_texts(item))
        return lines

    if isinstance(raw, dict):
        for key in ("rec_texts", "texts", "text"):
            val = raw.get(key)
            if isinstance(val, list):
                return [str(t) for t in val if t]
            if isinstance(val, str) and val.strip():
                return [val]
        # nested {"res": {...}}
        nested = raw.get("res")
        if isinstance(nested, dict):
            return _lines_from_paddle(nested)
    return lines


def _recognize_paddle(png_bytes: bytes, progress: Callable[[str], None] | None) -> OcrResult:
    if progress:
        progress("加载 PaddleOCR…")
    ocr = _get_paddle()
    if progress:
        progress("Paddle 识别中…")

    import numpy as np
    from PIL import Image

    img = Image.open(io.BytesIO(png_bytes)).convert("RGB")
    arr = np.array(img)

    raw = None
    last_exc: Exception | None = None

    # Prefer file-path predict (more reliable with paddlex pipelines).
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as fh:
            img.save(fh, format="PNG")
            tmp_path = fh.name
        for method_name in ("predict", "ocr"):
            method = getattr(ocr, method_name, None)
            if method is None:
                continue
            try:
                if method_name == "ocr":
                    try:
                        raw = method(tmp_path, cls=True)
                    except TypeError:
                        raw = method(tmp_path)
                else:
                    raw = method(tmp_path)
                if raw is not None:
                    break
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                continue
    finally:
        if tmp_path:
            try:
                Path(tmp_path).unlink(missing_ok=True)
            except OSError:
                pass

    # Fallback: in-memory ndarray
    if raw is None:
        for method_name in ("predict", "ocr"):
            method = getattr(ocr, method_name, None)
            if method is None:
                continue
            try:
                if method_name == "ocr":
                    try:
                        raw = method(arr, cls=True)
                    except TypeError:
                        raw = method(arr)
                else:
                    raw = method(arr)
                if raw is not None:
                    break
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                continue

    if raw is None:
        raise OcrError("recognize_failed", str(last_exc) if last_exc else "Paddle 无输出")

    lines = _lines_from_paddle(raw)
    return OcrResult(text="\n".join(lines).strip(), engine="paddleocr")


def recognize_png(png_bytes: bytes, progress: Callable[[str], None] | None = None) -> OcrResult:
    if not png_bytes:
        raise OcrError("empty_image", "图片为空")

    if not paddle_available():
        raise OcrError(
            "engine_missing",
            "未安装 PaddleOCR。请安装系统已有的 paddlepaddle + paddleocr。",
        )

    try:
        return _recognize_paddle(png_bytes, progress)
    except OcrError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise OcrError("recognize_failed", f"PaddleOCR 识别失败：{exc}") from exc
