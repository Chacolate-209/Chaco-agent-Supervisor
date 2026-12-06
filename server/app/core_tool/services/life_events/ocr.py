"""OCR + light text preprocessing for life image events."""

from __future__ import annotations

import re
from pathlib import Path

_MAX_CHARS = 6000


def preprocess_ocr_text(text: str, *, max_chars: int = _MAX_CHARS) -> str:
    raw = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines: list[str] = []
    for line in raw.split("\n"):
        cleaned = re.sub(r"[ \t]+", " ", line).strip()
        if not cleaned:
            if lines and lines[-1] != "":
                lines.append("")
            continue
        # Drop ultra-noisy single-symbol lines
        if len(cleaned) == 1 and not cleaned.isalnum():
            continue
        lines.append(cleaned)

    while lines and lines[0] == "":
        lines.pop(0)
    while lines and lines[-1] == "":
        lines.pop()

    # Collapse 3+ blank lines
    compact: list[str] = []
    blank_run = 0
    for line in lines:
        if line == "":
            blank_run += 1
            if blank_run <= 1:
                compact.append("")
            continue
        blank_run = 0
        compact.append(line)

    joined = "\n".join(compact).strip()
    # Mild full-width digit normalize
    trans = str.maketrans("０１２３４５６７８９￥", "0123456789¥")
    joined = joined.translate(trans)

    if max_chars > 0 and len(joined) > max_chars:
        joined = joined[: max_chars - 1].rstrip() + "…"
    return joined


def ocr_image_file(path: Path, *, max_chars: int = _MAX_CHARS) -> str:
    """Extract text from an image using existing file OCR helpers."""
    try:
        from server.app.core_tool.file.file_agent.tools.file_text_reader import (
            _read_image_text_via_ocr,
        )
    except Exception:
        return ""

    try:
        text = _read_image_text_via_ocr(Path(path), max_chars=max(max_chars * 2, 8000), lang="ch")
    except Exception:
        return ""
    return preprocess_ocr_text(text, max_chars=max_chars)


def event_body_text(item: dict) -> str:
    """Prefer explicit user text, then OCR body (timeline notes store both in text/ocr_text)."""
    if not isinstance(item, dict):
        return ""
    text = str(item.get("text") or "").strip()
    if text:
        return text
    return str(item.get("ocr_text") or "").strip()


def format_bounded_ocr_pack(items: list[dict]) -> str:
    """Serialize capture blocks (images + plain text notes) for day structure LLM."""
    chunks: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        item_id = str(item.get("id") or "").strip() or "unknown"
        kind = str(item.get("kind") or "").strip().lower()
        if kind == "planned" and str(item.get("schedule_status") or "planned") != "filled":
            continue
        media_path = str(item.get("media_path") or "").strip()
        file_name = str(item.get("filename") or media_path or "").strip()
        body = event_body_text(item)
        t0 = str(item.get("time_start") or "").strip()
        t1 = str(item.get("time_end") or "").strip()
        window = f"{t0}-{t1}" if (t0 or t1) else ""
        time_text = window or str(item.get("uploaded_at") or item.get("time") or "").strip()
        source = str(item.get("source") or "").strip()

        is_text_note = (not media_path) and (
            kind in {"text", "segment", "mixed", "note", "planned"}
            or str(source).startswith("mobile_")
            or bool(str(item.get("text") or "").strip())
        )
        # Image-first when media exists
        if media_path or (not is_text_note and file_name):
            if not body:
                body = "(no text recognized)"
            chunks.append(
                f'<<<IMAGE id="{item_id}" time="{time_text}" file="{file_name}">>>\n'
                f"{body}\n"
                f'<<<END_IMAGE id="{item_id}">>>'
            )
        else:
            if not body:
                body = "(empty note)"
            chunks.append(
                f'<<<NOTE id="{item_id}" time="{time_text}" source="{source}" kind="{kind or "text"}">>>\n'
                f"{body}\n"
                f'<<<END_NOTE id="{item_id}">>>'
            )
    return "\n\n".join(chunks)
