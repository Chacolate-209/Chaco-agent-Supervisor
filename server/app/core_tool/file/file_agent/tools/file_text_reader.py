from __future__ import annotations

import importlib.util
import logging
import os
import site
import subprocess
import sys
import tempfile
import threading
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)


TEXT_SUFFIXES = {
    ".txt",
    ".md",
    ".log",
    ".py",
    ".js",
    ".ts",
    ".java",
    ".json",
    ".yaml",
    ".yml",
    ".html",
    ".css",
    ".sql",
    ".csv",
    ".xml",
    ".ini",
    ".cfg",
    ".sh",
    ".bat",
    ".svg",
}

WORD_XML_SUFFIXES = {".docx", ".docm", ".dotx", ".dotm"}
EXCEL_XML_SUFFIXES = {".xlsx", ".xlsm", ".xltx", ".xltm"}
POWERPOINT_XML_SUFFIXES = {".pptx", ".pptm", ".ppsx", ".ppsm", ".potx", ".potm"}
WORD_COM_SUFFIXES = {".doc", ".rtf"}
EXCEL_COM_SUFFIXES = {".xls"}
POWERPOINT_COM_SUFFIXES = {".ppt"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"}

_OCR_READER_CACHE: dict[tuple[str, str], object] = {}
_OCR_READER_LOCK = threading.Lock()
_OCR_INSTALL_LOCK = threading.Lock()
_PDF_NATIVE_TEXT_THRESHOLD = 80
_IMAGE_OCR_TEXT_THRESHOLD = 30
_EASYOCR_REQUIREMENT = "easyocr==1.7.2"
_OCR_INSTALL_TIMEOUT_SECONDS = 900


def _clamp_text(text: str, max_chars: int) -> str:
    if max_chars <= 0:
        return ""
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + "\n...[truncated]"


def _compact_lines(text: str) -> List[str]:
    out: List[str] = []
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


def _module_exists(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except Exception:
        return False


def _dense_text_length(text: str) -> int:
    return len("".join(str(text or "").split()))


def _ocr_enabled() -> bool:
    return str(os.getenv("CHACO_DISABLE_FILE_OCR", "")).strip().lower() not in {"1", "true", "yes"}


def _on_demand_ocr_download_enabled() -> bool:
    return str(os.getenv("CHACO_DISABLE_ON_DEMAND_OCR_DOWNLOAD", "")).strip().lower() not in {
        "1",
        "true",
        "yes",
    }


def _activate_user_site_packages() -> None:
    """Make packages installed by the on-demand OCR flow visible immediately."""
    try:
        user_site = Path(site.getusersitepackages())
    except Exception:
        return
    if not user_site.exists():
        return
    try:
        site.addsitedir(str(user_site))
    except Exception:
        if str(user_site) not in sys.path:
            sys.path.insert(0, str(user_site))


def _ensure_easyocr_available() -> bool:
    _activate_user_site_packages()
    if _module_exists("easyocr"):
        return True
    if not _on_demand_ocr_download_enabled():
        logger.info("EasyOCR is unavailable and on-demand OCR downloads are disabled")
        return False

    with _OCR_INSTALL_LOCK:
        _activate_user_site_packages()
        if _module_exists("easyocr"):
            return True

        logger.info("EasyOCR is unavailable; downloading the optional OCR component")
        try:
            pip_probe = subprocess.run(
                [sys.executable, "-m", "pip", "--version"],
                capture_output=True,
                check=False,
                text=True,
                timeout=60,
            )
            if pip_probe.returncode != 0:
                ensure_pip = subprocess.run(
                    [sys.executable, "-m", "ensurepip", "--upgrade"],
                    capture_output=True,
                    check=False,
                    text=True,
                    timeout=120,
                )
                if ensure_pip.returncode != 0:
                    logger.warning("Unable to bootstrap pip for optional OCR: %s", ensure_pip.stderr.strip())
                    return False

            install = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pip",
                    "install",
                    "--disable-pip-version-check",
                    "--no-input",
                    "--user",
                    _EASYOCR_REQUIREMENT,
                ],
                capture_output=True,
                check=False,
                text=True,
                timeout=_OCR_INSTALL_TIMEOUT_SECONDS,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            logger.warning("Optional OCR download failed: %s", exc)
            return False

        if install.returncode != 0:
            detail = (install.stderr or install.stdout or "unknown pip error").strip()
            logger.warning("Optional OCR download failed: %s", detail)
            return False

        _activate_user_site_packages()
        if not _module_exists("easyocr"):
            logger.warning("Optional OCR download completed but EasyOCR is still unavailable")
            return False
        logger.info("Optional OCR component is ready")
        return True


def _vision_enabled() -> bool:
    return str(os.getenv("CHACO_DISABLE_FILE_VISION", "")).strip().lower() not in {"1", "true", "yes"}


def _decode_text_bytes(raw: bytes) -> str:
    for encoding in ("utf-8", "utf-8-sig", "gb18030", "gbk"):
        try:
            return raw.decode(encoding)
        except Exception:
            continue
    return raw.decode("utf-8", errors="ignore")


def _read_text_file(path: Path, *, max_bytes: int, max_chars: int) -> str:
    with path.open("rb") as handle:
        raw = handle.read(max(0, int(max_bytes)))
    text = _decode_text_bytes(raw).replace("\r\n", "\n").strip()
    return _clamp_text(text, max_chars)


def _pdf_page_limit(max_chars: int) -> int:
    if max_chars <= 0:
        return 4
    return max(4, min(24, max(1, int(max_chars) // 2500)))


def _read_pdf_text_pymupdf(path: Path, *, max_chars: int, page_limit: int) -> str:
    try:
        import fitz  # type: ignore
    except Exception:
        return ""

    chunks: List[str] = []
    try:
        doc = fitz.open(path)
    except Exception:
        return ""

    try:
        for page_idx, page in enumerate(doc):
            if page_idx >= page_limit:
                break
            piece = str(page.get_text("text") or "").strip()
            if not piece:
                continue
            chunks.append(piece)
            if _dense_text_length("\n".join(chunks)) >= max_chars * 2:
                break
    except Exception:
        return ""
    finally:
        try:
            doc.close()
        except Exception:
            pass

    return _clamp_text("\n\n".join(chunks).strip(), max_chars)


def _read_pdf_text_pypdf(path: Path, *, max_chars: int, page_limit: int) -> str:
    try:
        from pypdf import PdfReader  # type: ignore
    except Exception:
        return ""

    chunks: List[str] = []
    try:
        reader = PdfReader(str(path))
        for page_idx, page in enumerate(reader.pages):
            if page_idx >= page_limit:
                break
            piece = str(page.extract_text() or "").strip()
            if not piece:
                continue
            chunks.append(piece)
            if _dense_text_length("\n".join(chunks)) >= max_chars * 2:
                break
    except Exception:
        return ""

    return _clamp_text("\n\n".join(chunks).strip(), max_chars)


def _read_pdf_text(path: Path, *, max_chars: int) -> str:
    page_limit = _pdf_page_limit(max_chars)
    text = _read_pdf_text_pymupdf(path, max_chars=max_chars, page_limit=page_limit)
    if text:
        return text
    return _read_pdf_text_pypdf(path, max_chars=max_chars, page_limit=page_limit)


def _read_docx_text(path: Path, *, max_chars: int) -> str:
    try:
        with zipfile.ZipFile(path) as archive:
            if "word/document.xml" not in archive.namelist():
                return ""
            xml_text = archive.read("word/document.xml")
    except Exception:
        return ""

    try:
        root = ET.fromstring(xml_text)
    except Exception:
        return ""

    paragraphs: List[str] = []
    for node in root.iter():
        if not str(node.tag).endswith("}p"):
            continue
        parts: List[str] = []
        for leaf in node.iter():
            if str(leaf.tag).endswith("}t") and leaf.text:
                parts.append(str(leaf.text))
        text = "".join(parts).strip()
        if text:
            paragraphs.append(text)
        if len("\n".join(paragraphs)) >= max_chars * 2:
            break

    if not paragraphs:
        return ""
    return _clamp_text("\n".join(paragraphs), max_chars)


def _read_doc_text_via_word(path: Path, *, max_chars: int) -> str:
    try:
        import pythoncom  # type: ignore
        import win32com.client  # type: ignore
    except Exception:
        return ""

    app = None
    document = None
    initialized = False
    try:
        pythoncom.CoInitialize()
        initialized = True
        app = win32com.client.DispatchEx("Word.Application")
        app.Visible = False
        try:
            app.DisplayAlerts = 0
        except Exception:
            pass

        document = app.Documents.Open(
            str(path),
            ConfirmConversions=False,
            ReadOnly=True,
            AddToRecentFiles=False,
            Revert=False,
            Visible=False,
            OpenAndRepair=True,
        )
        text = str(document.Content.Text or "").replace("\r", "\n").strip()
        return _clamp_text(text, max_chars)
    except Exception:
        return ""
    finally:
        if document is not None:
            try:
                document.Close(False)
            except Exception:
                pass
        if app is not None:
            try:
                app.Quit()
            except Exception:
                pass
        if initialized:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass


def _normalize_excel_rows(values: object) -> List[List[str]]:
    if values is None:
        return []
    if not isinstance(values, (list, tuple)):
        return [[str(values).strip()]]

    rows: List[object]
    if values and isinstance(values[0], (list, tuple)):
        rows = list(values)
    else:
        rows = [values]

    out: List[List[str]] = []
    for row in rows:
        cells = row if isinstance(row, (list, tuple)) else [row]
        rendered = [str(cell).strip() for cell in cells if str(cell or "").strip()]
        if rendered:
            out.append(rendered)
    return out


def _read_xls_text_via_excel(path: Path, *, max_chars: int) -> str:
    try:
        import pythoncom  # type: ignore
        import win32com.client  # type: ignore
    except Exception:
        return ""

    app = None
    workbook = None
    initialized = False
    try:
        pythoncom.CoInitialize()
        initialized = True
        app = win32com.client.DispatchEx("Excel.Application")
        app.Visible = False
        app.DisplayAlerts = False

        workbook = app.Workbooks.Open(
            str(path),
            ReadOnly=True,
            AddToMru=False,
            Notify=False,
        )
        lines: List[str] = []
        sheet_count = int(getattr(workbook.Worksheets, "Count", 0) or 0)
        for sheet_index in range(1, min(sheet_count, 5) + 1):
            try:
                sheet = workbook.Worksheets(sheet_index)
                rows = _normalize_excel_rows(sheet.UsedRange.Value)
            except Exception:
                continue
            if not rows:
                continue

            lines.append(f"[{sheet.Name}]")
            for row in rows[:80]:
                lines.append("\t".join(row))
            lines.append("")
            if len("\n".join(lines)) >= max_chars * 2:
                break

        return _clamp_text("\n".join(lines).strip(), max_chars)
    except Exception:
        return ""
    finally:
        if workbook is not None:
            try:
                workbook.Close(False)
            except Exception:
                pass
        if app is not None:
            try:
                app.Quit()
            except Exception:
                pass
        if initialized:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass


def _read_ppt_text_via_powerpoint(path: Path, *, max_chars: int) -> str:
    try:
        import pythoncom  # type: ignore
        import win32com.client  # type: ignore
    except Exception:
        return ""

    app = None
    presentation = None
    initialized = False
    try:
        pythoncom.CoInitialize()
        initialized = True
        app = win32com.client.DispatchEx("PowerPoint.Application")
        try:
            app.DisplayAlerts = 0
        except Exception:
            pass

        presentation = app.Presentations.Open(
            str(path),
            ReadOnly=True,
            Untitled=False,
            WithWindow=False,
        )
        lines: List[str] = []
        slide_count = int(getattr(presentation.Slides, "Count", 0) or 0)
        for slide_index in range(1, min(slide_count, 15) + 1):
            try:
                slide = presentation.Slides.Item(slide_index)
            except Exception:
                continue

            slide_text: List[str] = []
            shape_count = int(getattr(slide.Shapes, "Count", 0) or 0)
            for shape_index in range(1, shape_count + 1):
                try:
                    shape = slide.Shapes.Item(shape_index)
                    if not bool(getattr(shape, "HasTextFrame", False)):
                        continue
                    text_frame = getattr(shape, "TextFrame", None)
                    if text_frame is None or not bool(getattr(text_frame, "HasText", False)):
                        continue
                    value = str(text_frame.TextRange.Text or "").strip()
                except Exception:
                    continue
                if value:
                    slide_text.append(value)

            merged = " ".join(slide_text).strip()
            if merged:
                lines.append(merged)
            if len("\n".join(lines)) >= max_chars * 2:
                break

        return _clamp_text("\n".join(lines).strip(), max_chars)
    except Exception:
        return ""
    finally:
        if presentation is not None:
            try:
                presentation.Close()
            except Exception:
                pass
        if app is not None:
            try:
                app.Quit()
            except Exception:
                pass
        if initialized:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass


def _load_xlsx_shared_strings(archive: zipfile.ZipFile) -> List[str]:
    if "xl/sharedStrings.xml" not in archive.namelist():
        return []
    try:
        root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
    except Exception:
        return []

    values: List[str] = []
    for node in root.iter():
        if not str(node.tag).endswith("}si"):
            continue
        chunks: List[str] = []
        for leaf in node.iter():
            if str(leaf.tag).endswith("}t") and leaf.text:
                chunks.append(str(leaf.text))
        values.append("".join(chunks))
    return values


def _read_xlsx_text(path: Path, *, max_chars: int) -> str:
    try:
        archive = zipfile.ZipFile(path)
    except Exception:
        return ""

    with archive:
        shared_strings = _load_xlsx_shared_strings(archive)
        sheet_files = sorted(
            name
            for name in archive.namelist()
            if name.startswith("xl/worksheets/sheet") and name.endswith(".xml")
        )
        if not sheet_files:
            return ""

        lines: List[str] = []
        for sheet_name in sheet_files[:5]:
            try:
                root = ET.fromstring(archive.read(sheet_name))
            except Exception:
                continue

            sheet_rows: List[str] = []
            for row in root.iter():
                if not str(row.tag).endswith("}row"):
                    continue
                values: List[str] = []
                for cell in row:
                    if not str(getattr(cell, "tag", "")).endswith("}c"):
                        continue
                    cell_type = str(cell.attrib.get("t") or "")
                    value_text = ""
                    inline_text = ""
                    for leaf in cell.iter():
                        tag = str(getattr(leaf, "tag", ""))
                        if tag.endswith("}v") and leaf.text is not None:
                            value_text = str(leaf.text).strip()
                        elif tag.endswith("}t") and leaf.text is not None:
                            inline_text += str(leaf.text)
                    if cell_type == "s" and value_text.isdigit():
                        idx = int(value_text)
                        if 0 <= idx < len(shared_strings):
                            values.append(shared_strings[idx].strip())
                            continue
                    candidate = inline_text.strip() or value_text.strip()
                    if candidate:
                        values.append(candidate)
                if values:
                    sheet_rows.append("\t".join(values))
                if len(sheet_rows) >= 80:
                    break

            if sheet_rows:
                lines.append(f"[{Path(sheet_name).stem}]")
                lines.extend(sheet_rows)
                lines.append("")

            if len("\n".join(lines)) >= max_chars * 2:
                break

    return _clamp_text("\n".join(lines).strip(), max_chars)


def _read_pptx_text(path: Path, *, max_chars: int) -> str:
    try:
        with zipfile.ZipFile(path) as archive:
            slide_files = sorted(
                name
                for name in archive.namelist()
                if name.startswith("ppt/slides/slide") and name.endswith(".xml")
            )
            if not slide_files:
                return ""
            lines: List[str] = []
            for slide_name in slide_files[:15]:
                try:
                    root = ET.fromstring(archive.read(slide_name))
                except Exception:
                    continue
                slide_text: List[str] = []
                for node in root.iter():
                    if str(node.tag).endswith("}t") and node.text:
                        value = str(node.text).strip()
                        if value:
                            slide_text.append(value)
                merged = " ".join(slide_text).strip()
                if merged:
                    lines.append(merged)
                if len("\n".join(lines)) >= max_chars * 2:
                    break
    except Exception:
        return ""

    return _clamp_text("\n".join(lines).strip(), max_chars)


def _get_cached_ocr_reader(lang: str):
    key = ("easyocr", lang)
    with _OCR_READER_LOCK:
        if key in _OCR_READER_CACHE:
            return _OCR_READER_CACHE[key]

        if not _ensure_easyocr_available():
            raise RuntimeError("EasyOCR is unavailable")
        import easyocr  # type: ignore

        languages = ["en"] if lang == "en" else ["ch_sim", "en"]
        reader = easyocr.Reader(languages, gpu=False)

        _OCR_READER_CACHE[key] = reader
        return reader


def _ocr_image_paths_with_easyocr(image_paths: Sequence[Path], *, max_chars: int, lang: str) -> str:
    reader = _get_cached_ocr_reader(lang)
    blocks: List[str] = []

    for image_path in image_paths:
        try:
            lines = reader.readtext(str(image_path), detail=0, paragraph=True)
        except Exception:
            continue
        text = "\n".join(str(line).strip() for line in lines if str(line or "").strip()).strip()
        if text:
            blocks.append(text)
        if _dense_text_length("\n\n".join(blocks)) >= max_chars * 2:
            break

    return _clamp_text("\n\n".join(blocks).strip(), max_chars)


def _read_image_text_via_ocr(path: Path, *, max_chars: int, lang: str = "ch") -> str:
    if not _ocr_enabled():
        return ""

    try:
        if _ensure_easyocr_available():
            return _ocr_image_paths_with_easyocr([path], max_chars=max_chars, lang=lang)
    except Exception as exc:
        logger.info("Image OCR skipped for %s: %s", path, exc)
    return ""


def _render_pdf_pages_for_ocr(path: Path, *, max_chars: int) -> List[Path]:
    try:
        import fitz  # type: ignore
    except Exception:
        return []

    page_limit = _pdf_page_limit(max_chars)
    temp_dir = Path(tempfile.mkdtemp(prefix="file_text_reader_pdf_ocr_"))
    image_paths: List[Path] = []

    try:
        doc = fitz.open(path)
    except Exception:
        return []

    try:
        matrix = fitz.Matrix(2, 2)
        for page_idx, page in enumerate(doc):
            if page_idx >= page_limit:
                break
            output_path = temp_dir / f"page_{page_idx + 1:04d}.png"
            try:
                pix = page.get_pixmap(matrix=matrix, alpha=False)
                pix.save(str(output_path))
            except Exception:
                continue
            image_paths.append(output_path)
    finally:
        try:
            doc.close()
        except Exception:
            pass

    return image_paths


def _cleanup_temp_paths(paths: Sequence[Path]) -> None:
    parent_dirs = {path.parent for path in paths}
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except Exception:
            pass
    for folder in parent_dirs:
        try:
            folder.rmdir()
        except Exception:
            pass


def _read_pdf_text_via_ocr(path: Path, *, max_chars: int, lang: str = "ch") -> str:
    if not _ocr_enabled():
        return ""

    image_paths = _render_pdf_pages_for_ocr(path, max_chars=max_chars)
    if not image_paths:
        return ""

    try:
        if _ensure_easyocr_available():
            return _ocr_image_paths_with_easyocr(image_paths, max_chars=max_chars, lang=lang)
        return ""
    except Exception as exc:
        logger.info("PDF OCR skipped for %s: %s", path, exc)
        return ""
    finally:
        _cleanup_temp_paths(image_paths)


def _looks_like_vision_error(text: str) -> bool:
    normalized = str(text or "").strip()
    if not normalized:
        return True
    error_prefixes = (
        "image conversion failed",
        "vision llm api key",
        "vision model",
        "llm service",
        "图片转换失败",
        "视觉llm api密钥",
        "视觉模型对话失败",
        "llm服务调用失败",
    )
    lowered = normalized.lower()
    return any(lowered.startswith(prefix.lower()) for prefix in error_prefixes)


def _read_image_text_via_vision(path: Path, *, max_chars: int) -> str:
    if not _vision_enabled():
        return ""

    try:
        from server.app.core_tool.core.chat_llm import Chat_vision
    except Exception:
        return ""

    limit = max(120, min(int(max_chars or 0), 1200))
    prompt = "You extract searchable plain text from user images. Return plain text only."
    message = (
        "Read this image as reference material. Extract visible text first, "
        "then add a short factual description of the topic if useful. "
        f"Plain text only, keep it under {limit} characters."
    )
    try:
        text = str(Chat_vision(str(path), message, prompt=prompt) or "").strip()
    except Exception:
        return ""
    if _looks_like_vision_error(text):
        return ""
    return _clamp_text(text, max_chars)


def read_file_text(
    file_path: Optional[Path],
    *,
    max_chars: int = 3200,
    max_bytes: int = 2_000_000,
) -> Tuple[str, str]:
    if file_path is None:
        return "", "missing_file"
    if not file_path.exists() or not file_path.is_file():
        return "", "missing_file"

    suffix = file_path.suffix.lower()
    try:
        if suffix in TEXT_SUFFIXES:
            text = _read_text_file(file_path, max_bytes=max_bytes, max_chars=max_chars)
            return text, "file:text" if text else "missing_text"
        if suffix == ".pdf":
            text = _read_pdf_text(file_path, max_chars=max_chars)
            if _dense_text_length(text) >= _PDF_NATIVE_TEXT_THRESHOLD:
                return text, "file:pdf"
            ocr_text = _read_pdf_text_via_ocr(file_path, max_chars=max_chars)
            if ocr_text:
                return ocr_text, "file:pdf_ocr"
            return text, "file:pdf" if text else "missing_text"
        if suffix in WORD_COM_SUFFIXES:
            text = _read_doc_text_via_word(file_path, max_chars=max_chars)
            return text, "file:doc" if text else "missing_text"
        if suffix in WORD_XML_SUFFIXES:
            text = _read_docx_text(file_path, max_chars=max_chars)
            return text, "file:docx" if text else "missing_text"
        if suffix in EXCEL_COM_SUFFIXES:
            text = _read_xls_text_via_excel(file_path, max_chars=max_chars)
            return text, "file:xls" if text else "missing_text"
        if suffix in EXCEL_XML_SUFFIXES:
            text = _read_xlsx_text(file_path, max_chars=max_chars)
            return text, "file:xlsx" if text else "missing_text"
        if suffix in POWERPOINT_COM_SUFFIXES:
            text = _read_ppt_text_via_powerpoint(file_path, max_chars=max_chars)
            return text, "file:ppt" if text else "missing_text"
        if suffix in POWERPOINT_XML_SUFFIXES:
            text = _read_pptx_text(file_path, max_chars=max_chars)
            return text, "file:pptx" if text else "missing_text"
        if suffix in IMAGE_SUFFIXES:
            ocr_text = _read_image_text_via_ocr(file_path, max_chars=max_chars)
            vision_text = ""
            if _dense_text_length(ocr_text) < _IMAGE_OCR_TEXT_THRESHOLD:
                vision_text = _read_image_text_via_vision(file_path, max_chars=max_chars)
            if _dense_text_length(vision_text) > _dense_text_length(ocr_text):
                return vision_text, "file:image_vision"
            if ocr_text:
                return ocr_text, "file:image_ocr"
            if vision_text:
                return vision_text, "file:image_vision"
            return "", "missing_text"
    except Exception as exc:
        logger.warning("Read file failed %s: %s", str(file_path), exc)
        return "", "read_error"

    return "", "unsupported_type"


__all__ = [
    "read_file_text",
]
