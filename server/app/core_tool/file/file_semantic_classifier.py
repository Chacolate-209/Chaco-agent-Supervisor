from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional


CLASSIFICATION_VERSION = "semantic-v2"

SEMANTIC_CATEGORIES: tuple[Dict[str, Any], ...] = (
    {
        "id": "weekly_reports",
        "label": "知识周报",
        "symbol": "周",
        "accent": "gold",
        "description": "由固定周报角色汇总知识库资料形成的周期报告",
    },
    {
        "id": "project_work",
        "label": "项目与工作",
        "symbol": "项",
        "accent": "cyan",
        "description": "项目材料、需求、计划、会议与交付内容",
    },
    {
        "id": "technology_development",
        "label": "技术与开发",
        "symbol": "码",
        "accent": "violet",
        "description": "代码、接口、架构、部署与技术说明",
    },
    {
        "id": "study_research",
        "label": "学习与研究",
        "symbol": "研",
        "accent": "blue",
        "description": "论文、课程、实验、知识笔记与研究资料",
    },
    {
        "id": "data_reports",
        "label": "数据与报表",
        "symbol": "表",
        "accent": "green",
        "description": "表格、统计数据、分析报告与可视化结果",
    },
    {
        "id": "business_management",
        "label": "业务与管理",
        "symbol": "业",
        "accent": "amber",
        "description": "客户、销售、运营、财务与管理制度",
    },
    {
        "id": "news_reference",
        "label": "新闻与参考",
        "symbol": "讯",
        "accent": "orange",
        "description": "新闻、网页收藏、外部信源与背景参考",
    },
    {
        "id": "creative_media",
        "label": "创作与素材",
        "symbol": "创",
        "accent": "pink",
        "description": "图片、音视频、文案、设计与创作素材",
    },
    {
        "id": "personal_life",
        "label": "个人与生活",
        "symbol": "个",
        "accent": "teal",
        "description": "个人记录、生活安排与私人资料",
    },
    {
        "id": "system_archive",
        "label": "系统与归档",
        "symbol": "档",
        "accent": "slate",
        "description": "配置、备份、安装包、日志与归档文件",
    },
    {
        "id": "uncategorized",
        "label": "待分类",
        "symbol": "待",
        "accent": "muted",
        "description": "信息不足或尚未完成内容分析的文件",
    },
)

_CATEGORY_BY_ID = {item["id"]: item for item in SEMANTIC_CATEGORIES}
_CATEGORY_ID_BY_LABEL = {item["label"]: item["id"] for item in SEMANTIC_CATEGORIES}

_CATEGORY_KEYWORDS: Dict[str, tuple[str, ...]] = {
    "weekly_reports": (
        "知识周报", "情报周报", "每周简报", "周度报告", "weekly report", "weekly_reports",
    ),
    "project_work": (
        "项目", "需求", "任务", "里程碑", "会议", "纪要", "计划", "排期", "验收", "交付", "方案",
        "project", "requirement", "roadmap", "meeting", "todo",
    ),
    "technology_development": (
        "代码", "开发", "技术", "架构", "接口", "api", "部署", "配置", "数据库", "算法", "模型", "智能体",
        "python", "javascript", "typescript", "vue", "rust", "java", "docker", "server", "client", "sdk",
        "agent", "cli", "skill", "script", "fixture", "test", "tool",
    ),
    "study_research": (
        "研究", "论文", "文献", "实验", "学习", "课程", "教材", "笔记", "综述", "学术", "引用",
        "paper", "research", "arxiv", "survey", "course", "study",
    ),
    "data_reports": (
        "数据", "统计", "报表", "图表", "指标", "分析", "汇总", "清单", "台账", "趋势", "可视化",
        "dataset", "report", "metrics", "statistics", "spreadsheet", "csv", "excel",
    ),
    "business_management": (
        "业务", "客户", "销售", "运营", "市场", "财务", "合同", "采购", "库存", "制度", "管理", "预算",
        "business", "customer", "sales", "finance", "operation", "contract",
    ),
    "news_reference": (
        "新闻", "资讯", "快讯", "时事", "局势", "政策", "经济", "军事", "热点", "媒体", "信源", "参考",
        "news", "article", "source hub", "source_hub", "bilibili", "网页", "链接",
    ),
    "creative_media": (
        "图片", "视频", "音频", "素材", "设计", "插画", "海报", "文案", "脚本", "创作", "配图", "动画",
        "image", "video", "audio", "design", "creative", "media", "gif",
    ),
    "personal_life": (
        "个人", "生活", "旅行", "健康", "家庭", "日记", "消费", "账单", "证件", "简历", "照片",
        "personal", "travel", "health", "diary", "resume",
    ),
    "system_archive": (
        "系统", "日志", "备份", "归档", "安装", "缓存", "导出", "迁移", "恢复", "环境", "依赖",
        "system", "backup", "archive", "log", "config", "manifest", "requirements",
    ),
}

_GENERIC_TAGS = {
    "文件", "文档", "资料", "内容", "信息", "摘要", "总结", "适用", "场景", "可能", "用途", "推测",
    "file", "document", "unknown", "信息不足",
}


def category_catalog() -> List[Dict[str, Any]]:
    return [dict(item) for item in SEMANTIC_CATEGORIES]


def normalize_category_id(value: Any) -> str:
    text = str(value or "").strip()
    if text in _CATEGORY_BY_ID:
        return text
    if text in _CATEGORY_ID_BY_LABEL:
        return _CATEGORY_ID_BY_LABEL[text]
    compact = re.sub(r"[\s/|、，,]+", "", text)
    for label, category_id in _CATEGORY_ID_BY_LABEL.items():
        if compact == re.sub(r"\s+", "", label):
            return category_id
    return ""


def category_label(category_id: Any) -> str:
    normalized = normalize_category_id(category_id) or "uncategorized"
    return str(_CATEGORY_BY_ID.get(normalized, _CATEGORY_BY_ID["uncategorized"])["label"])


def _field_value(text: str, field: str) -> str:
    match = re.search(rf"(?:^|\n)\s*{re.escape(field)}\s*[:：]\s*(.+)", str(text or ""), re.IGNORECASE)
    return str(match.group(1) if match else "").strip()


def _normalize_tags(values: Iterable[Any], *, limit: int = 6) -> List[str]:
    tags: List[str] = []
    seen: set[str] = set()
    for raw in values:
        for part in re.split(r"[,，、;；|/\n]+", str(raw or "")):
            tag = re.sub(r"^[#\-\s]+|[#\-\s]+$", "", part).strip()
            if not tag or len(tag) > 24 or tag.lower() in _GENERIC_TAGS:
                continue
            key = tag.lower()
            if key in seen:
                continue
            seen.add(key)
            tags.append(tag)
            if len(tags) >= limit:
                return tags
    return tags


def classify_file_semantics(
    *,
    file_name: str,
    file_type: str = "",
    summary: str = "",
    content_preview: str = "",
    metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Return a stable content category and compact topic tags.

    A category explicitly set by the user is immutable here. Model-produced
    ``内容分类`` / ``主题标签`` lines are preferred; otherwise a deterministic
    scorer keeps classification available while the model service is offline.
    """

    current = dict(metadata or {})
    normalized_path = str(file_name or "").replace("\\", "/").lstrip("./")
    if normalized_path.startswith("weekly_reports/") or str(current.get("content_kind") or "").strip() == "weekly_report":
        return {
            "semantic_category": "weekly_reports",
            "semantic_category_label": category_label("weekly_reports"),
            "classification_source": "system",
            "classification_confidence": "1.0",
            "classification_version": CLASSIFICATION_VERSION,
            "classification_status": "ready",
            "classified_at": str(current.get("classified_at") or datetime.now().isoformat()),
            "tags": _normalize_tags([*(current.get("tags") or []), "知识周报"]),
        }
    if str(current.get("classification_source") or "").strip() == "manual":
        category_id = normalize_category_id(current.get("semantic_category")) or "uncategorized"
        return {
            "semantic_category": category_id,
            "semantic_category_label": category_label(category_id),
            "classification_source": "manual",
            "classification_confidence": "1.0",
            "classification_version": str(current.get("classification_version") or CLASSIFICATION_VERSION),
            "classification_status": "ready",
            "classified_at": str(current.get("classified_at") or datetime.now().isoformat()),
            "tags": _normalize_tags(current.get("tags") or []),
        }

    generated_by_fallback = str(current.get("summary_generation") or "").strip() == "fallback"
    model_category = "" if generated_by_fallback else normalize_category_id(_field_value(summary, "内容分类"))
    topic_tags = _normalize_tags(
        [
            _field_value(summary, "主题标签"),
            _field_value(summary, "关键词/别名"),
            *(current.get("tags") or []),
        ]
    )
    if model_category:
        return {
            "semantic_category": model_category,
            "semantic_category_label": category_label(model_category),
            "classification_source": "model",
            "classification_confidence": "0.9",
            "classification_version": CLASSIFICATION_VERSION,
            "classification_status": "ready",
            "classified_at": datetime.now().isoformat(),
            "tags": topic_tags,
        }

    raw_file_name = str(file_name or "")
    text = " ".join(
        str(value or "")
        for value in (
            raw_file_name,
            file_type,
            summary,
            content_preview,
            current.get("library_domain"),
            current.get("source_module"),
            current.get("content_kind"),
            current.get("channel"),
        )
    ).lower()
    scores: Dict[str, int] = {category_id: 0 for category_id in _CATEGORY_KEYWORDS}
    matched_terms: Dict[str, List[str]] = {category_id: [] for category_id in _CATEGORY_KEYWORDS}
    for category_id, terms in _CATEGORY_KEYWORDS.items():
        for term in terms:
            if term.lower() in text:
                scores[category_id] += 3 if len(term) >= 3 else 2
                matched_terms[category_id].append(term)

    kind = str(current.get("content_kind") or "").lower()
    domain = str(current.get("library_domain") or "").lower()
    if kind == "news_article" or domain == "topic_news":
        scores["news_reference"] += 12
    elif domain == "source_hub":
        # Source Hub also contains code, papers, videos and reusable assets. Its
        # provenance is only a weak hint; content and file type must win.
        scores["news_reference"] += 1

    normalized_type = str(file_type or "").strip()
    suffix = Path(raw_file_name).suffix.lower()
    code_suffixes = {
        ".py", ".pyi", ".js", ".jsx", ".ts", ".tsx", ".vue", ".java", ".kt", ".kts",
        ".rs", ".go", ".c", ".h", ".cc", ".cpp", ".cs", ".swift", ".rb", ".php",
        ".sh", ".bash", ".zsh", ".ps1", ".bat", ".cmd", ".sql", ".html", ".css",
        ".scss", ".toml", ".yaml", ".yml",
    }
    if normalized_type == "代码文件" or suffix in code_suffixes:
        scores["technology_development"] += 10
    elif normalized_type == "表格":
        scores["data_reports"] += 10
    elif normalized_type in {"图片", "音频", "视频"}:
        scores["creative_media"] += 10
    elif normalized_type == "压缩包":
        scores["system_archive"] += 7

    category_id, winning_score = max(scores.items(), key=lambda item: item[1])
    if winning_score <= 0:
        category_id = "uncategorized"
        confidence = 0.35
    elif winning_score >= 12:
        confidence = 0.86
    elif winning_score >= 7:
        confidence = 0.74
    else:
        confidence = 0.58

    if len(topic_tags) < 6:
        topic_tags = _normalize_tags([*topic_tags, *matched_terms.get(category_id, [])])

    return {
        "semantic_category": category_id,
        "semantic_category_label": category_label(category_id),
        "classification_source": "rule",
        "classification_confidence": f"{confidence:.2f}",
        "classification_version": CLASSIFICATION_VERSION,
        "classification_status": "ready" if category_id != "uncategorized" else "needs_review",
        "classified_at": datetime.now().isoformat(),
        "tags": topic_tags,
    }


def ensure_semantic_metadata(entry: Dict[str, Any]) -> Dict[str, Any]:
    current = dict(entry or {})
    category_id = normalize_category_id(current.get("semantic_category"))
    is_manual = str(current.get("classification_source") or "").strip() == "manual"
    is_current = str(current.get("classification_version") or "").strip() == CLASSIFICATION_VERSION
    status = str(current.get("classification_status") or "").strip()
    if category_id and status in {"ready", "needs_review"} and (is_manual or is_current):
        current["semantic_category"] = category_id
        current["semantic_category_label"] = category_label(category_id)
        return current
    current.update(
        classify_file_semantics(
            file_name=str(current.get("file_path") or current.get("file_name") or ""),
            file_type=str(current.get("file_type") or ""),
            summary=str(current.get("summary") or ""),
            content_preview=str(current.get("content_preview") or ""),
            metadata=current,
        )
    )
    return current

