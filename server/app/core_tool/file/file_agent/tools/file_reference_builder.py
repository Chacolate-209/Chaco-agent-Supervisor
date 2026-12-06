from __future__ import annotations

from pathlib import Path
from typing import Optional, Tuple

from server.app.core_tool.file.file_agent.tools.file_text_reader import read_file_text


def _clamp_text(text: str, max_chars: int) -> str:
    if max_chars <= 0:
        return ""
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + "\n...[truncated]"


def _compact_lines(text: str) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in str(text or "").replace("\r\n", "\n").split("\n"):
        line = " ".join(raw.split()).strip()
        if len(line) < 6:
            continue
        if line in seen:
            continue
        seen.add(line)
        out.append(line)
    return out


def build_reference_report(
    *,
    file_name: str,
    file_path: Optional[Path],
    use_case: str,
    fallback_preview: str,
    fallback_summary: str,
    max_chars: int = 2200,
) -> Tuple[str, str]:
    read_limit = max(2000, min(12000, int(max_chars) * 3))
    text, source = read_file_text(file_path, max_chars=read_limit)
    final_source = source

    candidate_text = str(text or "").strip()
    if not candidate_text:
        candidate_text = str(fallback_preview or "").strip()
        final_source = "preview"
    if not candidate_text:
        candidate_text = str(fallback_summary or "").strip()
        final_source = "summary"
    if not candidate_text:
        candidate_text = "No usable text could be extracted from this file yet."
        final_source = "none"

    lines = _compact_lines(candidate_text)
    points = lines[:5]
    summary_line = " ".join(str(fallback_summary or "").replace("\r\n", "\n").split()).strip()
    if len(summary_line) > 160:
        summary_line = summary_line[:160] + "..."

    report_parts: list[str] = [
        f"File: {Path(str(file_name or '')).name or str(file_name or '')}",
        f"Use case: {str(use_case or '').strip() or 'not specified'}",
        f"Source: {final_source}",
    ]
    if summary_line:
        report_parts.append(f"Summary: {summary_line}")
    if points:
        report_parts.append("Key points:")
        for item in points:
            report_parts.append(f"- {item}")
    report_parts.append("Reference text:")
    report_parts.append(candidate_text)

    return _clamp_text("\n".join(report_parts).strip(), max_chars), final_source


__all__ = [
    "build_reference_report",
]
