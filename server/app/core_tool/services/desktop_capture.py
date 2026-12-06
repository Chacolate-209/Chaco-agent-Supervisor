"""Small, non-persistent screenshot helpers for paired desktop panels."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path


MAX_CAPTURE_BYTES = 12 * 1024 * 1024
_TRANSLATION_PROMPT = """Translate the OCR text below into {target_language}. Detect its main language.
Preserve line breaks, numbers, names, URLs, code, and UI labels when practical.
Return only the translation, without explanations, markdown fences, labels, or the original text."""


def _temporary_png(content: bytes) -> Path:
    if not content:
        raise ValueError("截图为空")
    if len(content) > MAX_CAPTURE_BYTES:
        raise ValueError("截图超过 12 MB 限制")
    handle = tempfile.NamedTemporaryFile(prefix="chaco-panel-", suffix=".png", delete=False)
    try:
        handle.write(content)
        handle.close()
        return Path(handle.name)
    except Exception:
        handle.close()
        Path(handle.name).unlink(missing_ok=True)
        raise


def ask_capture(content: bytes, prompt: str = "") -> str:
    """Run a paired-panel image question using the host's vision configuration."""
    path = _temporary_png(content)
    try:
        from server.app.core_tool.core.chat_llm import Chat_vision

        question = str(prompt or "").strip() or "请用中文简要说明这张截图里有什么，并指出关键文字或信息。"
        answer = str(Chat_vision(str(path), question) or "").strip()
        if not answer:
            raise ValueError("视觉模型没有返回内容")
        if answer.startswith("视觉模型对话失败") or answer.startswith("图片转换失败"):
            raise ValueError(answer)
        return answer
    finally:
        path.unlink(missing_ok=True)


def _text_model_config() -> tuple[str, str, str]:
    base_url = (
        os.getenv("SYSTEM_LLM_BASE_URL")
        or os.getenv("TOOL_LLM_BASE_URL")
        or os.getenv("LLM_BASE_URL")
        or ""
    ).strip().rstrip("/")
    model = (
        os.getenv("SYSTEM_LLM_MODEL_NAME")
        or os.getenv("TOOL_LLM_MODEL_NAME")
        or os.getenv("LLM_MODEL_NAME")
        or ""
    ).strip()
    api_key = (
        os.getenv("SYSTEM_LLM_API_KEY")
        or os.getenv("TOOL_LLM_API_KEY")
        or os.getenv("LLM_API_KEY")
        or ""
    ).strip()
    if not base_url or not model or not api_key:
        raise ValueError("主系统普通文本模型未配置")
    return base_url, model, api_key


def translate_capture(content: bytes, *, target_language: str = "简体中文") -> dict[str, str]:
    """OCR a screenshot and translate via the host text model, never vision."""
    path = _temporary_png(content)
    try:
        from server.app.core_tool.services.life_events.ocr import ocr_image_file

        source = str(ocr_image_file(path) or "").strip()
        if not source:
            raise ValueError("未识别到可翻译文字")
        if len(source) > 20_000:
            raise ValueError("识别文字过长，请缩小截图范围")
        base_url, model, api_key = _text_model_config()
        from openai import OpenAI

        client = OpenAI(api_key=api_key, base_url=base_url)
        target = str(target_language or "简体中文").strip()[:40] or "简体中文"
        response = client.chat.completions.create(
            model=model,
            temperature=0.2,
            messages=[
                {"role": "system", "content": _TRANSLATION_PROMPT.format(target_language=target)},
                {"role": "user", "content": source},
            ],
        )
        translated = str(response.choices[0].message.content or "").strip()
        if not translated:
            raise ValueError("文本模型没有返回译文")
        return {"source": source, "translation": translated, "target_language": target}
    finally:
        path.unlink(missing_ok=True)
