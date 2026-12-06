from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Dict, List, Tuple

from .models import DailyTopicReport, EntityDayRecord, NewsArticle, NewsEventCluster, TopicProfile
from .text_utils import date_key, isoformat_utc, stable_id


@dataclass
class ReportOutput:
    report: DailyTopicReport
    markdown: str


class DailyReportGenerator:
    def generate(
        self,
        *,
        profile: TopicProfile,
        articles: List[NewsArticle],
        clusters: List[NewsEventCluster],
        entity_records: List[EntityDayRecord],
        report_date: str = "",
        window_start_at: str = "",
        window_end_at: str = "",
    ) -> ReportOutput:
        generated_at = isoformat_utc(datetime.now(timezone.utc))
        resolved_date = report_date or _resolve_report_date(articles, window_end_at)
        report_id = stable_id("topic-news-report", profile.profile_id, resolved_date, generated_at)
        ordered_clusters = sorted(
            clusters,
            key=lambda item: (
                -float(getattr(item, "personalization_score", 0.0) or 0.0),
                -float(item.importance_score or 0.0),
                item.first_published_at or "",
            ),
        )
        key_signals = [self._cluster_signal(cluster) for cluster in ordered_clusters[:10]]
        headline_summary = self._headline_summary(profile, articles, ordered_clusters)
        risks = self._risks(articles, ordered_clusters)
        followups = self._followups(ordered_clusters)
        model_report_status = ""
        model_report_error = ""
        model_markdown = ""
        if _model_report_enabled(profile):
            model_markdown, model_report_status, model_report_error = _generate_model_markdown(
                profile=profile,
                articles=articles,
                clusters=ordered_clusters,
                entity_records=entity_records,
                report_date=resolved_date,
                window_start_at=window_start_at,
                window_end_at=window_end_at,
            )
            if model_markdown:
                headline_summary = _extract_summary(model_markdown) or headline_summary
                risks = _extract_section_items(model_markdown, "风险") or risks
                followups = (
                    _extract_section_items(model_markdown, "后续关注")
                    or _extract_section_items(model_markdown, "后续跟踪")
                    or followups
                )
        report = DailyTopicReport(
            report_id=report_id,
            profile_id=profile.profile_id,
            report_date=resolved_date,
            generated_at=generated_at,
            output_language="zh-CN",
            language_instruction=_CHINESE_REPORT_INSTRUCTION,
            window_start_at=window_start_at,
            window_end_at=window_end_at,
            headline_summary=headline_summary,
            key_signals=key_signals,
            clusters=[cluster.to_dict() for cluster in ordered_clusters],
            risks=risks,
            followups=followups,
            report_method="model" if model_markdown else "rule",
            model_report_status=model_report_status,
            model_report_error=model_report_error,
            model_report_excerpt=model_markdown[:1200],
        )
        markdown = model_markdown or self._render_markdown(profile, report, entity_records)
        return ReportOutput(report=report, markdown=markdown)

    @staticmethod
    def _headline_summary(
        profile: TopicProfile,
        articles: List[NewsArticle],
        clusters: List[NewsEventCluster],
    ) -> str:
        if not articles:
            return f"{profile.name} 本窗口未采集到符合实时性要求的新闻。"
        return (
            f"{profile.name} 本窗口采集到 {len(articles)} 篇有效文章，"
            f"聚合为 {len(clusters)} 个事件簇。"
        )

    @staticmethod
    def _cluster_signal(cluster: NewsEventCluster) -> Dict[str, object]:
        return {
            "cluster_id": cluster.cluster_id,
            "title": cluster.primary_title,
            "importance_score": cluster.importance_score,
            "confidence_score": cluster.confidence_score,
            "personalization_score": getattr(cluster, "personalization_score", 0.0) or 0.0,
            "reasons": list(getattr(cluster, "reasons", None) or [])[:6],
            "source_count": cluster.source_count,
            "article_count": len(cluster.article_ids),
            "entities": [
                str(item.get("canonical_name") or item.get("entity_name") or "")
                for item in cluster.entity_mentions[:8]
            ],
            "evidence_refs": list(cluster.evidence_refs),
        }

    @staticmethod
    def _risks(articles: List[NewsArticle], clusters: List[NewsEventCluster]) -> List[str]:
        risks: List[str] = []
        if not articles:
            risks.append("本窗口没有可用文章，可能是来源不可用、时间窗口过窄或过滤条件过严。")
        single_source = [cluster.primary_title for cluster in clusters if cluster.source_count <= 1]
        if single_source:
            risks.append(f"{len(single_source)} 个事件簇只有单一来源，需要人工复核可信度。")
        return risks

    @staticmethod
    def _followups(clusters: List[NewsEventCluster]) -> List[str]:
        return [cluster.primary_title for cluster in clusters[:5]]

    @staticmethod
    def _render_markdown(
        profile: TopicProfile,
        report: DailyTopicReport,
        entity_records: List[EntityDayRecord],
    ) -> str:
        lines: List[str] = [
            f"# {profile.name} - {report.report_date}",
            "",
            f"> 语言要求：{report.language_instruction}",
            "",
            "## 摘要",
            "",
            report.headline_summary,
            "",
            "## 关键信号",
            "",
        ]
        if not report.key_signals:
            lines.append("- 本窗口没有可用事件。")
        for signal in report.key_signals:
            entities = ", ".join([x for x in signal.get("entities", []) if x]) or "无"
            evidence = ", ".join(signal.get("evidence_refs", [])) or "无"
            lines.extend(
                [
                    f"- {signal.get('title')}",
                    f"  - 推荐分：{signal.get('personalization_score')}；重要性：{signal.get('importance_score')}；置信度：{signal.get('confidence_score')}",
                    f"  - 来源数：{signal.get('source_count')}；文章数：{signal.get('article_count')}",
                    f"  - 相关实体：{entities}",
                    f"  - 推荐理由：{', '.join(signal.get('reasons') or []) or '无'}",
                    f"  - 证据：{evidence}",
                ]
            )
        lines.extend(["", "## 实体日期索引", ""])
        if not entity_records:
            lines.append("- 暂无实体索引记录。")
        for record in entity_records[:30]:
            lines.append(
                f"- {record.date} | {record.entity_name} | 文章 {len(record.article_ids)} | "
                f"事件 {len(record.cluster_ids)} | 来源 {record.source_count}"
            )
        lines.extend(["", "## 风险", ""])
        if not report.risks:
            lines.append("- 暂无自动识别风险。")
        else:
            lines.extend(f"- {item}" for item in report.risks)
        lines.extend(["", "## 后续关注", ""])
        if not report.followups:
            lines.append("- 暂无后续关注项。")
        else:
            lines.extend(f"- {item}" for item in report.followups)
        lines.append("")
        return "\n".join(lines)


def _resolve_report_date(articles: List[NewsArticle], window_end_at: str) -> str:
    if window_end_at:
        day = date_key(window_end_at)
        if day:
            return day
    for article in articles:
        day = date_key(article.published_at)
        if day:
            return day
    return datetime.now(timezone.utc).date().isoformat()


_CHINESE_REPORT_INSTRUCTION = "报告正文使用中文；新闻标题、来源名称和专有名词可保留原文。"


def _model_report_enabled(profile: TopicProfile) -> bool:
    policy = dict(profile.source_policy or {})
    value = policy.get("model_report_enabled", False)
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "y", "on"}


def _generate_model_markdown(
    *,
    profile: TopicProfile,
    articles: List[NewsArticle],
    clusters: List[NewsEventCluster],
    entity_records: List[EntityDayRecord],
    report_date: str,
    window_start_at: str,
    window_end_at: str,
) -> Tuple[str, str, str]:
    if not articles:
        return "", "skipped", "no_articles"
    try:
        from server.app.core_tool.core.chat_llm import Chat_llm_raw
    except Exception as exc:
        return "", "failed", f"llm_unavailable:{exc}"

    prompt = (
        "你是专题新闻日报分析员。请基于给定的已采集新闻资料生成中文日报，"
        "不要编造未给出的事实。新闻标题、来源名称和专有名词可以保留原文。\n"
        "输出必须是 Markdown，结构固定为：\n"
        "# {关注组名称} - {日期}\n"
        "## 摘要\n"
        "## 关键信号\n"
        "## 风险\n"
        "## 后续关注\n"
        "要求：摘要用 1 段中文；关键信号按事件簇写，包含来源数、文章数和证据编号；"
        "风险关注单一来源、信息不确定性和可能需要复核的点；后续关注给出可跟踪事项。"
    )
    message = _build_model_report_context(
        profile=profile,
        articles=articles,
        clusters=clusters,
        entity_records=entity_records,
        report_date=report_date,
        window_start_at=window_start_at,
        window_end_at=window_end_at,
    )
    response = str(Chat_llm_raw(message=message, prompt=prompt, flag=0) or "").strip()
    if not response:
        return "", "failed", "empty_response"
    if response.startswith("LLM API密钥未配置") or response.startswith("LLM服务调用失败"):
        return "", "failed", response[:500]
    markdown = _strip_code_fence(response)
    if "## 摘要" not in markdown:
        markdown = f"# {profile.name} - {report_date}\n\n## 摘要\n\n{markdown}"
    return markdown, "completed", ""


def _build_model_report_context(
    *,
    profile: TopicProfile,
    articles: List[NewsArticle],
    clusters: List[NewsEventCluster],
    entity_records: List[EntityDayRecord],
    report_date: str,
    window_start_at: str,
    window_end_at: str,
) -> str:
    article_map = {article.article_id: article for article in articles}
    lines: List[str] = [
        f"关注组：{profile.name}",
        f"关注组 ID：{profile.profile_id}",
        f"日期：{report_date}",
        f"时间窗口：{window_start_at or '-'} 至 {window_end_at or '-'}",
        f"目标主题：{'；'.join(profile.target_topics or [])}",
        f"关键词：{'；'.join(profile.keywords or [])}",
        "",
        "事件簇：",
    ]
    for idx, cluster in enumerate(clusters[:12], 1):
        cluster_articles = [article_map[item] for item in cluster.article_ids if item in article_map]
        entity_names = [
            str(item.get("canonical_name") or item.get("entity_name") or "").strip()
            for item in cluster.entity_mentions[:8]
            if isinstance(item, dict)
        ]
        lines.extend(
            [
                f"[E{idx}] {cluster.primary_title}",
                f"- cluster_id: {cluster.cluster_id}",
                f"- importance: {cluster.importance_score}; confidence: {cluster.confidence_score}",
                f"- sources: {', '.join(cluster.sources)}",
                f"- article_count: {len(cluster.article_ids)}",
                f"- entities: {', '.join([name for name in entity_names if name])}",
            ]
        )
        for article in cluster_articles[:5]:
            excerpt = article.full_text_excerpt or article.content_excerpt or article.snippet
            lines.append(
                f"  - [{article.article_id}] {article.title} | {article.source} | "
                f"{article.published_at} | {article.url} | {str(excerpt or '')[:700]}"
            )
    if entity_records:
        lines.extend(["", "高频实体："])
        for record in entity_records[:20]:
            lines.append(
                f"- {record.entity_name} | {record.date} | 文章 {len(record.article_ids)} | "
                f"事件 {len(record.cluster_ids)} | 来源 {record.source_count}"
            )
    return "\n".join(lines)[:30000]


def _strip_code_fence(text: str) -> str:
    value = str(text or "").strip()
    match = re.fullmatch(r"```(?:markdown|md)?\s*([\s\S]*?)\s*```", value, re.IGNORECASE)
    return match.group(1).strip() if match else value


def _extract_summary(markdown: str) -> str:
    section = _extract_section(markdown, "摘要")
    if not section:
        return ""
    lines = [line.strip(" -\t") for line in section.splitlines() if line.strip()]
    return lines[0][:1000] if lines else ""


def _extract_section_items(markdown: str, title: str) -> List[str]:
    section = _extract_section(markdown, title)
    if not section:
        return []
    out: List[str] = []
    for line in section.splitlines():
        text = line.strip()
        if text.startswith(("-", "*")):
            item = text.lstrip("-* ").strip()
            if item:
                out.append(item[:500])
    return out[:12]


def _extract_section(markdown: str, title: str) -> str:
    pattern = re.compile(rf"^##\s+{re.escape(title)}\s*$", re.MULTILINE)
    match = pattern.search(markdown or "")
    if not match:
        return ""
    start = match.end()
    next_match = re.search(r"^##\s+", markdown[start:], re.MULTILINE)
    end = start + next_match.start() if next_match else len(markdown)
    return markdown[start:end].strip()
