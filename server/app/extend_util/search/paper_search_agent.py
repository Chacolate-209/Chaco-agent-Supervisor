from __future__ import annotations

import os
import re
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET

import requests


SEMANTIC_SCHOLAR_URL = "https://api.semanticscholar.org/graph/v1/paper/search"
ARXIV_API_URL = "http://export.arxiv.org/api/query"
ATOM_NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "arxiv": "http://arxiv.org/schemas/atom",
}
ARXIV_ID_RE = re.compile(
    r"(?:arxiv\.org/(?:abs|pdf)/|arxiv:)?([a-z\-]+(?:\.[A-Z]{2})?/\d{7}|[0-9]{4}\.[0-9]{4,5})(?:v\d+)?",
    re.IGNORECASE,
)
SEMANTIC_SCHOLAR_FIELDS = ",".join(
    [
        "paperId",
        "title",
        "abstract",
        "url",
        "year",
        "venue",
        "authors",
        "externalIds",
        "openAccessPdf",
        "isOpenAccess",
    ]
)


class PaperSearchAgent:
    def __init__(self, *, timeout_sec: int = 20) -> None:
        self.timeout_sec = max(5, int(timeout_sec))
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": "ChacoPaperSearch/1.0",
                "Accept": "application/json, application/xml, text/xml;q=0.9, */*;q=0.8",
            }
        )

    def run(
        self,
        *,
        task: str,
        context: Optional[Dict[str, Any]] = None,
        config: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        started = time.time()
        plan = self._resolve_plan(task=task, config=dict(config or {}))
        runtime_metadata = self._resolve_runtime_metadata(context)
        query = str(plan.get("query") or "").strip()
        if not query:
            return self._empty_result(message="未提取到可执行的论文检索关键词。", plan=plan, started=started)

        semantic_items, semantic_report = self._search_semantic_scholar(
            query=query,
            limit=int(plan["fetch_limit"]),
            year_from=int(plan["year_from"]),
        )
        arxiv_items, arxiv_report = self._search_arxiv(
            query=query,
            limit=int(plan["fetch_limit"]),
            year_from=int(plan["year_from"]),
        )

        merged_items = self._merge_items(semantic_items + arxiv_items)
        ranked_items = self._rank_items(
            merged_items,
            prefer_open_access=bool(plan["prefer_open_access"]),
        )
        ranked_items = self._annotate_selection_metadata(
            ranked_items,
            max_results=int(plan["max_results"]),
        )
        if bool(plan["must_have_arxiv_id"]):
            ranked_items = [item for item in ranked_items if str(item.get("arxiv_id") or "").strip()]

        top_items = ranked_items[: int(plan["max_results"])]
        download_ready_items = [item for item in top_items if bool(item.get("download_ready"))]
        elapsed_ms = int((time.time() - started) * 1000)
        report_text = self._render_report(
            plan=plan,
            items=top_items,
            semantic_report=semantic_report,
            arxiv_report=arxiv_report,
            elapsed_ms=elapsed_ms,
            runtime_metadata=runtime_metadata,
        )
        message = (
            f"论文检索完成，共整理 {len(top_items)} 条候选结果，"
            f"其中 {len(download_ready_items)} 条可直接下载。"
        )
        if not top_items:
            message = "论文检索完成，但未找到满足条件的候选结果。"

        return {
            "success": bool(top_items),
            "message": message,
            "steps": [
                {
                    "phase": "semantic_scholar_search",
                    "query": query,
                    "status": semantic_report["status"],
                    "result_count": semantic_report["result_count"],
                    "detail": semantic_report["detail"],
                },
                {
                    "phase": "arxiv_search",
                    "query": query,
                    "status": arxiv_report["status"],
                    "result_count": arxiv_report["result_count"],
                    "detail": arxiv_report["detail"],
                },
                {
                    "phase": "merge_rank",
                    "query": query,
                    "status": "ok" if top_items else "no_result",
                    "result_count": len(top_items),
                    "download_ready_count": len(download_ready_items),
                    "elapsed_ms": elapsed_ms,
                },
            ],
            "source": "paper_search",
            "result": {
                "block": {"title": "论文检索结果", "text": report_text},
                "items": top_items,
                "query": query,
                "max_results": int(plan["max_results"]),
                "download_ready_count": len(download_ready_items),
                "downloadable_pdf_urls": [
                    str(item.get("pdf_url") or "").strip()
                    for item in download_ready_items
                    if str(item.get("pdf_url") or "").strip()
                ],
                "runtime_metadata": runtime_metadata,
                "sources": ["semantic_scholar", "arxiv"],
                "elapsed_ms": elapsed_ms,
            },
        }

    def _resolve_plan(self, *, task: str, config: Dict[str, Any]) -> Dict[str, Any]:
        max_results = self._coerce_int(config.get("max_results"), default=8, minimum=1, maximum=20)
        return {
            "query": self._compose_query(task=task, config=config),
            "max_results": max_results,
            "fetch_limit": self._coerce_int(
                config.get("fetch_limit"),
                default=max(16, max_results * 2),
                minimum=max_results,
                maximum=40,
            ),
            "prefer_open_access": self._coerce_bool(config.get("prefer_open_access"), default=True),
            "must_have_arxiv_id": self._coerce_bool(config.get("must_have_arxiv_id"), default=False),
            "year_from": self._coerce_int(config.get("year_from"), default=0, minimum=0, maximum=2100),
            "profile_title": str(config.get("profile_title") or "").strip(),
        }

    def _search_semantic_scholar(
        self,
        *,
        query: str,
        limit: int,
        year_from: int,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        headers: Dict[str, str] = {}
        api_key = str(os.getenv("SEMANTIC_SCHOLAR_API_KEY") or "").strip()
        if api_key:
            headers["x-api-key"] = api_key
        try:
            response = self.session.get(
                SEMANTIC_SCHOLAR_URL,
                params={"query": query, "limit": limit, "fields": SEMANTIC_SCHOLAR_FIELDS},
                headers=headers,
                timeout=self.timeout_sec,
            )
        except Exception as exc:
            return [], {"name": "semantic_scholar", "status": "error", "detail": f"request_failed: {exc}", "result_count": 0}
        if response.status_code != 200:
            return [], {"name": "semantic_scholar", "status": "error", "detail": f"http_{response.status_code}", "result_count": 0}
        try:
            payload = response.json()
        except Exception as exc:
            return [], {"name": "semantic_scholar", "status": "error", "detail": f"invalid_json: {exc}", "result_count": 0}

        items: List[Dict[str, Any]] = []
        for raw_item in payload.get("data") or []:
            normalized = self._normalize_semantic_scholar_item(raw_item)
            if not normalized:
                continue
            year = int(normalized.get("year") or 0)
            if year_from > 0 and year > 0 and year < year_from:
                continue
            items.append(normalized)
        return items, {"name": "semantic_scholar", "status": "ok" if items else "no_result", "detail": "api", "result_count": len(items)}

    def _search_arxiv(
        self,
        *,
        query: str,
        limit: int,
        year_from: int,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        try:
            response = self.session.get(
                ARXIV_API_URL,
                params={
                    "search_query": self._build_arxiv_query(query),
                    "start": 0,
                    "max_results": limit,
                    "sortBy": "relevance",
                    "sortOrder": "descending",
                },
                timeout=self.timeout_sec,
            )
        except Exception as exc:
            return [], {"name": "arxiv", "status": "error", "detail": f"request_failed: {exc}", "result_count": 0}
        if response.status_code != 200:
            return [], {"name": "arxiv", "status": "error", "detail": f"http_{response.status_code}", "result_count": 0}
        try:
            root = ET.fromstring(response.text)
        except Exception as exc:
            return [], {"name": "arxiv", "status": "error", "detail": f"invalid_xml: {exc}", "result_count": 0}

        items: List[Dict[str, Any]] = []
        for entry in root.findall("atom:entry", ATOM_NS):
            normalized = self._normalize_arxiv_item(entry)
            if not normalized:
                continue
            year = int(normalized.get("year") or 0)
            if year_from > 0 and year > 0 and year < year_from:
                continue
            items.append(normalized)
        return items, {"name": "arxiv", "status": "ok" if items else "no_result", "detail": "api", "result_count": len(items)}

    def _normalize_semantic_scholar_item(self, raw_item: Any) -> Optional[Dict[str, Any]]:
        if not isinstance(raw_item, dict):
            return None
        title = self._clean_text(raw_item.get("title"))
        if not title:
            return None

        external_ids = raw_item.get("externalIds") if isinstance(raw_item.get("externalIds"), dict) else {}
        open_access_pdf = raw_item.get("openAccessPdf") if isinstance(raw_item.get("openAccessPdf"), dict) else {}
        paper_url = self._normalize_url(raw_item.get("url"))
        semantic_scholar_url = paper_url if "semanticscholar.org" in paper_url else ""
        open_access_pdf_url = self._normalize_pdf_url(open_access_pdf.get("url"))
        arxiv_id = self._canonicalize_arxiv_id(external_ids.get("ArXiv"))
        if not arxiv_id:
            arxiv_id = self._extract_arxiv_id_from_text(open_access_pdf_url) or self._extract_arxiv_id_from_text(paper_url)
        arxiv_abs_url = self._build_arxiv_abs_url(arxiv_id)
        arxiv_pdf_url = self._build_arxiv_pdf_url(arxiv_id)
        pdf_url = arxiv_pdf_url or open_access_pdf_url

        authors: List[str] = []
        if isinstance(raw_item.get("authors"), list):
            for author in raw_item.get("authors") or []:
                if not isinstance(author, dict):
                    continue
                name = self._clean_text(author.get("name"))
                if name:
                    authors.append(name)

        tags = ["semantic_scholar"]
        if arxiv_id:
            tags.append("arxiv")
        return {
            "title": title,
            "year": self._coerce_int(raw_item.get("year"), default=0, minimum=0, maximum=2100),
            "venue": self._clean_text(raw_item.get("venue")),
            "authors": authors,
            "doi": self._clean_text(external_ids.get("DOI")),
            "arxiv_id": arxiv_id,
            "paper_url": paper_url,
            "semantic_scholar_url": semantic_scholar_url,
            "arxiv_abs_url": arxiv_abs_url,
            "open_access_pdf_url": open_access_pdf_url,
            "arxiv_pdf_url": arxiv_pdf_url,
            "pdf_url": pdf_url,
            "download_route": self._download_route(arxiv_pdf_url=arxiv_pdf_url, pdf_url=pdf_url),
            "download_ready": bool(pdf_url),
            "is_open_access": bool(raw_item.get("isOpenAccess")),
            "snippet": self._truncate(self._clean_text(raw_item.get("abstract")), limit=280),
            "source_tags": tags,
        }

    def _normalize_arxiv_item(self, entry: ET.Element) -> Optional[Dict[str, Any]]:
        title = self._clean_text(entry.findtext("atom:title", default="", namespaces=ATOM_NS))
        if not title:
            return None

        paper_url = self._normalize_url(entry.findtext("atom:id", default="", namespaces=ATOM_NS))
        arxiv_id = self._extract_arxiv_id_from_text(paper_url)
        arxiv_abs_url = self._build_arxiv_abs_url(arxiv_id) or paper_url
        arxiv_pdf_url = ""
        for link in entry.findall("atom:link", ATOM_NS):
            href = self._normalize_url(link.attrib.get("href"))
            title_attr = str(link.attrib.get("title") or "").strip().lower()
            if href and (title_attr == "pdf" or href.endswith(".pdf") or "/pdf/" in href):
                arxiv_pdf_url = href
                break
        if not arxiv_pdf_url:
            arxiv_pdf_url = self._build_arxiv_pdf_url(arxiv_id)

        authors = [
            self._clean_text(node.text)
            for node in entry.findall("atom:author/atom:name", ATOM_NS)
            if self._clean_text(node.text)
        ]
        published_at = self._clean_text(entry.findtext("atom:published", default="", namespaces=ATOM_NS))
        year = 0
        if published_at:
            try:
                year = datetime.fromisoformat(published_at.replace("Z", "+00:00")).year
            except Exception:
                year = 0

        venue = "arXiv"
        primary_category = entry.find("arxiv:primary_category", ATOM_NS)
        if primary_category is not None:
            term = self._clean_text(primary_category.attrib.get("term"))
            if term:
                venue = f"arXiv:{term}"

        doi = self._clean_text(entry.findtext("arxiv:doi", default="", namespaces=ATOM_NS))
        return {
            "title": title,
            "year": year,
            "venue": venue,
            "authors": authors,
            "doi": doi,
            "arxiv_id": arxiv_id,
            "paper_url": arxiv_abs_url,
            "semantic_scholar_url": "",
            "arxiv_abs_url": arxiv_abs_url,
            "open_access_pdf_url": arxiv_pdf_url,
            "arxiv_pdf_url": arxiv_pdf_url,
            "pdf_url": arxiv_pdf_url,
            "download_route": self._download_route(arxiv_pdf_url=arxiv_pdf_url, pdf_url=arxiv_pdf_url),
            "download_ready": bool(arxiv_pdf_url),
            "is_open_access": True,
            "snippet": self._truncate(
                self._clean_text(entry.findtext("atom:summary", default="", namespaces=ATOM_NS)),
                limit=280,
            ),
            "source_tags": ["arxiv"],
        }

    def _merge_items(self, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        merged: Dict[str, Dict[str, Any]] = {}
        for item in items:
            key = self._paper_key(item)
            if not key:
                continue
            if key not in merged:
                base = dict(item)
                base["source_tags"] = self._sorted_tags(item.get("source_tags"))
                base["source"] = "+".join(base["source_tags"])
                merged[key] = base
                continue
            merged[key] = self._merge_one_item(merged[key], item)
        return list(merged.values())

    def _merge_one_item(self, left: Dict[str, Any], right: Dict[str, Any]) -> Dict[str, Any]:
        merged = dict(left)
        for field in (
            "doi",
            "arxiv_id",
            "paper_url",
            "semantic_scholar_url",
            "arxiv_abs_url",
            "open_access_pdf_url",
            "arxiv_pdf_url",
            "pdf_url",
            "venue",
            "snippet",
        ):
            if not str(merged.get(field) or "").strip() and str(right.get(field) or "").strip():
                merged[field] = right.get(field)
        if not int(merged.get("year") or 0) and int(right.get("year") or 0):
            merged["year"] = int(right.get("year") or 0)
        if not merged.get("authors") and right.get("authors"):
            merged["authors"] = list(right.get("authors") or [])
        merged["download_ready"] = bool(merged.get("download_ready")) or bool(right.get("download_ready"))
        merged["is_open_access"] = bool(merged.get("is_open_access")) or bool(right.get("is_open_access"))
        merged_tags = self._sorted_tags(list(merged.get("source_tags") or []) + list(right.get("source_tags") or []))
        merged["source_tags"] = merged_tags
        merged["source"] = "+".join(merged_tags)
        merged["download_route"] = self._download_route(
            arxiv_pdf_url=str(merged.get("arxiv_pdf_url") or "").strip(),
            pdf_url=str(merged.get("pdf_url") or "").strip(),
        )
        return merged

    def _rank_items(self, items: List[Dict[str, Any]], *, prefer_open_access: bool) -> List[Dict[str, Any]]:
        current_year = datetime.now(timezone.utc).year

        def _score(item: Dict[str, Any]) -> Tuple[int, int, int, int, str]:
            score = 0
            if str(item.get("arxiv_id") or "").strip():
                score += 40
            if str(item.get("pdf_url") or "").strip():
                score += 20
            if prefer_open_access and bool(item.get("is_open_access")):
                score += 10
            if str(item.get("doi") or "").strip():
                score += 4
            tags = list(item.get("source_tags") or [])
            if "semantic_scholar" in tags:
                score += 6
            if "arxiv" in tags:
                score += 4
            year = int(item.get("year") or 0)
            if year > 0:
                score += max(0, min(10, year - (current_year - 10)))
            return (
                score,
                1 if bool(item.get("download_ready")) else 0,
                year,
                len(tags),
                str(item.get("title") or "").strip().lower(),
            )

        return sorted(items, key=_score, reverse=True)

    def _annotate_selection_metadata(
        self,
        items: List[Dict[str, Any]],
        *,
        max_results: int,
    ) -> List[Dict[str, Any]]:
        annotated: List[Dict[str, Any]] = []
        core_cutoff = max(1, min(max_results, 5))
        for index, item in enumerate(items, start=1):
            enriched = dict(item)
            has_arxiv = bool(str(enriched.get("arxiv_id") or "").strip())
            has_pdf = bool(str(enriched.get("pdf_url") or "").strip())
            year = int(enriched.get("year") or 0)
            source_tags = list(enriched.get("source_tags") or [])
            if index <= core_cutoff and has_arxiv and has_pdf:
                priority = "High"
            elif index <= max(core_cutoff + 3, 8) and (has_arxiv or has_pdf):
                priority = "Medium"
            else:
                priority = "Low"
            reasons: List[str] = []
            if "semantic_scholar" in source_tags and "arxiv" in source_tags:
                reasons.append("Semantic Scholar 与 arXiv 双源交叉命中")
            if has_arxiv:
                reasons.append("包含 arXiv ID")
            if has_pdf:
                reasons.append("可直接下载 PDF")
            if year >= max(2000, datetime.now(timezone.utc).year - 3):
                reasons.append("年份较新")
            if priority == "High":
                reasons.append("排序靠前，优先进入核心下载集合")
            elif priority == "Medium":
                reasons.append("作为补充候选，建议按需扩展处理")
            else:
                reasons.append("保留为备选候选，当前不优先处理")
            enriched["priority"] = priority
            enriched["selection_rationale"] = "；".join(reasons)
            enriched["selection_rank"] = index
            annotated.append(enriched)
        return annotated

    @staticmethod
    def _resolve_runtime_metadata(context: Optional[Dict[str, Any]]) -> Dict[str, str]:
        runtime_context = context if isinstance(context, dict) else {}
        runtime_meta = runtime_context.get("runtime_metadata") if isinstance(runtime_context.get("runtime_metadata"), dict) else {}
        local_date = str(runtime_meta.get("local_date") or "").strip()
        local_datetime = str(runtime_meta.get("local_datetime") or "").strip()
        timezone_name = str(runtime_meta.get("timezone") or runtime_context.get("timezone") or "UTC").strip() or "UTC"
        cycle_timestamp_utc = str(runtime_meta.get("cycle_timestamp_utc") or "").strip()
        if local_date and local_datetime and cycle_timestamp_utc:
            return {
                "local_date": local_date,
                "local_datetime": local_datetime,
                "timezone": timezone_name,
                "cycle_timestamp_utc": cycle_timestamp_utc,
            }
        now_utc = datetime.now(timezone.utc)
        return {
            "local_date": now_utc.strftime("%Y-%m-%d"),
            "local_datetime": now_utc.strftime("%Y-%m-%d %H:%M:%S"),
            "timezone": timezone_name,
            "cycle_timestamp_utc": now_utc.strftime("%Y-%m-%dT%H:%M:%S%z"),
        }

    def _render_report(
        self,
        *,
        plan: Dict[str, Any],
        items: List[Dict[str, Any]],
        semantic_report: Dict[str, Any],
        arxiv_report: Dict[str, Any],
        elapsed_ms: int,
        runtime_metadata: Dict[str, str],
    ) -> str:
        download_ready_items = [item for item in items if bool(item.get("download_ready"))]
        lines = [
            "# 论文检索结果",
            "",
            "## 运行时元数据",
            f"- 检索时间: {runtime_metadata.get('local_date') or 'unknown'} ({runtime_metadata.get('timezone') or 'UTC'})",
            f"- 检索时间戳(UTC): {runtime_metadata.get('cycle_timestamp_utc') or 'unknown'}",
            "",
            "## 执行过程",
            f"1. 输入关键词: {plan.get('query') or 'unknown'}",
            (
                "2. Semantic Scholar 搜索: "
                f"{semantic_report.get('status')} / {semantic_report.get('result_count', 0)} 条"
                f" / {semantic_report.get('detail') or 'unknown'}"
            ),
            (
                "3. arXiv 搜索: "
                f"{arxiv_report.get('status')} / {arxiv_report.get('result_count', 0)} 条"
                f" / {arxiv_report.get('detail') or 'unknown'}"
            ),
            f"4. 合并去重并排序: {len(items)} 条候选，{len(download_ready_items)} 条可直接下载",
            f"5. 用时: {elapsed_ms} ms",
            "",
            "## 检索配置",
            f"- max_results: {int(plan.get('max_results') or 0)}",
            f"- prefer_open_access: {bool(plan.get('prefer_open_access'))}",
            f"- must_have_arxiv_id: {bool(plan.get('must_have_arxiv_id'))}",
            f"- year_from: {int(plan.get('year_from') or 0) or 'none'}",
            "",
            "## 候选论文",
        ]
        if not items:
            lines.extend(["- 未找到满足条件的论文候选。", "", "## 可下载 PDF URL", "- none"])
            return "\n".join(lines).strip()

        for index, item in enumerate(items, start=1):
            authors = ", ".join(list(item.get("authors") or [])[:6]) or "unknown"
            lines.extend(
                [
                    f"### {index}. {item.get('title') or 'Untitled'}",
                    f"- source: {item.get('source') or 'unknown'}",
                    f"- year: {int(item.get('year') or 0) or 'unknown'}",
                    f"- venue: {item.get('venue') or 'unknown'}",
                    f"- authors: {authors}",
                    f"- DOI: {item.get('doi') or 'unknown'}",
                    f"- arXiv ID: {item.get('arxiv_id') or 'unknown'}",
                    f"- priority: {item.get('priority') or 'unknown'}",
                    f"- selection_rationale: {item.get('selection_rationale') or 'unknown'}",
                    f"- paper_url: {item.get('paper_url') or 'unknown'}",
                ]
            )
            if str(item.get("semantic_scholar_url") or "").strip():
                lines.append(f"- semantic_scholar_url: {item.get('semantic_scholar_url')}")
            if str(item.get("arxiv_abs_url") or "").strip():
                lines.append(f"- arxiv_abs_url: {item.get('arxiv_abs_url')}")
            lines.extend(
                [
                    f"- pdf_url: {item.get('pdf_url') or 'unknown'}",
                    f"- download_route: {item.get('download_route') or 'none'}",
                    f"- download_ready: {bool(item.get('download_ready'))}",
                ]
            )
            if str(item.get("snippet") or "").strip():
                lines.append(f"- snippet: {item.get('snippet')}")
            lines.append("")

        lines.append("## 可下载 PDF URL")
        if not download_ready_items:
            lines.append("- none")
        else:
            for index, item in enumerate(download_ready_items, start=1):
                lines.append(
                    f"{index}. {item.get('title') or 'Untitled'} | "
                    f"{item.get('arxiv_id') or 'unknown'} | {item.get('pdf_url') or 'unknown'}"
                )
        return "\n".join(lines).strip()

    def _empty_result(self, *, message: str, plan: Dict[str, Any], started: float) -> Dict[str, Any]:
        elapsed_ms = int((time.time() - started) * 1000)
        return {
            "success": False,
            "message": message,
            "steps": [
                {
                    "phase": "paper_search",
                    "status": "no_query",
                    "query": str(plan.get("query") or "").strip(),
                    "elapsed_ms": elapsed_ms,
                }
            ],
            "source": "paper_search",
            "result": {
                "block": {"title": "论文检索结果", "text": "# 论文检索结果\n\n- 未提取到可执行的论文检索关键词。"},
                "items": [],
                "query": str(plan.get("query") or "").strip(),
                "max_results": int(plan.get("max_results") or 8),
                "download_ready_count": 0,
                "downloadable_pdf_urls": [],
                "sources": ["semantic_scholar", "arxiv"],
                "elapsed_ms": elapsed_ms,
            },
        }

    @staticmethod
    def _normalize_query(value: Any) -> str:
        return re.sub(r"\s+", " ", str(value or "").strip())[:300].strip()

    @classmethod
    def _compose_query(cls, *, task: str, config: Dict[str, Any]) -> str:
        base = cls._normalize_query(task)
        query_hint = cls._normalize_query(config.get("query_hint"))
        if not query_hint:
            return base
        if not base:
            return query_hint[:300]
        if query_hint.lower() in base.lower():
            return base
        return cls._normalize_query(f"{base} {query_hint}")

    @staticmethod
    def _clean_text(value: Any) -> str:
        return re.sub(r"\s+", " ", str(value or "").strip()).strip()

    @staticmethod
    def _normalize_url(value: Any) -> str:
        text = str(value or "").strip()
        return text if text.startswith(("http://", "https://")) else ""

    @staticmethod
    def _normalize_pdf_url(value: Any) -> str:
        text = str(value or "").strip()
        if not text.startswith(("http://", "https://")):
            return ""
        lowered = text.lower()
        return text if lowered.endswith(".pdf") or "/pdf/" in lowered else ""

    @classmethod
    def _canonicalize_arxiv_id(cls, value: Any) -> str:
        match = ARXIV_ID_RE.search(str(value or "").strip())
        return str(match.group(1) or "").strip() if match else ""

    @classmethod
    def _extract_arxiv_id_from_text(cls, value: Any) -> str:
        return cls._canonicalize_arxiv_id(value)

    @staticmethod
    def _build_arxiv_abs_url(arxiv_id: str) -> str:
        text = str(arxiv_id or "").strip()
        return f"https://arxiv.org/abs/{text}" if text else ""

    @staticmethod
    def _build_arxiv_pdf_url(arxiv_id: str) -> str:
        text = str(arxiv_id or "").strip()
        return f"https://arxiv.org/pdf/{text}.pdf" if text else ""

    @staticmethod
    def _download_route(*, arxiv_pdf_url: str, pdf_url: str) -> str:
        if str(arxiv_pdf_url or "").strip():
            return "arxiv"
        if str(pdf_url or "").strip():
            return "open_access_pdf"
        return "none"

    @staticmethod
    def _truncate(value: Any, *, limit: int = 240) -> str:
        text = str(value or "").strip()
        if len(text) <= limit:
            return text
        return text[:limit].rstrip() + "..."

    @classmethod
    def _paper_key(cls, item: Dict[str, Any]) -> str:
        doi = str(item.get("doi") or "").strip().lower()
        if doi:
            return f"doi:{doi}"
        arxiv_id = str(item.get("arxiv_id") or "").strip().lower()
        if arxiv_id:
            return f"arxiv:{arxiv_id}"
        title = str(item.get("title") or "").strip().lower()
        title = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", title)
        return f"title:{title[:160]}" if title else ""

    @staticmethod
    def _sorted_tags(values: Any) -> List[str]:
        order = {"semantic_scholar": 0, "arxiv": 1}
        out: List[str] = []
        seen: set[str] = set()
        for item in values or []:
            text = str(item or "").strip()
            if not text or text in seen:
                continue
            seen.add(text)
            out.append(text)
        out.sort(key=lambda item: (order.get(item, 99), item))
        return out

    @classmethod
    def _build_arxiv_query(cls, query: str) -> str:
        tokens = [token for token in re.split(r"\s+", str(query or "").strip()) if token]
        if not tokens:
            return 'all:""'
        if len(tokens) == 1:
            return f'all:"{tokens[0]}"'
        return " AND ".join([f'all:"{token}"' for token in tokens[:5]])

    @staticmethod
    def _coerce_bool(value: Any, *, default: bool) -> bool:
        if isinstance(value, bool):
            return value
        if value is None:
            return default
        text = str(value).strip().lower()
        if text in {"1", "true", "yes", "on"}:
            return True
        if text in {"0", "false", "no", "off"}:
            return False
        return default

    @staticmethod
    def _coerce_int(value: Any, *, default: int, minimum: int, maximum: int) -> int:
        try:
            parsed = int(value)
        except Exception:
            parsed = default
        if parsed < minimum:
            return minimum
        if parsed > maximum:
            return maximum
        return parsed


paper_search_agent = PaperSearchAgent()
