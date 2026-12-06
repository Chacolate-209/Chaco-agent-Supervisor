"""Local media helpers for the Worker floating panel.

The Worker owns screenshot processing.  It uses a configured vision/text API,
and only asks the master to perform its higher-quality OCR when that paired
service is reachable.
"""

from __future__ import annotations

import base64
import os
from io import BytesIO
from typing import Any


class PanelMediaError(ValueError):
    """A user-facing media operation error."""


def _value(profile: dict[str, Any] | None, key: str, *env_names: str) -> str:
    if isinstance(profile, dict):
        value = str(profile.get(key) or "").strip()
        if value:
            return value
    for name in env_names:
        value = str(os.getenv(name) or "").strip()
        if value:
            return value
    return ""


def _openai_client(*, base_url: str, api_key: str):
    try:
        from openai import OpenAI
    except Exception as exc:  # pragma: no cover - dependency error is runtime specific
        raise PanelMediaError(f"Worker 未安装 OpenAI 客户端：{exc}") from exc
    return OpenAI(api_key=api_key, base_url=base_url.rstrip("/"))


def ask_image(content: bytes, prompt: str, *, profile: dict[str, Any] | None = None) -> str:
    """Send an image question from the Worker directly to its vision API."""
    vision = profile.get("vision") if isinstance(profile, dict) else None
    if not isinstance(vision, dict):
        vision = None
    base_url = _value(vision, "base_url", "CHACO_WORKER_VISION_BASE_URL", "VISION_LLM_BASE_URL")
    model = _value(vision, "model_name", "CHACO_WORKER_VISION_MODEL_NAME", "VISION_LLM_MODEL_NAME")
    api_key = _value(vision, "api_key", "CHACO_WORKER_VISION_API_KEY", "VISION_LLM_API_KEY")
    if not base_url or not model or not api_key:
        raise PanelMediaError("Worker 未配置视觉模型；请连接主系统或设置 CHACO_WORKER_VISION_* 配置")
    image_data = base64.b64encode(content).decode("ascii")
    question = str(prompt or "").strip() or "请用中文简要说明图片内容，并指出关键信息。"
    try:
        response = _openai_client(base_url=base_url, api_key=api_key).chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": "你是桌面截图助手，请准确、简洁地回答。"},
                {"role": "user", "content": [
                    {"type": "text", "text": question},
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{image_data}"}},
                ]},
            ],
        )
        answer = str(response.choices[0].message.content or "").strip()
    except Exception as exc:
        raise PanelMediaError(f"Worker 识图请求失败：{exc}") from exc
    if not answer:
        raise PanelMediaError("视觉模型没有返回内容")
    return answer


def local_ocr(content: bytes) -> tuple[str, str]:
    """Run the deliberately lightweight RapidOCR fallback on this Worker."""
    try:
        from PIL import Image
        from rapidocr_onnxruntime import RapidOCR
    except Exception as exc:
        raise PanelMediaError("本机 OCR 未安装；请安装 Worker 的 rapidocr-onnxruntime 依赖") from exc
    try:
        image = Image.open(BytesIO(content)).convert("RGB")
        result, _elapsed = RapidOCR()(image)
        lines = [str(row[1]).strip() for row in (result or []) if isinstance(row, (list, tuple)) and len(row) > 1 and str(row[1]).strip()]
    except Exception as exc:
        raise PanelMediaError(f"本机 OCR 识别失败：{exc}") from exc
    text = "\n".join(lines).strip()
    if not text:
        raise PanelMediaError("本机 OCR 未识别到文字")
    return text, "rapidocr"


def translate_text(text: str, target_language: str, *, profile: dict[str, Any] | None = None) -> str:
    """Translate Worker OCR output using the Worker session's text model."""
    base_url = _value(profile, "base_url", "CHACO_WORKER_LLM_BASE_URL", "SYSTEM_LLM_BASE_URL", "LLM_BASE_URL")
    model = _value(profile, "model_name", "CHACO_WORKER_LLM_MODEL_NAME", "SYSTEM_LLM_MODEL_NAME", "LLM_MODEL_NAME")
    api_key = _value(profile, "api_key", "CHACO_WORKER_LLM_API_KEY", "SYSTEM_LLM_API_KEY", "LLM_API_KEY")
    if not base_url or not model or not api_key:
        raise PanelMediaError("Worker 未配置文本模型，无法翻译本机 OCR 结果")
    target = str(target_language or "简体中文").strip()[:40] or "简体中文"
    try:
        response = _openai_client(base_url=base_url, api_key=api_key).chat.completions.create(
            model=model,
            temperature=0.2,
            messages=[
                {"role": "system", "content": f"将用户提供的 OCR 文本翻译成 {target}。保留换行、数字、链接、代码和专名；仅返回译文。"},
                {"role": "user", "content": text},
            ],
        )
        translated = str(response.choices[0].message.content or "").strip()
    except Exception as exc:
        raise PanelMediaError(f"Worker 翻译请求失败：{exc}") from exc
    if not translated:
        raise PanelMediaError("文本模型没有返回译文")
    return translated
