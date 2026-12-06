from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

from .kb_bridge import news_kb_id
from .storage import TopicNewsStorage
from .text_utils import mixed_tokens, overlap_ratio, text_similarity

_GENERIC_QUERY_TOKENS = {"ai", "artificial", "intelligence", "news", "latest", "update", "updates"}


@dataclass
class NewsFocusSearchResult:
    results: List[Dict[str, Any]] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {"results": list(self.results), "warnings": list(self.warnings)}


class NewsFocusSearchService:
    def __init__(self, storage: TopicNewsStorage | None = None, kb_store: Any | None = None) -> None:
        self.storage = storage or TopicNewsStorage()
        self.kb_store = kb_store

    def search(
        self,
        *,
        query: str = "",
        profile_id: str = "",
        entity: str = "",
        date: str = "",
        kb_id: str = "",
        top_k: int = 10,
        include_vector: bool = True,
        include_details: bool = False,
        detail_char_limit: int = 3500,
        detail_file_limit: int = 6,
    ) -> NewsFocusSearchResult:
        warnings: List[str] = []
        exact = self._search_exports(
            profile_id=profile_id,
            entity=entity,
            date=date,
            query=query,
            limit=max(1, int(top_k)),
        )
        vector_results: List[Dict[str, Any]] = []
        if include_vector and query:
            try:
                vector_results = self._search_vector(
                    query=query,
                    profile_id=profile_id,
                    kb_id=kb_id,
                    top_k=max(1, int(top_k)),
                )
            except Exception as exc:
                warnings.append(f"vector_search_failed:{exc}")
        results = _merge_results(exact, vector_results, limit=max(1, int(top_k)))
        if include_details:
            results = _attach_detail_files(
                results,
                self.storage,
                detail_char_limit=detail_char_limit,
                detail_file_limit=detail_file_limit,
            )
        return NewsFocusSearchResult(results=results, warnings=warnings)

    def _search_exports(
        self,
        *,
        profile_id: str,
        entity: str,
        date: str,
        query: str,
        limit: int,
    ) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        seen: set[str] = set()
        for export_dir in self._iter_export_dirs(profile_id=profile_id, date=date):
            bundle = _load_export_bundle(export_dir)
            if not bundle:
                continue
            entity_rows = bundle["entities"]
            for row in entity_rows:
                if date and str(row.get("date") or "") != date:
                    continue
                if not _entity_matches(row, entity):
                    continue
                article_ids = [str(item) for item in (row.get("article_ids") or [])]
                cluster_ids = [str(item) for item in (row.get("cluster_ids") or [])]
                articles = [bundle["article_map"][item] for item in article_ids if item in bundle["article_map"]]
                clusters = [bundle["cluster_map"][item] for item in cluster_ids if item in bundle["cluster_map"]]
                text = _entity_result_text(row, articles, clusters)
                entity_name_score = _entity_name_query_score(query, row) if query else 0.0
                text_score = _query_score(query, text) if query else 0.0
                if query and max(entity_name_score, text_score) < _minimum_query_score(query) and not entity:
                    continue
                if entity:
                    score = 2.4 + entity_name_score
                elif query and entity_name_score >= _minimum_query_score(query):
                    score = 1.8 + entity_name_score
                elif query:
                    score = 1.15 + text_score
                else:
                    score = 2.0
                key = f"entity:{bundle['profile_id']}:{row.get('date') or bundle['date']}:{row.get('entity_name') or ''}"
                if key in seen:
                    continue
                seen.add(key)
                out.append(
                    {
                        "source_layer": "topic_news_entity_day",
                        "score": round(score, 3),
                        "profile_id": bundle["profile_id"],
                        "date": row.get("date") or bundle["date"],
                        "entity": row.get("entity_name") or "",
                        "text": text,
                        "articles": articles,
                        "clusters": clusters,
                        "source_file_paths": _collect_paths(articles, clusters, "local_file_path"),
                        "source_markdown_paths": _collect_paths(articles, clusters, "local_markdown_path"),
                    }
                )
            for result in _article_results(bundle, query=query, entity=entity, date=date):
                key = f"article:{result.get('article_id')}"
                if key in seen:
                    continue
                seen.add(key)
                out.append(result)
            for result in _cluster_results(bundle, query=query, entity=entity, date=date):
                key = f"cluster:{result.get('cluster_id')}"
                if key in seen:
                    continue
                seen.add(key)
                out.append(result)
            out.sort(key=lambda item: float(item.get("score") or 0.0), reverse=True)
        out.sort(key=lambda item: float(item.get("score") or 0.0), reverse=True)
        return out[:limit]

    def _search_vector(self, *, query: str, profile_id: str, kb_id: str, top_k: int) -> List[Dict[str, Any]]:
        kb_store = self.kb_store or _load_kb_store()
        if kb_store is None:
            return []
        target_kb = kb_id or (news_kb_id(profile_id) if profile_id else "")
        if not target_kb:
            return []
        rows = kb_store.search_across_knowledge_bases([target_kb], query, top_k=top_k)
        out: List[Dict[str, Any]] = []
        for row in rows or []:
            item = dict(row)
            tags = _parse_extra_tags(item.get("extra_tags"))
            base_score = float(item.get("weighted_similarity") or item.get("similarity") or 0.0)
            item["source_layer"] = "topic_news_kb"
            item["score"] = round(base_score * _vector_doc_type_weight(str(tags.get("doc_type") or "")), 4)
            item["doc_type"] = tags.get("doc_type") or ""
            item["profile_id"] = tags.get("profile_id") or profile_id
            item["date"] = tags.get("date") or ""
            item["cluster_id"] = tags.get("cluster_id") or ""
            item["article_ids"] = tags.get("article_ids") or []
            item["source_urls"] = tags.get("source_urls") or []
            item["source_file_paths"] = tags.get("source_file_paths") or []
            item["source_markdown_paths"] = tags.get("source_markdown_paths") or []
            item["cluster_file_path"] = tags.get("cluster_file_path") or ""
            item["cluster_markdown_path"] = tags.get("cluster_markdown_path") or ""
            out.append(item)
        out.sort(key=lambda item: float(item.get("score") or 0.0), reverse=True)
        return out

    def _iter_export_dirs(self, *, profile_id: str, date: str) -> List[Path]:
        root = self.storage.exports_dir
        if not root.exists():
            return []
        profile_dirs = [root / profile_id] if profile_id else [path for path in root.iterdir() if path.is_dir()]
        out: List[Path] = []
        for profile_dir in profile_dirs:
            if not profile_dir.exists() or not profile_dir.is_dir():
                continue
            if date:
                candidate = profile_dir / date
                if candidate.exists() and candidate.is_dir():
                    out.append(candidate)
                out.extend([path for path in profile_dir.iterdir() if path.is_dir() and path != candidate])
                continue
            out.extend([path for path in profile_dir.iterdir() if path.is_dir()])
        return sorted(out, key=lambda path: str(path), reverse=True)


def _load_kb_store() -> Any | None:
    try:
        from server.app.core_tool.core.main_manager.vector_store import knowledge_base_store

        return knowledge_base_store
    except Exception:
        return None


def _merge_results(exact: List[Dict[str, Any]], vector_results: List[Dict[str, Any]], *, limit: int) -> List[Dict[str, Any]]:
    ranked_exact = sorted(exact or [], key=lambda item: float(item.get("score") or 0.0), reverse=True)
    ranked_vector = sorted(vector_results or [], key=lambda item: float(item.get("score") or 0.0), reverse=True)
    pinned: List[Dict[str, Any]] = []
    if not ranked_vector:
        return ranked_exact[:limit]
    if not ranked_exact:
        return ranked_vector[:limit]

    best_exact = ranked_exact[0] if ranked_exact else None
    entity_day = next((item for item in ranked_exact if str(item.get("source_layer") or "") == "topic_news_entity_day"), None)
    if best_exact is not None:
        pinned.append(best_exact)
    if entity_day is not None and entity_day is not best_exact:
        entity_score = float(entity_day.get("score") or 0.0)
        best_score = float((best_exact or {}).get("score") or 0.0)
        if entity_score >= best_score * 0.95:
            pinned.append(entity_day)
    pinned.append(ranked_vector[0])

    merged: List[Dict[str, Any]] = []
    seen = set()
    for item in pinned + ranked_exact + ranked_vector:
        key = _result_key(item)
        if key in seen:
            continue
        seen.add(key)
        merged.append(item)
        if len(merged) >= limit:
            break
    if limit <= 0:
        return []
    return merged[:limit]


def _result_key(item: Dict[str, Any]) -> str:
    for field in ("article_id", "cluster_id", "chunk_id"):
        value = str(item.get(field) or "").strip()
        if value:
            return f"{item.get('source_layer')}:{field}:{value}"
    return f"{item.get('source_layer')}:{item.get('profile_id')}:{item.get('date')}:{item.get('entity')}:{item.get('text')}"


def _attach_detail_files(
    results: List[Dict[str, Any]],
    storage: TopicNewsStorage,
    *,
    detail_char_limit: int,
    detail_file_limit: int,
) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    read_count = 0
    max_files = max(0, int(detail_file_limit))
    per_file_chars = max(500, min(int(detail_char_limit), 12000))
    for item in results or []:
        row = dict(item) if isinstance(item, dict) else {}
        detail_files: List[Dict[str, Any]] = []
        for path_text in _detail_candidate_paths(row):
            if max_files and read_count >= max_files:
                break
            detail = _read_detail_file(path_text, storage, char_limit=per_file_chars)
            if not detail:
                continue
            detail_files.append(detail)
            read_count += 1
            if len(detail_files) >= 2:
                break
        if detail_files:
            row["detail_files"] = detail_files
            row["detail_text"] = "\n\n".join(
                f"File: {detail['path']}\n{detail['content']}" for detail in detail_files
            )
        out.append(row)
    return out


def _detail_candidate_paths(item: Dict[str, Any]) -> List[str]:
    values: List[str] = []
    for key in (
        "cluster_markdown_path",
        "source_markdown_path",
        "source_markdown_paths",
        "cluster_file_path",
        "source_file_path",
        "source_file_paths",
        "source_file",
    ):
        values.extend(_path_values(item.get(key)))
    for article in item.get("articles") or []:
        if not isinstance(article, dict):
            continue
        for key in ("source_markdown_path", "local_markdown_path", "source_file_path", "local_file_path", "source_file"):
            values.extend(_path_values(article.get(key)))
    for key in ("article_markdown_paths", "article_file_paths"):
        cluster = item.get("cluster") if isinstance(item.get("cluster"), dict) else {}
        values.extend(_path_values(cluster.get(key)))
    return _dedupe_paths(values)


def _path_values(value: Any) -> List[str]:
    if isinstance(value, list):
        return [str(item or "").strip() for item in value if str(item or "").strip()]
    text = str(value or "").strip()
    return [text] if text else []


def _dedupe_paths(values: List[str]) -> List[str]:
    out: List[str] = []
    seen: set[str] = set()
    for value in values:
        text = str(value or "").strip()
        if not text:
            continue
        key = text.replace("\\", "/").lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(text)
    return out


def _read_detail_file(path_text: str, storage: TopicNewsStorage, *, char_limit: int) -> Dict[str, Any]:
    text = str(path_text or "").strip()
    if not text:
        return {}
    root = storage.data_dir.resolve()
    candidate = Path(text)
    if not candidate.is_absolute():
        candidate = root / text
    try:
        resolved = candidate.resolve()
        rel_path = resolved.relative_to(root).as_posix()
    except Exception:
        return {}
    if not resolved.is_file():
        return {}
    if resolved.suffix.lower() not in {".md", ".json", ".jsonl", ".txt"}:
        return {}
    try:
        content = resolved.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return {}
    truncated = len(content) > char_limit
    if truncated:
        content = content[:char_limit].rstrip()
    return {
        "path": rel_path,
        "absolute_path": str(resolved),
        "content": content,
        "truncated": truncated,
    }


def _parse_extra_tags(value: Any) -> Dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    try:
        loaded = json.loads(str(value or "{}"))
    except Exception:
        return {}
    return dict(loaded) if isinstance(loaded, dict) else {}


def _vector_doc_type_weight(doc_type: str) -> float:
    if doc_type == "event_cluster":
        return 1.15
    if doc_type == "entity_day":
        return 1.0
    if doc_type == "report_summary":
        return 0.55
    return 0.9


def _load_export_bundle(export_dir: Path) -> Dict[str, Any]:
    manifest = _read_json(export_dir / "manifest.json")
    if not manifest:
        return {}
    files = manifest.get("files") if isinstance(manifest.get("files"), dict) else {}
    articles = _read_jsonl(export_dir / str(files.get("articles") or "articles.jsonl"))
    clusters = _read_json(export_dir / str(files.get("clusters") or "clusters.json"))
    entities = _read_jsonl(export_dir / str(files.get("entities") or "entities.jsonl"))
    if not isinstance(clusters, list):
        clusters = []
    return {
        "profile_id": str(manifest.get("profile_id") or export_dir.parent.name),
        "date": str(manifest.get("date") or export_dir.name),
        "article_map": {str(item.get("article_id") or ""): item for item in articles if isinstance(item, dict)},
        "cluster_map": {str(item.get("cluster_id") or ""): item for item in clusters if isinstance(item, dict)},
        "entities": entities,
    }


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _read_jsonl(path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            text = line.strip()
            if not text:
                continue
            loaded = json.loads(text)
            if isinstance(loaded, dict):
                rows.append(loaded)
    except Exception:
        return []
    return rows


def _entity_matches(row: Dict[str, Any], entity: str) -> bool:
    if not entity:
        return True
    left = str(row.get("entity_name") or "").strip().lower()
    right = str(entity or "").strip().lower()
    if left == right:
        return True
    aliases = row.get("aliases") if isinstance(row.get("aliases"), list) else []
    return any(str(alias or "").strip().lower() == right for alias in aliases)


def _entity_result_text(
    row: Dict[str, Any],
    articles: List[Dict[str, Any]],
    clusters: List[Dict[str, Any]],
) -> str:
    titles = [str(item.get("title") or "").strip() for item in articles if item.get("title")]
    cluster_titles = [str(item.get("primary_title") or "").strip() for item in clusters if item.get("primary_title")]
    return (
        f"实体：{row.get('entity_name') or ''}\n"
        f"日期：{row.get('date') or ''}\n"
        f"文章数：{len(articles)}；事件数：{len(clusters)}\n"
        f"事件：{'；'.join(cluster_titles)}\n"
        f"文章：{'；'.join(titles)}"
    ).strip()


def _article_results(bundle: Dict[str, Any], *, query: str, entity: str, date: str) -> List[Dict[str, Any]]:
    if not query and not entity:
        return []
    out: List[Dict[str, Any]] = []
    query_text = str(query or "").strip()
    for article in bundle["article_map"].values():
        if date and not _article_on_date(article, date):
            continue
        article_entity_names = _article_entity_names(article)
        if entity and str(entity).strip().lower() not in {name.lower() for name in article_entity_names}:
            continue
        text = _article_text(article)
        score = _query_score(query_text, _article_score_text(article))
        if query_text and score < _minimum_query_score(query_text):
            continue
        out.append(
            {
                "source_layer": "topic_news_article",
                "score": round(1.0 + score, 3),
                "profile_id": bundle["profile_id"],
                "date": bundle["date"],
                "article_id": article.get("article_id") or "",
                "title": article.get("title") or "",
                "source": article.get("source") or "",
                "published_at": article.get("published_at") or "",
                "url": article.get("url") or "",
                "source_file_path": article.get("local_file_path") or "",
                "source_markdown_path": article.get("local_markdown_path") or "",
                "entities": article_entity_names,
                "text": text,
                "article": article,
            }
        )
    return sorted(out, key=lambda item: float(item.get("score") or 0.0), reverse=True)


def _cluster_results(bundle: Dict[str, Any], *, query: str, entity: str, date: str) -> List[Dict[str, Any]]:
    if not query and not entity:
        return []
    out: List[Dict[str, Any]] = []
    query_text = str(query or "").strip()
    for cluster in bundle["cluster_map"].values():
        cluster_entities = _cluster_entity_names(cluster)
        if entity and str(entity).strip().lower() not in {name.lower() for name in cluster_entities}:
            continue
        articles = [
            bundle["article_map"][str(article_id)]
            for article_id in (cluster.get("article_ids") or [])
            if str(article_id) in bundle["article_map"]
        ]
        if date and not _cluster_on_date(cluster, articles, date):
            continue
        text = _cluster_text(cluster, articles)
        score = _query_score(query_text, text)
        if query_text and score < _minimum_query_score(query_text):
            continue
        score += min(0.35, float(cluster.get("importance_score") or 0.0) / 300)
        out.append(
            {
                "source_layer": "topic_news_cluster",
                "score": round(1.4 + score, 3),
                "profile_id": bundle["profile_id"],
                "date": bundle["date"],
                "cluster_id": cluster.get("cluster_id") or "",
                "title": cluster.get("primary_title") or "",
                "entities": cluster_entities,
                "articles": articles,
                "source_file_path": cluster.get("local_file_path") or "",
                "source_markdown_path": cluster.get("local_markdown_path") or "",
                "source_file_paths": _collect_paths(articles, [cluster], "local_file_path"),
                "source_markdown_paths": _collect_paths(articles, [cluster], "local_markdown_path"),
                "text": text,
                "cluster": cluster,
            }
        )
    return sorted(out, key=lambda item: float(item.get("score") or 0.0), reverse=True)


def _query_score(query: str, text: str) -> float:
    if not query:
        return 0.2
    query_lower = query.lower()
    text_lower = text.lower()
    exact = 0.5 if query_lower in text_lower else 0.0
    query_tokens = _meaningful_query_tokens(query)
    token = overlap_ratio(query_tokens, mixed_tokens(text))
    titleish = text_similarity(" ".join(query_tokens), text[:300]) if query_tokens else 0.0
    return round(max(exact, token, titleish), 3)


def _minimum_query_score(query: str) -> float:
    tokens = _meaningful_query_tokens(query)
    if len(tokens) <= 1:
        return 0.08
    if len(tokens) >= 4:
        return 0.25
    return 0.15


def _meaningful_query_tokens(query: str) -> List[str]:
    tokens = mixed_tokens(query)
    filtered = [token for token in tokens if token not in _GENERIC_QUERY_TOKENS]
    return filtered or tokens


def _entity_name_text(row: Dict[str, Any]) -> str:
    parts = [str(row.get("entity_name") or "")]
    aliases = row.get("aliases") if isinstance(row.get("aliases"), list) else []
    parts.extend(str(alias or "") for alias in aliases)
    return " ".join(part for part in parts if part)


def _entity_name_query_score(query: str, row: Dict[str, Any]) -> float:
    query_tokens = set(_meaningful_query_tokens(query))
    if not query_tokens:
        return 0.0
    name_text = _entity_name_text(row)
    name_tokens = set(mixed_tokens(name_text))
    overlap = len(query_tokens & name_tokens)
    coverage = overlap / max(1, len(query_tokens), len(name_tokens))
    query_lower = str(query or "").strip().lower()
    names = [str(row.get("entity_name") or "").strip().lower()]
    aliases = row.get("aliases") if isinstance(row.get("aliases"), list) else []
    names.extend(str(alias or "").strip().lower() for alias in aliases)
    if query_lower and query_lower in {name for name in names if name}:
        coverage = 1.0
    return round(max(coverage, text_similarity(" ".join(query_tokens), name_text)), 3)


def _article_on_date(article: Dict[str, Any], date: str) -> bool:
    target = str(date or "").strip()
    if not target:
        return True
    published_at = str(article.get("published_at") or "").strip()
    return published_at[:10] == target


def _cluster_on_date(cluster: Dict[str, Any], articles: List[Dict[str, Any]], date: str) -> bool:
    target = str(date or "").strip()
    if not target:
        return True
    for article in articles:
        if _article_on_date(article, target):
            return True
    for field in ("first_published_at", "last_published_at"):
        if str(cluster.get(field) or "").strip()[:10] == target:
            return True
    return False


def _article_text(article: Dict[str, Any]) -> str:
    return "\n".join(
        part
        for part in [
            str(article.get("title") or ""),
            str(article.get("snippet") or ""),
            str(article.get("content_excerpt") or ""),
            str(article.get("full_text_excerpt") or ""),
            " ".join(_article_entity_names(article)),
            str(article.get("source") or ""),
            str(article.get("published_at") or ""),
            str(article.get("url") or ""),
        ]
        if part
    ).strip()


def _article_score_text(article: Dict[str, Any]) -> str:
    return "\n".join(
        part
        for part in [
            str(article.get("title") or ""),
            str(article.get("snippet") or ""),
            str(article.get("content_excerpt") or ""),
            str(article.get("full_text_excerpt") or ""),
            " ".join(_article_entity_names(article)),
        ]
        if part
    ).strip()


def _cluster_text(cluster: Dict[str, Any], articles: List[Dict[str, Any]]) -> str:
    article_titles = [str(article.get("title") or "").strip() for article in articles if article.get("title")]
    return "\n".join(
        part
        for part in [
            str(cluster.get("primary_title") or ""),
            str(cluster.get("summary") or ""),
            " ".join(_cluster_entity_names(cluster)),
            " ".join(str(source or "") for source in (cluster.get("sources") or [])),
            " ".join(article_titles),
        ]
        if part
    ).strip()


def _collect_paths(
    articles: List[Dict[str, Any]],
    clusters: List[Dict[str, Any]],
    field: str,
) -> List[str]:
    out: List[str] = []
    for item in list(clusters or []) + list(articles or []):
        path = str((item or {}).get(field) or "").strip()
        if path and path not in out:
            out.append(path)
    return out


def _article_entity_names(article: Dict[str, Any]) -> List[str]:
    out: List[str] = []
    for mention in article.get("entity_mentions") or []:
        if not isinstance(mention, dict):
            continue
        name = str(mention.get("canonical_name") or mention.get("entity_name") or "").strip()
        if name and name not in out:
            out.append(name)
    return out


def _cluster_entity_names(cluster: Dict[str, Any]) -> List[str]:
    out: List[str] = []
    for mention in cluster.get("entity_mentions") or []:
        if not isinstance(mention, dict):
            continue
        name = str(mention.get("canonical_name") or mention.get("entity_name") or "").strip()
        if name and name not in out:
            out.append(name)
    return out
