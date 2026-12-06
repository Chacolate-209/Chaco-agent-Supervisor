from __future__ import annotations

import io

import pytest
from PIL import Image, ImageDraw

from floatmd.services import ocr_engine


def _png_with_text() -> bytes:
    img = Image.new("RGB", (200, 60), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.text((10, 20), "Hello", fill=(0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_empty_image_rejected() -> None:
    with pytest.raises(ocr_engine.OcrError) as ei:
        ocr_engine.recognize_png(b"")
    assert ei.value.code == "empty_image"


def test_rapid_disabled() -> None:
    assert ocr_engine.rapid_available() is False
    status = ocr_engine.engine_status()
    assert "rapid" not in status


def test_recognize_with_paddle() -> None:
    png = _png_with_text()
    if not ocr_engine.paddle_available():
        with pytest.raises(ocr_engine.OcrError) as ei:
            ocr_engine.recognize_png(png)
        assert ei.value.code == "engine_missing"
        return
    result = ocr_engine.recognize_png(png)
    assert isinstance(result.text, str)
    assert result.engine == "paddleocr"
