"""File agent utility: robust local file retrieval."""

from __future__ import annotations

import importlib.util
import logging
import math
import os
import time
import threading
import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from server.app.core_tool.file.file_agent.tools.file_text_reader import read_file_text
from server.app.core_tool.file.file_semantic_classifier import classify_file_semantics

logger = logging.getLogger(__name__)

_QUERY_TOKEN_STOPWORDS = {
    "",
    "a",
    "an",
    "and",
    "file",
    "files",
    "find",
    "locate",
    "open",
    "show",
    "the",
    "to",
    "\u4e00\u4e0b",  # 一下
    "\u4e00\u4e2a",  # 一个
    "\u4e00\u4efd",  # 一份
    "\u4e0b\u8f7d",  # 下载
    "\u4f4d\u7f6e",  # 位置
    "\u5b9a\u4f4d",  # 定位
    "\u5e2e\u6211",  # 帮我
    "\u5f52\u6863",  # 归档
    "\u6253\u5f00",  # 打开
    "\u627e\u5230",  # 找到
    "\u627e\u627e",  # 找找
    "\u67e5\u4e00",  # 查一
    "\u67e5\u627e",  # 查找
    "\u67e5\u8be2",  # 查询
    "\u6587\u4ef6",  # 文件
    "\u6587\u6863",  # 文档
    "\u6709\u6ca1",  # 有没有
    "\u770b\u770b",  # 看看
    "\u7ed9\u6211",  # 给我
    "\u8d44\u6599",  # 资料
}
_EXTENSION_HINTS = {
    "csv": {"csv"},
    "doc": {"doc"},
    "docx": {"docx", "word"},
    "md": {"md", "markdown"},
    "pdf": {"pdf"},
    "ppt": {"ppt"},
    "pptx": {"pptx", "powerpoint"},
    "txt": {"txt"},
    "xls": {"xls"},
    "xlsx": {"xlsx", "excel"},
}
_EXTENSION_WORD_HINTS = {
    "\u8868\u683c": {"csv", "xls", "xlsx"},  # 表格
    "\u6587\u6863": {"doc", "docx", "md", "pdf", "txt"},  # 文档
}
_GENERIC_LIBRARY_DOC_MARKERS = (
    "\u6587\u4ef6\u5f52\u6863",  # 文件归档
    "\u5f52\u6863\u89c4\u5219",  # 归档规则
    "\u89c4\u5219\u8bf4\u660e",  # 规则说明
)
_TOPIC_TERM_STOPWORDS = _QUERY_TOKEN_STOPWORDS | {
    "\u5206\u6790",  # 分析
    "\u540e\u7eed",  # 后续
    "\u5982\u9500",  # 如销
    "\u5de5\u4f5c",  # 工作
    "\u5f52\u6863",  # 归档
    "\u62a5\u544a",  # 报告
    "\u62a5\u8868",  # 报表
    "\u63d0\u4f9b",  # 提供
    "\u641c\u7d22",  # 搜索
    "\u6570\u636e",  # 数据
    "\u6587\u4ef6",  # 文件
    "\u6750\u6599",  # 材料
    "\u4f7f\u7528",  # 使用
    "\u8be6\u7ec6",  # 详细
    "\u5185\u5bb9",  # 内容
    "\u8bfb\u53d6",  # 读取
    "\u76f8\u5173",  # 相关
    "\u8bb0\u5f55",  # 记录
    "\u8d44\u6599",  # 资料
    "\u8d44\u6599\u5e93",  # 资料库
    "\u6863\u8d44",  # 档资
    "\u6599\u5e93",  # 料库
    "\u636e\u76f8",  # 据相
    "\u552e\u6570",  # 售数
    "\u552e\u62a5",  # 售报
    "\u6613\u8bb0",  # 易记
    "\u6790\u62a5",  # 析报
    "\u4e1a\u5206",  # 业分
    "\u5f52\u6863\u6587\u4ef6",  # 归档文件
    "\u6863\u6587",  # 档文
    "\u8d44\u6599\u5e93",  # 资料库
    "\u53ef\u6253",  # 可打
    "\u4f4d\u53ef",  # 位可
    "\u5f00\u6216",  # 开或
    "\u4eba\u8bba",  # 人论
}
_TOPIC_FRAGMENT_CHARS = set(
    "\u7684\u4e0e\u4e2d\u5982\u7b49\u4f9b\u540e\u7eed\u5e76\u53d6\u627e\u4e0b\u7ec6\u5185\u544a\u4f7f\u7528"
)
_BUSINESS_SIGNAL_GROUPS = (
    {"销售", "营收", "订单", "客户", "交易", "账目", "财务", "报表", "复盘"},
    {"论文", "文献", "研究", "机器人", "paper", "arxiv", "survey"},
    {"日程", "计划", "提醒", "安排", "会议", "纪要"},
)
_DEFAULT_EXCLUDED_DOMAINS = {"topic_news", "system"}
_PATH_LIST_CACHE_TTL_SECONDS = 5.0
_SEARCH_DOC_CACHE_LOCK = threading.Lock()
_SEARCH_DOC_CACHE: Dict[str, Any] = {
    "signature": None,
    "docs": [],
    "path_signature": None,
    "rel_paths": [],
    "rel_paths_cached_at": 0.0,
}


def _normalize_domain_set(values: Any) -> set[str]:
    if values is None:
        return set()
    if isinstance(values, str):
        raw_values = [part.strip() for part in values.replace(",", "\n").splitlines()]
    elif isinstance(values, (list, tuple, set)):
        raw_values = [str(part or "").strip() for part in values]
    else:
        raw_values = [str(values or "").strip()]
    return {value for value in raw_values if value}


def _metadata_from_summary(summary_data: Dict[str, Any]) -> Dict[str, Any]:
    tags = summary_data.get("tags")
    if not isinstance(tags, list):
        tags = []
    return {
        "library_domain": str(summary_data.get("library_domain") or "general").strip() or "general",
        "source_module": str(summary_data.get("source_module") or "").strip(),
        "content_kind": str(summary_data.get("content_kind") or "").strip(),
        "semantic_category": str(summary_data.get("semantic_category") or "").strip(),
        "semantic_category_label": str(summary_data.get("semantic_category_label") or "").strip(),
        "channel": str(summary_data.get("channel") or "").strip(),
        "tags": [str(tag or "").strip() for tag in tags if str(tag or "").strip()],
        "project_id": str(summary_data.get("project_id") or "").strip(),
        "profile_id": str(summary_data.get("profile_id") or "").strip(),
        "task_id": str(summary_data.get("task_id") or "").strip(),
        "report_date": str(summary_data.get("report_date") or "").strip(),
        "quality_status": str(summary_data.get("quality_status") or "").strip(),
        "quality_reason": str(summary_data.get("quality_reason") or "").strip(),
    }


def _domain_allowed(
    item: Dict[str, Any],
    *,
    include_domains: Optional[set[str]] = None,
    exclude_domains: Optional[set[str]] = None,
) -> bool:
    domain = str(item.get("library_domain") or "general").strip() or "general"
    if include_domains and domain not in include_domains:
        return False
    if exclude_domains and domain in exclude_domains:
        return False
    return True


def clear_search_doc_cache() -> None:
    with _SEARCH_DOC_CACHE_LOCK:
        _SEARCH_DOC_CACHE["signature"] = None
        _SEARCH_DOC_CACHE["docs"] = []
        _SEARCH_DOC_CACHE["path_signature"] = None
        _SEARCH_DOC_CACHE["rel_paths"] = []
        _SEARCH_DOC_CACHE["rel_paths_cached_at"] = 0.0


def _tokenize(text: str) -> List[str]:
    """Split on word boundaries and add CJK bigrams for better Chinese recall."""
    tokens = re.findall(r"[\w\u4e00-\u9fff]+", str(text or "").lower())
    result: List[str] = []
    for token in tokens:
        result.append(token)
        if len(token) >= 2 and any("\u4e00" <= char <= "\u9fff" for char in token):
            for index in range(len(token) - 1):
                result.append(token[index:index + 2])
    return result


def _normalize_rel_path(file_path: str) -> str:
    text = str(file_path or "").strip().replace("\\", "/")
    text = text.lstrip("./")
    return text.strip("/")


def _normalize_query(query: str) -> str:
    return " ".join(str(query or "").strip().split())


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except Exception:
        return default


def _unique_preserve_order(values: Iterable[str]) -> List[str]:
    out: List[str] = []
    seen: set[str] = set()
    for value in values:
        text = str(value or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        out.append(text)
    return out


def _is_single_cjk_token(token: str) -> bool:
    return len(token) == 1 and "\u4e00" <= token <= "\u9fff"


def _filtered_query_terms(text: str) -> List[str]:
    terms: List[str] = []
    seen: set[str] = set()
    for token in _tokenize(text):
        normalized = str(token or "").strip().lower()
        if not normalized or normalized in _QUERY_TOKEN_STOPWORDS:
            continue
        if _is_single_cjk_token(normalized):
            continue
        if normalized in seen:
            continue
        seen.add(normalized)
        terms.append(normalized)
    return terms


def _extract_filename_anchors(query: str) -> List[str]:
    lower = _normalize_query(query).lower()
    raw_anchors = re.findall(r"[a-z0-9][a-z0-9_.-]{2,}", lower)
    extension_markers = {marker for markers in _EXTENSION_HINTS.values() for marker in markers}
    anchors: List[str] = []
    for raw in raw_anchors:
        anchor = raw.strip("._-")
        if not anchor or anchor in extension_markers or anchor in _QUERY_TOKEN_STOPWORDS:
            continue
        if "." in anchor and anchor.rsplit(".", 1)[-1] in _EXTENSION_HINTS:
            anchors.append(anchor.rsplit(".", 1)[0])
        anchors.append(anchor)
    return _unique_preserve_order(anchors)


def _extract_requested_extensions(query: str) -> set[str]:
    lower = _normalize_query(query).lower()
    requested: set[str] = set()
    for extension, markers in _EXTENSION_HINTS.items():
        if any(re.search(rf"(?<![a-z0-9]){re.escape(marker)}(?![a-z0-9])", lower) for marker in markers):
            requested.add(extension)
    for word, extensions in _EXTENSION_WORD_HINTS.items():
        if word in lower:
            requested.update(extensions)
    return requested


def _extract_cjk_topic_terms(query: str) -> List[str]:
    terms: List[str] = []
    for token in _filtered_query_terms(query):
        if not any("\u4e00" <= char <= "\u9fff" for char in token):
            continue
        if any(("a" <= char <= "z") or ("0" <= char <= "9") or char == "_" for char in token):
            continue
        if len(token) < 2 or len(token) > 8:
            continue
        if token in _TOPIC_TERM_STOPWORDS:
            continue
        if any(char in _TOPIC_FRAGMENT_CHARS for char in token):
            continue
        if len(token) <= 2:
            continue
        if re.fullmatch(r"[\u4e00-\u9fff]{3,8}", token) is None:
            continue
        if token.endswith(("文件", "文档", "资料", "内容", "报告", "摘要")) and len(token) <= 4:
            continue
        terms.append(token)
    return _unique_preserve_order(terms)


def _extract_business_signal_terms(query: str) -> List[str]:
    lowered = _normalize_query(query).lower()
    matched: List[str] = []
    for group in _BUSINESS_SIGNAL_GROUPS:
        group_hits = [term for term in group if term in lowered]
        if group_hits:
            matched.extend(group_hits)
    return _unique_preserve_order(matched)


def _suffix_from_item(item: Dict[str, Any]) -> str:
    for key in ("file_name", "file_path"):
        value = str(item.get(key) or "").strip().lower()
        if "." in value:
            return value.rsplit(".", 1)[-1].strip()
    return ""


def _append_source(source: Any, marker: str) -> str:
    parts = [part for part in str(source or "").split("+") if part]
    parts.append(marker)
    return "+".join(_unique_preserve_order(parts))


def _apply_query_intent_boosts(results: Sequence[Dict[str, Any]], query: str) -> List[Dict[str, Any]]:
    anchors = _extract_filename_anchors(query)
    requested_extensions = _extract_requested_extensions(query)
    topic_terms = _extract_cjk_topic_terms(query) if not anchors and not requested_extensions else []
    business_terms = _extract_business_signal_terms(query)
    if not anchors and not requested_extensions and not topic_terms and not business_terms:
        return [dict(item) for item in results]

    scored: List[Tuple[float, int, Dict[str, Any]]] = []
    best_topic_hits = 0
    best_business_hits = 0
    for rank, item in enumerate(results):
        copy = dict(item)
        file_name = str(copy.get("file_name") or "")
        file_path = str(copy.get("file_path") or "")
        searchable_lower = " ".join(
            [
                file_name,
                file_path,
                str(copy.get("summary") or ""),
                str(copy.get("content_preview") or ""),
            ]
        ).lower()
        name_path_lower = f"{file_name} {file_path}".lower()
        suffix = _suffix_from_item(copy)
        score = max(float(copy.get("confidence") or 0.0), 0.0)

        if anchors:
            anchor_hits = sum(1 for anchor in anchors if anchor and anchor in name_path_lower)
            if anchor_hits:
                score += 0.45 + min(0.25, anchor_hits * 0.08)
                copy["source"] = _append_source(copy.get("source"), "anchor")
            else:
                score *= 0.82

        if requested_extensions:
            if suffix in requested_extensions:
                score += 0.35
                copy["source"] = _append_source(copy.get("source"), "extension")
            else:
                score *= 0.72

        if (anchors or requested_extensions) and any(marker in name_path_lower for marker in _GENERIC_LIBRARY_DOC_MARKERS):
            score *= 0.65

        if topic_terms:
            topic_hits = sum(1 for term in topic_terms if term in searchable_lower)
            best_topic_hits = max(best_topic_hits, topic_hits)
            if topic_hits:
                score += min(0.35, topic_hits * 0.08)
                copy["source"] = _append_source(copy.get("source"), "topic")
            else:
                score *= 0.35

        if business_terms:
            business_hits = sum(1 for term in business_terms if term in searchable_lower)
            best_business_hits = max(best_business_hits, business_hits)
            if business_hits:
                score += min(0.45, business_hits * 0.14)
                copy["source"] = _append_source(copy.get("source"), "business")
            else:
                penalty = 0.45 if requested_extensions else 0.18
                score *= penalty

        scored.append((score, rank, copy))

    if not scored:
        return []
    if topic_terms and best_topic_hits <= 0:
        return []
    if business_terms and best_business_hits <= 0:
        return []
    if requested_extensions:
        suffix_matched = [item for item in scored if _suffix_from_item(item[2]) in requested_extensions]
        if suffix_matched:
            scored = suffix_matched

    scored.sort(key=lambda item: (item[0], -item[1]), reverse=True)
    max_score = scored[0][0] or 1.0
    boosted: List[Dict[str, Any]] = []
    for score, _, item in scored:
        item["confidence"] = min(1.0, score / max_score)
        boosted.append(item)
    return boosted


def _is_excluded(file_path: str, excluded_dirs: set[str]) -> bool:
    rel = _normalize_rel_path(file_path)
    if not rel:
        return True
    first = rel.split("/", 1)[0].strip().lower()
    return first in excluded_dirs


def _is_in_allowed_dirs(file_path: str, allowed_dirs: set[str]) -> bool:
    rel = _normalize_rel_path(file_path)
    if not rel:
        return False
    first = rel.split("/", 1)[0].strip().lower()
    return first in allowed_dirs


def _resolve_archived_library_dirs(chaco_manager: Any) -> set[str]:
    from server.app.core_tool.file.library_layout import library_searchable_dir_names

    _ = chaco_manager  # kept for call-site compatibility
    return library_searchable_dir_names()


def _safe_preview_for_search(
    chaco_manager: Any,
    file_path: str,
    *,
    max_chars: int = 500,
    max_bytes: int = 24000,
) -> str:
    try:
        abs_path, _ = chaco_manager.normalize_path(file_path)
    except Exception:
        return ""

    try:
        text, source = read_file_text(abs_path, max_chars=max_chars, max_bytes=max_bytes)
    except Exception:
        return ""

    if not str(source).startswith("file:"):
        return ""
    return str(text or "").strip()


def _summary_db_signature(file_summary_manager: Any) -> Tuple[str, str]:
    db_path = str(getattr(file_summary_manager, "db_path", "") or "").strip()
    if not db_path:
        return "object", str(id(file_summary_manager))
    try:
        return "path", str(Path(db_path).resolve())
    except Exception:
        return "path", db_path


def _chaco_library_signature(chaco_manager: Any, allowed_dirs: Optional[set[str]]) -> Tuple[Any, ...]:
    root = str(getattr(chaco_manager, "chaco_folder", "") or "").strip()
    try:
        root = str(Path(root).resolve())
    except Exception:
        pass
    return (
        "root",
        root,
        "allowed_dirs",
        tuple(sorted(allowed_dirs or [])),
    )


def _list_search_rel_paths(
    chaco_manager: Any,
    *,
    allowed_dirs: Optional[set[str]] = None,
    force_refresh: bool = False,
) -> List[str]:
    now = time.monotonic()
    path_signature = _chaco_library_signature(chaco_manager, allowed_dirs)
    with _SEARCH_DOC_CACHE_LOCK:
        cached_at = float(_SEARCH_DOC_CACHE.get("rel_paths_cached_at") or 0.0)
        if (
            not force_refresh
            and _SEARCH_DOC_CACHE.get("path_signature") == path_signature
            and (now - cached_at) < _PATH_LIST_CACHE_TTL_SECONDS
        ):
            return list(_SEARCH_DOC_CACHE.get("rel_paths") or [])

    try:
        raw_paths = chaco_manager.list_files(".")
    except Exception as exc:
        logger.warning("Cannot enumerate Chaco files: %s", exc)
        return []

    rel_paths = sorted(
        _normalize_rel_path(path)
        for path in raw_paths
        if _normalize_rel_path(path)
    )
    with _SEARCH_DOC_CACHE_LOCK:
        _SEARCH_DOC_CACHE["path_signature"] = path_signature
        _SEARCH_DOC_CACHE["rel_paths"] = list(rel_paths)
        _SEARCH_DOC_CACHE["rel_paths_cached_at"] = now
    return rel_paths


def _search_docs_signature(file_summary_manager: Any, rel_paths: Sequence[str]) -> Tuple[Any, ...]:
    return (
        _summary_db_signature(file_summary_manager),
        tuple(rel_paths),
    )


def _copy_search_docs(docs: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [dict(doc) for doc in docs]


def _build_search_docs(
    *,
    chaco_manager: Any,
    file_summary_manager: Any,
    excluded_dirs: set[str],
    allowed_dirs: Optional[set[str]] = None,
    preview_limit: int = 120,
) -> List[Dict[str, Any]]:
    rel_paths = _list_search_rel_paths(chaco_manager, allowed_dirs=allowed_dirs)
    if not rel_paths:
        return []
    signature = _search_docs_signature(file_summary_manager, rel_paths)
    with _SEARCH_DOC_CACHE_LOCK:
        if _SEARCH_DOC_CACHE.get("signature") == signature:
            return _copy_search_docs(_SEARCH_DOC_CACHE.get("docs") or [])

    docs: List[Dict[str, Any]] = []
    preview_reads = 0
    try:
        summary_db = file_summary_manager.get_all_summaries() or {}
    except Exception:
        summary_db = {}

    for raw_path in rel_paths:
        rel_path = _normalize_rel_path(raw_path)
        if not rel_path or _is_excluded(rel_path, excluded_dirs):
            continue
        if allowed_dirs is not None and not _is_in_allowed_dirs(rel_path, allowed_dirs):
            continue
        try:
            if not chaco_manager.file_exists(rel_path):
                continue
        except Exception:
            continue

        summary_data = summary_db.get(rel_path) if isinstance(summary_db, dict) else {}
        if not isinstance(summary_data, dict):
            summary_data = file_summary_manager.get_summary(rel_path) or {}
        # Keep questionable source material visible in the warehouse for human
        # correction, but do not feed it into an agent's evidence set.
        if str(summary_data.get("quality_status") or "").strip().lower() == "needs_review":
            continue
        metadata = _metadata_from_summary(summary_data)
        file_name = Path(rel_path).name
        file_type = str(
            summary_data.get("file_type")
            or chaco_manager.file_organizer.get_file_category(rel_path)
            or ""
        ).strip()
        summary = str(summary_data.get("summary") or "").strip()
        preview = str(summary_data.get("content_preview") or "").strip()
        usage_count = _safe_int(summary_data.get("usage_count"), 0)

        if not metadata.get("semantic_category"):
            metadata.update(
                classify_file_semantics(
                    file_name=file_name,
                    file_type=file_type,
                    summary=summary,
                    content_preview=preview,
                    metadata={**summary_data, **metadata, "source_module": metadata.get("source_module") or rel_path},
                )
            )

        if not preview and preview_reads < preview_limit:
            preview = _safe_preview_for_search(chaco_manager, rel_path)
            if preview:
                preview_reads += 1

        stem_hint = re.sub(r"[_\-.]+", " ", Path(file_name).stem).strip()
        searchable_text = " ".join(
            part
            for part in [
                file_name,
                stem_hint,
                rel_path,
                file_type,
                metadata.get("library_domain"),
                metadata.get("source_module"),
                metadata.get("content_kind"),
                metadata.get("semantic_category"),
                metadata.get("semantic_category_label"),
                " ".join(metadata.get("tags") or []),
                summary,
                preview,
            ]
            if part
        )
        tokens = _tokenize(searchable_text)
        docs.append(
            {
                "file_name": file_name,
                "file_path": rel_path,
                "file_type": file_type,
                "summary": summary,
                "content_preview": preview,
                "usage_count": usage_count,
                **metadata,
                "text": searchable_text,
                "tokens": tokens,
                "name_tokens": _tokenize(file_name),
                "path_tokens": _tokenize(rel_path),
            }
        )

    with _SEARCH_DOC_CACHE_LOCK:
        _SEARCH_DOC_CACHE["signature"] = signature
        _SEARCH_DOC_CACHE["docs"] = _copy_search_docs(docs)
    return docs


def _filter_docs_by_domain(
    docs: Sequence[Dict[str, Any]],
    *,
    include_domains: Optional[set[str]] = None,
    exclude_domains: Optional[set[str]] = None,
) -> List[Dict[str, Any]]:
    return [
        dict(doc)
        for doc in docs
        if _domain_allowed(doc, include_domains=include_domains, exclude_domains=exclude_domains)
    ]


def _bm25_search(
    query: str,
    docs: Sequence[Dict[str, Any]],
    *,
    top_k: int = 10,
    k1: float = 1.5,
    b: float = 0.75,
) -> List[Dict[str, Any]]:
    if not docs:
        return []

    query_terms = _filtered_query_terms(query)
    if not query_terms:
        return []

    corpus_size = len(docs)
    avg_dl = sum(len(doc.get("tokens") or []) for doc in docs) / max(corpus_size, 1)
    if avg_dl <= 0:
        avg_dl = 1.0

    df: Dict[str, int] = {}
    for doc in docs:
        for term in set(doc.get("tokens") or []):
            df[term] = df.get(term, 0) + 1

    scored: List[Tuple[float, Dict[str, Any]]] = []
    for doc in docs:
        tokens = list(doc.get("tokens") or [])
        if not tokens:
            continue
        tf_map = Counter(tokens)
        dl = len(tokens)
        score = 0.0
        for term in query_terms:
            tf = tf_map.get(term, 0)
            if tf == 0 or term not in df:
                continue
            idf = math.log((corpus_size - df[term] + 0.5) / (df[term] + 0.5) + 1.0)
            score += idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * dl / avg_dl))
        if score > 0:
            scored.append((score, doc))

    if not scored:
        return []

    scored.sort(key=lambda item: item[0], reverse=True)
    max_score = scored[0][0] or 1.0
    return [
        {
            "file_name": doc["file_name"],
            "file_path": doc["file_path"],
            "file_type": doc.get("file_type", ""),
            "summary": doc.get("summary", ""),
            "content_preview": doc.get("content_preview", ""),
            "library_domain": doc.get("library_domain", "general"),
            "source_module": doc.get("source_module", ""),
            "content_kind": doc.get("content_kind", ""),
            "semantic_category": doc.get("semantic_category", ""),
            "semantic_category_label": doc.get("semantic_category_label", ""),
            "tags": list(doc.get("tags") or []),
            "confidence": min(1.0, score / max_score),
            "source": "bm25",
        }
        for score, doc in scored[:top_k]
    ]


def _exact_name_search(query: str, docs: Sequence[Dict[str, Any]], *, top_k: int = 10) -> List[Dict[str, Any]]:
    query_text = _normalize_query(query).lower()
    if not query_text:
        return []

    query_name = Path(query_text).name
    query_stem = Path(query_name).stem
    query_terms = set(_filtered_query_terms(query_text))
    query_anchors = _extract_filename_anchors(query_text)
    scored: List[Tuple[float, Dict[str, Any]]] = []

    for doc in docs:
        file_name = str(doc.get("file_name") or "")
        rel_path = str(doc.get("file_path") or "")
        name_lower = file_name.lower()
        stem_lower = Path(file_name).stem.lower()
        path_lower = rel_path.lower()
        score = 0.0

        if name_lower == query_name:
            score = 1.0
        elif stem_lower == query_stem and query_stem:
            score = 0.98
        elif query_text in name_lower:
            score = 0.96
        elif query_text in path_lower:
            score = 0.92
        elif query_anchors and any(anchor in name_lower for anchor in query_anchors):
            score = 0.94
        elif query_anchors and any(anchor in path_lower for anchor in query_anchors):
            score = 0.90
        elif query_terms:
            name_terms = set(doc.get("name_tokens") or [])
            overlap = len(query_terms & name_terms)
            if overlap:
                score = 0.75 + 0.05 * overlap

        if score <= 0:
            continue

        scored.append((min(score, 1.0), doc))

    scored.sort(key=lambda item: item[0], reverse=True)
    return [
        {
            "file_name": doc["file_name"],
            "file_path": doc["file_path"],
            "file_type": doc.get("file_type", ""),
            "summary": doc.get("summary", ""),
            "content_preview": doc.get("content_preview", ""),
            "library_domain": doc.get("library_domain", "general"),
            "source_module": doc.get("source_module", ""),
            "content_kind": doc.get("content_kind", ""),
            "semantic_category": doc.get("semantic_category", ""),
            "semantic_category_label": doc.get("semantic_category_label", ""),
            "tags": list(doc.get("tags") or []),
            "confidence": score,
            "source": "exact_name",
        }
        for score, doc in scored[:top_k]
    ]


def _keyword_search(query: str, docs: Sequence[Dict[str, Any]], *, top_k: int = 10) -> List[Dict[str, Any]]:
    query_text = _normalize_query(query)
    query_lower = query_text.lower()
    query_terms = set(_filtered_query_terms(query_text))
    if not query_terms and not query_lower:
        return []

    scored: List[Tuple[float, Dict[str, Any]]] = []
    for doc in docs:
        file_name = str(doc.get("file_name") or "")
        file_path = str(doc.get("file_path") or "")
        summary = str(doc.get("summary") or "")
        preview = str(doc.get("content_preview") or "")

        name_lower = file_name.lower()
        path_lower = file_path.lower()
        text_lower = " ".join([name_lower, path_lower, summary.lower(), preview.lower()])
        token_set = set(doc.get("tokens") or [])

        score = 0.0
        if query_lower and query_lower in name_lower:
            score += 3.5
        if query_lower and query_lower in path_lower:
            score += 2.8
        if query_lower and query_lower in text_lower:
            score += 1.4

        if query_terms:
            name_overlap = len(query_terms & set(doc.get("name_tokens") or []))
            path_overlap = len(query_terms & set(doc.get("path_tokens") or []))
            text_overlap = len(query_terms & token_set)
            coverage = text_overlap / max(len(query_terms), 1)
            score += name_overlap * 2.6
            score += path_overlap * 1.6
            score += coverage * 2.5

        usage_count = _safe_int(doc.get("usage_count"), 0)
        if usage_count > 0:
            score += min(0.4, math.log1p(usage_count) / 10.0)

        if score > 0:
            scored.append((score, doc))

    if not scored:
        return []

    scored.sort(key=lambda item: item[0], reverse=True)
    max_score = scored[0][0] or 1.0
    return [
        {
            "file_name": doc["file_name"],
            "file_path": doc["file_path"],
            "file_type": doc.get("file_type", ""),
            "summary": doc.get("summary", ""),
            "content_preview": doc.get("content_preview", ""),
            "library_domain": doc.get("library_domain", "general"),
            "source_module": doc.get("source_module", ""),
            "content_kind": doc.get("content_kind", ""),
            "semantic_category": doc.get("semantic_category", ""),
            "semantic_category_label": doc.get("semantic_category_label", ""),
            "tags": list(doc.get("tags") or []),
            "confidence": min(1.0, score / max_score),
            "source": "keyword",
        }
        for score, doc in scored[:top_k]
    ]


def _vector_search(query: str, *, top_k: int = 5) -> List[Dict[str, Any]]:
    if str(os.getenv("CHACO_ENABLE_FILE_VECTOR_SEARCH", "")).strip().lower() not in {
        "1",
        "true",
        "yes",
        "on",
    }:
        return []
    if importlib.util.find_spec("sentence_transformers") is None:
        logger.info("Vector search skipped for smart_find_file: sentence_transformers unavailable")
        return []

    try:
        from server.app.core_tool.core.main_manager.vector_store import file_vector_store
    except Exception as exc:
        logger.info("Vector store unavailable for smart_find_file: %s", exc)
        return []

    try:
        results = file_vector_store.search_similar_files(
            query=query,
            file_types=None,
            top_k=top_k,
            confidence_threshold=0.55,
        )
    except Exception as exc:
        logger.warning("Vector search failed for smart_find_file: %s", exc)
        return []

    out: List[Dict[str, Any]] = []
    for item in results or []:
        rel_path = _normalize_rel_path(item.get("file_path") or "")
        if not rel_path:
            continue
        out.append(
            {
                "file_name": Path(rel_path).name or str(item.get("file_name") or ""),
                "file_path": rel_path,
                "file_type": str(item.get("file_type") or "").strip(),
                "summary": str(item.get("summary") or "").strip(),
                "content_preview": "",
                "library_domain": str(item.get("library_domain") or "general").strip() or "general",
                "source_module": str(item.get("source_module") or "").strip(),
                "content_kind": str(item.get("content_kind") or "").strip(),
                "semantic_category": str(item.get("semantic_category") or "").strip(),
                "semantic_category_label": str(item.get("semantic_category_label") or "").strip(),
                "tags": list(item.get("tags") or []) if isinstance(item.get("tags"), list) else [],
                "confidence": float(item.get("confidence") or 0.0),
                "source": "semantic",
            }
        )
    return out


def _weighted_fusion(result_groups: Sequence[Tuple[Sequence[Dict[str, Any]], float]]) -> List[Dict[str, Any]]:
    fused_scores: Dict[str, float] = {}
    items: Dict[str, Dict[str, Any]] = {}
    sources: Dict[str, List[str]] = {}

    for results, weight in result_groups:
        for rank, item in enumerate(results):
            file_path = _normalize_rel_path(item.get("file_path") or "")
            if not file_path:
                continue
            rrf = weight / (60.0 + rank + 1)
            confidence = float(item.get("confidence") or 0.0)
            fused_scores[file_path] = fused_scores.get(file_path, 0.0) + rrf + confidence * (0.08 * weight)
            current = items.get(file_path)
            if current is None or confidence > float(current.get("confidence") or 0.0):
                items[file_path] = dict(item)
                items[file_path]["file_path"] = file_path
            sources.setdefault(file_path, []).append(str(item.get("source") or ""))

    if not fused_scores:
        return []

    max_score = max(fused_scores.values()) or 1.0
    merged: List[Dict[str, Any]] = []
    for file_path in sorted(fused_scores, key=lambda key: fused_scores[key], reverse=True):
        item = dict(items[file_path])
        item["confidence"] = min(1.0, fused_scores[file_path] / max_score)
        item["source"] = "+".join(_unique_preserve_order(sources.get(file_path, [])))
        merged.append(item)
    return merged


def _finalize_results(results: Sequence[Dict[str, Any]], *, top_k: int = 5) -> List[Dict[str, Any]]:
    """
    Keep multiple near-top candidates for downstream pick / batch-read.

    Relative floor is intentionally softer than before so close matches in
    library/notes/source_hub are not collapsed to a single hit.
    """
    final: List[Dict[str, Any]] = []
    seen: set[str] = set()
    top_confidence: Optional[float] = None
    # Always try to keep at least this many when scores are reasonably close.
    min_keep = min(3, max(1, int(top_k or 1)))
    for item in results:
        file_path = _normalize_rel_path(item.get("file_path") or "")
        if not file_path or file_path in seen:
            continue
        confidence = float(item.get("confidence") or 0.0)
        if top_confidence is None:
            top_confidence = max(confidence, 0.0)
        else:
            relative_floor = max(0.04, top_confidence * 0.12)
            close_enough = confidence >= max(0.0, top_confidence - 0.35)
            if confidence < relative_floor and not (len(final) < min_keep and close_enough):
                continue
        seen.add(file_path)
        final.append(
            {
                "file_name": Path(file_path).name or str(item.get("file_name") or ""),
                "file_path": file_path,
                "file_type": str(item.get("file_type") or "").strip(),
                "summary": str(item.get("summary") or "").strip(),
                "content_preview": str(item.get("content_preview") or "").strip(),
                "library_domain": str(item.get("library_domain") or "general").strip() or "general",
                "source_module": str(item.get("source_module") or "").strip(),
                "content_kind": str(item.get("content_kind") or "").strip(),
                "semantic_category": str(item.get("semantic_category") or "").strip(),
                "semantic_category_label": str(item.get("semantic_category_label") or "").strip(),
                "tags": list(item.get("tags") or []) if isinstance(item.get("tags"), list) else [],
                "confidence": confidence,
                "source": str(item.get("source") or "").strip() or "unknown",
            }
        )
        if len(final) >= top_k:
            break
    return final


def _absolute_path(chaco_manager: Any, file_path: str) -> str:
    try:
        abs_path, _ = chaco_manager.normalize_path(file_path)
    except Exception:
        return ""
    return str(abs_path)


def smart_find_file(
    query: str,
    *,
    result_limit: int = 5,
    recall_limit: int = 20,
    include_domains: Any = None,
    exclude_domains: Any = None,
    record_usage: bool = True,
) -> Dict[str, Any]:
    """
    Search user-managed files with deterministic lexical retrieval and optional vector recall.

    The function always works without an external vector service.
    """
    query_text = _normalize_query(query)
    if not query_text:
        return {
            "success": False,
            "files": [],
            "count": 0,
            "message": "Missing file query.",
            "search_method": "failed",
        }

    try:
        from server.app.core_tool.file.chaco_file_manager import chaco_manager
        from server.app.core_tool.file.file_summary_manager import file_summary_manager
    except Exception as exc:
        logger.error("smart_find_file bootstrap failed: %s", exc)
        return {
            "success": False,
            "files": [],
            "count": 0,
            "message": f"Search bootstrap failed: {exc}",
            "search_method": "failed",
        }

    logger.info("smart_find_file start: query=%s", query_text)
    excluded_dirs = {"agent", "temp", "current_work", "projects"}
    allowed_dirs = _resolve_archived_library_dirs(chaco_manager)
    include_domain_set = _normalize_domain_set(include_domains)
    exclude_domain_set = _normalize_domain_set(exclude_domains)
    if not include_domain_set and not exclude_domain_set:
        exclude_domain_set = set(_DEFAULT_EXCLUDED_DOMAINS)
    result_limit = max(1, min(int(result_limit or 5), 50))
    recall_limit = max(result_limit, min(int(recall_limit or 20), 50))

    docs = _build_search_docs(
        chaco_manager=chaco_manager,
        file_summary_manager=file_summary_manager,
        excluded_dirs=excluded_dirs,
        allowed_dirs=allowed_dirs,
    )
    docs = _filter_docs_by_domain(
        docs,
        include_domains=include_domain_set or None,
        exclude_domains=exclude_domain_set or None,
    )
    if not docs:
        return {
            "success": False,
            "files": [],
            "count": 0,
            "message": "No files available in Chaco library.",
            "search_method": "failed",
        }

    exact_results = _exact_name_search(query_text, docs, top_k=min(12, recall_limit))
    bm25_results = _bm25_search(query_text, docs, top_k=recall_limit)
    keyword_results = _keyword_search(query_text, docs, top_k=recall_limit)
    docs_by_path = {str(doc.get("file_path") or ""): doc for doc in docs if str(doc.get("file_path") or "")}
    vector_results: List[Dict[str, Any]] = []
    for item in _vector_search(query_text, top_k=recall_limit):
        file_path = _normalize_rel_path(item.get("file_path") or "")
        if not file_path:
            continue
        doc = docs_by_path.get(file_path)
        if not doc:
            continue
        merged_item = dict(item)
        merged_item["file_path"] = file_path
        for key in ("file_name", "file_type", "summary", "content_preview"):
            if not str(merged_item.get(key) or "").strip():
                merged_item[key] = doc.get(key, "")
        for key in (
            "library_domain",
            "source_module",
            "content_kind",
            "semantic_category",
            "semantic_category_label",
            "tags",
        ):
            merged_item[key] = doc.get(key, [] if key == "tags" else "")
        if (
            not _is_excluded(file_path, excluded_dirs)
            and _is_in_allowed_dirs(file_path, allowed_dirs)
            and _domain_allowed(
                merged_item,
                include_domains=include_domain_set or None,
                exclude_domains=exclude_domain_set or None,
            )
        ):
            vector_results.append(merged_item)

    merged = _weighted_fusion(
        [
            (exact_results, 3.5),
            (vector_results, 2.6),
            (bm25_results, 2.0),
            (keyword_results, 1.4),
        ]
    )
    reranked = _apply_query_intent_boosts(merged, query_text)
    final_results = _finalize_results(
        [
            item
            for item in reranked
            if not _is_excluded(item.get("file_path") or "", excluded_dirs)
            and _is_in_allowed_dirs(item.get("file_path") or "", allowed_dirs)
            and _domain_allowed(item, include_domains=include_domain_set or None, exclude_domains=exclude_domain_set or None)
        ],
        top_k=result_limit,
    )

    if not final_results:
        return {
            "success": False,
            "files": [],
            "count": 0,
            "message": "No matching files found.",
            "search_method": "failed",
        }

    for item in final_results:
        item["absolute_path"] = _absolute_path(chaco_manager, item["file_path"])
        if not record_usage:
            continue
        try:
            if file_summary_manager.has_summary(item["file_path"]):
                file_summary_manager.record_usage(item["file_path"], "retrieval")
        except Exception:
            continue

    try:
        chaco_manager.current_found_file = final_results[0]["file_path"]
        chaco_manager.current_found_files = [item["file_path"] for item in final_results]
    except Exception:
        pass

    if exact_results and final_results[0]["source"].startswith("exact_name"):
        method = "exact_name"
    elif vector_results and (bm25_results or keyword_results):
        method = "hybrid"
    elif bm25_results or keyword_results:
        method = "lexical"
    else:
        method = "semantic"

    return {
        "success": True,
        "files": final_results,
        "count": len(final_results),
        "message": f"Found {len(final_results)} matching file(s).",
        "search_method": method,
        "recall_limit": recall_limit,
        "result_limit": result_limit,
        "include_domains": sorted(include_domain_set),
        "exclude_domains": sorted(exclude_domain_set),
    }
