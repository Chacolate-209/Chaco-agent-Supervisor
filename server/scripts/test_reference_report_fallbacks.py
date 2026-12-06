from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.file.file_agent.tools import file_text_reader as reference_report


def _write_bytes(path: Path, content: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="reference_report_test_") as temp_dir:
        root = Path(temp_dir)

        image_path = _write_bytes(root / "sample.png", b"fake image bytes")
        with patch.object(reference_report, "_read_image_text_via_ocr", return_value=""), patch.object(
            reference_report,
            "_read_image_text_via_vision",
            return_value="meeting whiteboard agenda action items",
        ):
            text, source = reference_report.read_file_text(image_path, max_chars=200)
            assert source == "file:image_vision", (source, text)
            assert "meeting whiteboard" in text, text

        image_path_2 = _write_bytes(root / "ocr-first.jpg", b"fake image bytes")
        with patch.object(
            reference_report,
            "_read_image_text_via_ocr",
            return_value="shopping list milk bread vegetables",
        ), patch.object(
            reference_report,
            "_read_image_text_via_vision",
            return_value="short",
        ):
            text, source = reference_report.read_file_text(image_path_2, max_chars=200)
            assert source == "file:image_ocr", (source, text)
            assert "shopping list" in text, text

        pdf_path = _write_bytes(root / "scan.pdf", b"%PDF-1.4 fake")
        with patch.object(reference_report, "_read_pdf_text", return_value=""), patch.object(
            reference_report,
            "_read_pdf_text_via_ocr",
            return_value="scanned receipt amount 28.5 paid by card",
        ):
            text, source = reference_report.read_file_text(pdf_path, max_chars=200)
            assert source == "file:pdf_ocr", (source, text)
            assert "scanned receipt" in text, text

    print("reference report fallback tests passed")


if __name__ == "__main__":
    main()
