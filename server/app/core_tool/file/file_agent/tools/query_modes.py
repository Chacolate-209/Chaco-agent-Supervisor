from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from server.app.core_tool.file.file_summary_manager import file_summary_manager
from server.app.core_tool.file.file_agent.tools.file_reference_builder import build_reference_report


def _looks_like_reference_content_query(text: str) -> bool:
    content_markers = (
        "参考内容",
        "参考文本",
        "引用内容",
        "正文",
        "内容",
        "摘要",
        "总结",
        "概述",
        "段落",
        "章节",
        "摘录",
        "提取要点",
        "读取",
    )
    return any(marker in text for marker in content_markers)


def _looks_like_file_lookup_query(text: str) -> bool:
    name_markers = (
        "文件名",
        "哪些文件",
        "哪个文件",
        "哪份文件",
        "文件列表",
        "查文件",
        "找文件",
        "定位文件",
        "文件路径",
        "文件位置",
    )
    if any(marker in text for marker in name_markers):
        return True

    lookup_actions = (
        "查找",
        "找",
        "定位",
        "列出",
        "有哪些",
        "哪个",
        "哪份",
        "打开",
        "下载",
        "查看",
        "展示",
        "给我看",
        "可打开",
        "可下载",
        "路径",
        "位置",
    )
    file_targets = (
        "文件",
        "文档",
        "报告",
        "pdf",
        "word",
        "doc",
        "docx",
        "ppt",
        "pptx",
        "excel",
        "xlsx",
        "csv",
        "txt",
        "md",
        "图片",
        "照片",
        "压缩包",
    )
    archive_scope = (
        "已有",
        "现有",
        "归档",
        "资料库",
        "本地",
        "之前保存",
        "历史",
    )
    lowered = text.lower()
    has_action = any(marker in text for marker in lookup_actions)
    has_file_target = any(marker in text for marker in file_targets) or bool(
        re.search(r"\b(pdf|docx?|pptx?|xlsx?|csv|txt|md|png|jpe?g|zip)\b", lowered)
    )
    has_archive_scope = any(marker in text for marker in archive_scope)

    if has_action and has_file_target:
        return True
    if has_action and has_archive_scope and any(marker in text for marker in ("打开", "下载", "给我看", "展示", "查看")):
        return True
    if any(marker in text for marker in ("查找", "定位", "列出")) and has_archive_scope:
        return True
    return False


def normalize_query_mode(raw_mode: Any, query: str) -> str:
    value = str(raw_mode or "").strip().lower()
    if value in {"file_name", "filename", "name", "file", "location", "locate", "定位", "找位置", "文件位置"}:
        return "file_name"
    if value in {"reference", "content", "material", "materials", "资料", "查资料", "找资料", "取材"}:
        return "reference"
    if value in {"recall", "candidates", "candidate", "候选", "召回"}:
        return "recall"
    if value in {"文件名", "查文件名"}:
        return "file_name"

    text = str(query or "").strip()
    if _looks_like_reference_content_query(text):
        return "reference"
    if _looks_like_file_lookup_query(text):
        return "file_name"
    return "reference"


def _compact_profile_text(text: str, *, limit: int = 160) -> str:
    compact = " ".join(str(text or "").replace("\r\n", "\n").split()).strip()
    if len(compact) <= limit:
        return compact
    return compact[:limit].rstrip() + "..."


def _infer_profile_type_label(file_name: str, file_type: str) -> str:
    suffix = Path(str(file_name or "")).suffix.lower().lstrip(".")
    if suffix == "pdf":
        return "PDF 文档"
    if suffix in {"doc", "docx"}:
        return "Word 文档"
    if suffix in {"ppt", "pptx"}:
        return "演示文稿"
    if suffix in {"xls", "xlsx", "csv"}:
        return "数据表"
    if suffix in {"md", "txt"}:
        return "文本资料"
    if suffix in {"jpg", "jpeg", "png", "webp", "gif", "bmp", "svg"}:
        return "图片素材"
    if suffix in {"py", "js", "ts", "vue", "java", "json", "yaml", "yml"}:
        return "代码文件"
    label = str(file_type or "").strip()
    return label or "文件"


def _infer_profile_brief(file_name: str, file_type: str, preview_text: str) -> Tuple[str, str]:
    text = f"{Path(str(file_name or '')).stem} {preview_text}".lower()
    type_label = _infer_profile_type_label(file_name, file_type)

    if any(marker in text for marker in ("论文", "paper", "arxiv", "research", "survey", "文献")):
        return (
            "适合阅读论文原文、提取摘要和整理候选文献。",
            f"{type_label}，偏向论文/文献资料，可用于阅读原文、提炼要点和引用观点。",
        )
    if any(marker in text for marker in ("销售", "营收", "交易", "账目", "财务", "报表", "统计", "复盘")):
        return (
            "适合核对业务数据、提取数字结论和支持分析写作。",
            f"{type_label}，偏向业务数据/复盘材料，可用于核对数字、整理结论和生成分析。",
        )
    if any(marker in text for marker in ("会议", "纪要", "笔记", "note", "notes", "提纲", "复试")):
        return (
            "适合快速回顾要点、整理行动项和继续写作。",
            f"{type_label}，偏向笔记/纪要类材料，可用于回顾重点、提炼结论和继续整理。",
        )
    if any(marker in text for marker in ("计划", "日程", "安排", "schedule", "todo")):
        return (
            "适合查看安排、跟进事项和确认时间信息。",
            f"{type_label}，偏向计划/安排类资料，可用于查看时间线、待办和执行顺序。",
        )
    if type_label == "数据表":
        return (
            "适合核对数据、做统计整理和提取关键数字。",
            "数据表文件，可用于核对数字、筛选记录和支持后续统计分析。",
        )
    if type_label in {"PDF 文档", "Word 文档", "文本资料", "演示文稿"}:
        return (
            "适合阅读资料、提取摘要和引用关键信息。",
            f"{type_label}，可用于阅读正文、提炼要点和给后续回答或写作取材。",
        )
    if type_label == "图片素材":
        return (
            "适合查看视觉内容、确认素材和辅助说明。",
            "图片文件，可用于确认画面内容、挑选素材和辅助后续说明。",
        )
    if type_label == "代码文件":
        return (
            "适合查看实现逻辑、配置结构和脚本细节。",
            "代码文件，可用于查看实现、核对配置和理解结构。",
        )
    return (
        "适合定位文件、确认内容范围和供后续人工判断。",
        f"{type_label}，可先用于定位文件，再决定是否继续阅读或引用。",
    )


def _extract_summary_line(summary_text: str) -> str:
    text = str(summary_text or "").strip()
    if not text:
        return ""

    for line in text.splitlines():
        line = line.strip()
        if line.startswith("文本摘要总结:"):
            value = line.split(":", 1)[1].strip() if ":" in line else ""
            if value:
                return value

    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if not any(line.startswith(prefix) for prefix in ("关键词/别名:", "可能用途(推测):", "适用场景:")):
            return line
    return ""


def extract_use_case(
    summary_text: str,
    *,
    file_name: str = "",
    file_type: str = "",
    preview_text: str = "",
) -> str:
    text = str(summary_text or "").strip()
    if text:
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("可能用途(推测):"):
                value = line.split(":", 1)[1].strip() if ":" in line else ""
                if value:
                    return value
            if line.startswith("适用场景:"):
                value = line.split(":", 1)[1].strip() if ":" in line else ""
                if value:
                    return value

    inferred_use_case, _ = _infer_profile_brief(file_name, file_type, preview_text)
    return inferred_use_case or "暂无用途描述"


def extract_display_summary(
    summary_text: str,
    *,
    file_name: str = "",
    file_type: str = "",
    preview_text: str = "",
) -> str:
    summary_line = _compact_profile_text(_extract_summary_line(summary_text), limit=170)
    if summary_line:
        return summary_line

    preview_line = _compact_profile_text(preview_text, limit=170)
    if preview_line:
        return preview_line

    _, inferred_summary = _infer_profile_brief(file_name, file_type, preview_text)
    return inferred_summary


def is_archived_library_path(path_text: str) -> bool:
    from server.app.core_tool.file.library_layout import is_library_searchable_path

    return is_library_searchable_path(path_text)


def resolve_library_file(file_name: str, fallback_path: Optional[str] = None) -> Optional[Path]:
    key = Path(str(file_name or "")).name
    if not key:
        return None

    try:
        from server.app.core_tool.file.chaco_file_manager import chaco_manager
    except Exception:
        return None

    summary = file_summary_manager.get_summary(fallback_path or key) or {}
    raw_path = str(
        file_summary_manager.resolve_file_path(key, fallback_path)
        or fallback_path
        or summary.get("file_path")
        or ""
    ).strip()
    if not raw_path:
        return None

    path = Path(raw_path)
    if not path.is_absolute():
        path = (chaco_manager.chaco_folder / raw_path).resolve()
    else:
        path = path.resolve()

    try:
        rel = path.relative_to(chaco_manager.chaco_folder.resolve()).as_posix()
    except Exception:
        return None

    if not is_archived_library_path(rel):
        return None

    if path.exists() and path.is_file():
        return path
    return None


def collect_file_profile(
    file_name: str,
    fallback_summary: str = "",
    fallback_path: Optional[str] = None,
    fallback_preview: str = "",
    fallback_file_type: str = "",
) -> Dict[str, str]:
    key = Path(str(file_name or "")).name
    summary_data = file_summary_manager.get_summary(fallback_path or key) or {}
    summary_text = str(summary_data.get("summary") or fallback_summary or "").strip()
    preview_text = str(summary_data.get("content_preview") or fallback_preview or "").strip()
    file_type = str(summary_data.get("file_type") or fallback_file_type or "").strip()
    use_case = extract_use_case(
        summary_text,
        file_name=key,
        file_type=file_type,
        preview_text=preview_text,
    )
    display_summary = extract_display_summary(
        summary_text,
        file_name=key,
        file_type=file_type,
        preview_text=preview_text,
    )
    return {
        "file_name": key,
        "use_case": use_case,
        "summary": summary_text or display_summary,
        "display_summary": display_summary,
        "content_preview": preview_text,
        "file_path": str(summary_data.get("file_path") or fallback_path or "").strip(),
        "file_type": file_type,
    }


def read_reference_text(
    file_name: str,
    *,
    fallback_path: Optional[str] = None,
    fallback_preview: str = "",
    max_chars: int = 2200,
) -> Tuple[str, str]:
    profile = collect_file_profile(file_name, "", fallback_path)
    candidate_path = resolve_library_file(file_name, fallback_path)
    report, source = build_reference_report(
        file_name=file_name,
        file_path=candidate_path,
        use_case=str(profile.get("use_case") or "").strip(),
        fallback_preview=str(profile.get("content_preview") or fallback_preview or "").strip(),
        fallback_summary=str(profile.get("summary") or "").strip(),
        max_chars=max_chars,
    )
    return report, source


def normalize_file_name_list(raw: Any) -> List[str]:
    if raw is None:
        return []
    values: List[str] = []
    if isinstance(raw, str):
        chunks = [x.strip() for x in raw.replace("\r", "\n").replace(",", "\n").split("\n")]
        values = [x for x in chunks if x]
    elif isinstance(raw, (list, tuple, set)):
        values = [str(x or "").strip() for x in raw if str(x or "").strip()]
    else:
        text = str(raw).strip()
        values = [text] if text else []

    deduped: List[str] = []
    seen: set[str] = set()
    for value in values:
        name = Path(value).name
        if not name or name in seen:
            continue
        seen.add(name)
        deduped.append(name)
    return deduped
