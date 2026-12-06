"""Source Eval: semantic association + light local evidence for the supervisor.

This layer is intentionally separate from route guardrails:
- Association scores how close the user query is to each material module.
- Local probes (memory / manually enrolled knowledge / topic materials) supply evidence.
- route_hints are soft suggestions; they never force a tool.
- Guardrails must not consume route_hints, and this module must not set tools.

Output (compact, for the supervisor prompt):
  association / recommended / evidence / eval_policy
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

logger = logging.getLogger(__name__)

SOURCE_TO_MODULE = {
    "memory": "memory_search",
    "files": "delegate_agent",
    "materials": "delegate_agent",
}

_SOURCE_KEYS = ("memory", "files", "materials")
_ASSOC_KEYS = ("memory", "files", "materials", "execution")

# Cosine / share floors. Encoder scores are typically mid-range; LLM scores are 0-1.
ASSOC_MIN = 0.30
ASSOC_SHARE_MIN = 0.32
EXEC_MARGIN = 0.10
FILE_HIT_MIN = 0.50
MEMORY_HIT_MIN = 0.08
MATERIAL_HIT_MIN = 0.12
FILENAME_IDENTITY_MIN_CHARS = 4

MODULE_CARDS: Dict[str, str] = {
    "memory": (
        "Personal history for this user: long-term memory, preferences, relationships, "
        "past conversations, habits, diet records, schedules, accounts, and what they "
        "previously said. Not public news and not files sitting in the warehouse."
    ),
    "files": (
        "Source text from documents that the user explicitly enrolled in the incremental "
        "knowledge base. It does not include every warehouse file and does not locate files "
        "on the computer. File location and file operations belong to execution dispatch."
    ),
    "materials": (
        "Collected topic briefings and current public information: watch-group daily news, "
        "already gathered articles, official sites, prices, weather, and other facts that "
        "may need a live web lookup if the local briefing is missing or stale."
    ),
    "execution": (
        "Side-effect delivery: write or edit files in the staging temp zone, generate a "
        "deliverable, change code, copy files for download, or hand off to an executor. "
        "Not a question that only needs reading existing memory, files, or news."
    ),
}

_FOOD_MARKERS = (
    "吃什么",
    "吃啥",
    "吃点什么",
    "今晚吃",
    "中午吃",
    "今天吃",
    "推荐菜",
    "吃喝",
    "外卖",
    "restaurant",
    "what to eat",
)
_PERSONALIZED_EXPLICIT = (
    "根据我的",
    "按我的",
    "结合我的",
    "考虑我的",
    "我的偏好",
    "我的习惯",
    "个性化",
)
_PERSONALIZED_ACTION = (
    "推荐",
    "建议",
    "帮我选",
    "帮我挑",
    "该选",
    "适不适合我",
)
_PERSONALIZED_DOMAIN = (
    "饮食",
    "口味",
    "忌口",
    "过敏",
    "行程",
    "预算",
    "风格",
    "偏好",
)

_CARD_VECTORS: Dict[str, List[float]] = {}
_CARD_CACHE_KEY = ""


def _contains_any(text: str, markers: Sequence[str]) -> bool:
    lowered = str(text or "")
    return any(marker in lowered for marker in markers)


def looks_like_food_recommendation(query_text: str) -> bool:
    text = str(query_text or "").strip()
    if not text:
        return False
    if _contains_any(text, _FOOD_MARKERS):
        return True
    return bool(re.search(r"(今天|今晚|中午|晚上|早上|现在)?.{0,6}吃(点)?(啥|什么|哪)", text))


def looks_like_personalized_decision(query_text: str) -> bool:
    text = str(query_text or "").strip()
    if not text:
        return False
    if looks_like_food_recommendation(text):
        return True
    if _contains_any(text, _PERSONALIZED_EXPLICIT):
        return True
    return _contains_any(text, _PERSONALIZED_ACTION) and (
        "我" in text or _contains_any(text, _PERSONALIZED_DOMAIN)
    )


def _dedupe_text_list(values: Sequence[str], *, limit: int = 8) -> List[str]:
    out: List[str] = []
    seen: set[str] = set()
    for raw in values:
        text = str(raw or "").strip()
        if not text:
            continue
        key = "".join(text.lower().split())
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(text)
        if len(out) >= limit:
            break
    return out


def empty_source_result(source: str, *, why: str = "") -> Dict[str, Any]:
    return {
        "source": source,
        "available": False,
        "score": 0.0,
        "hit_count": 0,
        "why": why,
        "matches": [],
        "queries_used": [],
    }


@dataclass
class SituationSnapshot:
    """Lightweight situation snapshot for Source Eval only (not an execution plan)."""

    user_goal: str = ""
    domain: str = "unknown"  # event | preference | mixed | unknown
    scene_hints: List[str] = field(default_factory=list)
    needs_external_freshness: str = "unclear"
    needs_personal_history: str = "unclear"
    needs_file_or_original_material: str = "unclear"
    needs_action_execution: str = "no"
    time_scope: str = ""
    entities: List[str] = field(default_factory=list)
    artifact_hints: List[str] = field(default_factory=list)
    uncertainty: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "user_goal": self.user_goal,
            "domain": self.domain,
            "scene_hints": list(self.scene_hints),
            "needs": {
                "external_freshness": self.needs_external_freshness,
                "personal_history": self.needs_personal_history,
                "archive_files": self.needs_file_or_original_material,
                "topic_or_web": self.needs_external_freshness,
                "action_execution": self.needs_action_execution,
            },
            "needs_external_freshness": self.needs_external_freshness,
            "needs_personal_history": self.needs_personal_history,
            "needs_file_or_original_material": self.needs_file_or_original_material,
            "needs_action_execution": self.needs_action_execution,
            "time_scope": self.time_scope,
            "entities": list(self.entities),
            "artifact_hints": list(self.artifact_hints),
            "uncertainty": list(self.uncertainty),
        }


def _as_vector(value: Any) -> List[float]:
    if value is None:
        return []
    if hasattr(value, "tolist"):
        value = value.tolist()
    if isinstance(value, (list, tuple)):
        if value and isinstance(value[0], (list, tuple)):
            value = value[0]
        return [float(item) for item in value]
    return []


def _dot(left: Sequence[float], right: Sequence[float]) -> float:
    return sum(a * b for a, b in zip(left, right))


def _norm(values: Sequence[float]) -> float:
    return math.sqrt(sum(item * item for item in values)) or 1.0


def cosine_similarity(left: Sequence[float], right: Sequence[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    return max(-1.0, min(1.0, _dot(left, right) / (_norm(left) * _norm(right))))


def _softmax(values: Sequence[float], *, temperature: float = 0.12) -> List[float]:
    if not values:
        return []
    temp = max(0.04, float(temperature))
    peak = max(values)
    exps = [math.exp((item - peak) / temp) for item in values]
    total = sum(exps) or 1.0
    return [item / total for item in exps]


def _llm_association_disabled() -> bool:
    for key in (
        "CHACO_DISABLE_SOURCE_EVAL_LLM_ASSOCIATION",
        "CHACO_DISABLE_SOURCE_EVAL_LLM_EXPANSION",
        "CHACO_DISABLE_SOURCE_PROBE_LLM_EXPANSION",
    ):
        if os.getenv(key, "").strip().lower() in {"1", "true", "yes"}:
            return True
    return False


def _default_encode_texts(texts: Sequence[str]) -> List[List[float]]:
    from server.app.core_tool.core.main_manager.resource_manager import resource_manager

    encoder = resource_manager.get_encoder()
    try:
        vectors = encoder.encode(list(texts), normalize_embeddings=True)
    except TypeError:
        vectors = encoder.encode(list(texts))
    if hasattr(vectors, "tolist"):
        raw = vectors.tolist()
    else:
        raw = list(vectors)
    return [_as_vector(item) for item in raw]


def _card_vectors(encode_texts: Callable[[Sequence[str]], List[List[float]]], keys: Sequence[str] = _ASSOC_KEYS) -> Dict[str, List[float]]:
    global _CARD_VECTORS, _CARD_CACHE_KEY
    cache_key = str(id(encode_texts))
    if _CARD_VECTORS and _CARD_CACHE_KEY == cache_key:
        return _CARD_VECTORS
    keys = list(keys)
    vectors = encode_texts([MODULE_CARDS[key] for key in keys])
    mapped = {key: _as_vector(vector) for key, vector in zip(keys, vectors)}
    if all(mapped.get(key) for key in keys):
        _CARD_VECTORS = mapped
        _CARD_CACHE_KEY = cache_key
    return mapped


def _empty_association(*, source: str = "none", why: str = "") -> Dict[str, Any]:
    return {
        "source": source,
        "scores": {key: 0.0 for key in _ASSOC_KEYS},
        "share": {key: 0.0 for key in _ASSOC_KEYS},
        "why": why,
    }


def _association_from_scores(
    scores: Dict[str, float],
    *,
    source: str,
    why: str = "",
) -> Dict[str, Any]:
    raw = {key: max(0.0, min(1.0, float(scores.get(key) or 0.0))) for key in _ASSOC_KEYS}
    ordered = [raw[key] for key in _ASSOC_KEYS]
    shares = _softmax(ordered) if any(ordered) else [0.0] * len(_ASSOC_KEYS)
    return {
        "source": source,
        "scores": {key: round(raw[key], 3) for key in _ASSOC_KEYS},
        "share": {key: round(share, 3) for key, share in zip(_ASSOC_KEYS, shares)},
        "why": why,
    }


def _llm_association(
    query: str,
    *,
    llm_call: Callable[..., str],
    extract_json: Callable[[str], str],
    remove_json_comments: Callable[[str], str],
    enabled_sources: Sequence[str] = _ASSOC_KEYS,
) -> Dict[str, Any]:
    enabled = tuple(key for key in enabled_sources if key in _ASSOC_KEYS)
    source_labels = {
        "memory": "memory=个人历史、偏好、关系、生活记录、以前说过的话。",
        "files": "files=用户手动加入增量知识库的文档原文，仅用于问答取材，不负责文件定位。",
        "materials": "materials=关注组已收集专题，或需要现查的公开网页信息。",
        "execution": "execution=写文件、改代码、拷到临时区等副作用交付。",
    }
    output_shape = "{" + ",".join(f'\"{key}\":0.0' for key in enabled) + "}"
    prompt = (
        "你只判断用户这句话与哪类资料相关。不要选择工具，不要规划步骤。\n"
        "只返回 JSON 对象：\n"
        f"{output_shape}\n"
        "分数 0 到 1，各项独立，不必归一。\n"
        + "\n".join(source_labels[key] for key in enabled)
    )
    try:
        raw = llm_call(message=query, prompt=prompt, flag=0)
        json_str = extract_json(raw)
        if not json_str:
            return _empty_association(source="llm", why="empty_llm")
        data = json.loads(remove_json_comments(json_str))
    except Exception as exc:
        return _empty_association(source="llm", why=f"llm_failed:{exc}")
    if not isinstance(data, dict):
        return _empty_association(source="llm", why="bad_llm_shape")
    return _association_from_scores(data, source="llm", why="llm_association")


def compute_association(
    query_text: str,
    *,
    encode_texts: Optional[Callable[[Sequence[str]], List[List[float]]]] = None,
    llm_call: Optional[Callable[..., str]] = None,
    extract_json: Optional[Callable[[str], str]] = None,
    remove_json_comments: Optional[Callable[[str], str]] = None,
    enabled_sources: Sequence[str] = _ASSOC_KEYS,
) -> Dict[str, Any]:
    query = str(query_text or "").strip()
    if not query:
        return _empty_association(why="empty_query")

    encoder = encode_texts or _default_encode_texts
    try:
        query_vec = _as_vector(encoder([query])[0])
        active_keys = tuple(key for key in enabled_sources if key in _ASSOC_KEYS)
        cards = _card_vectors(encoder, active_keys)
        if query_vec and active_keys and all(cards.get(key) for key in active_keys):
            raw = {
                key: max(0.0, cosine_similarity(query_vec, cards[key]))
                for key in active_keys
            }
            return _association_from_scores(raw, source="encoder", why="module_card_cosine")
    except Exception as exc:
        logger.info("Source Eval encoder association unavailable: %s", exc)

    if llm_call and extract_json and remove_json_comments and not _llm_association_disabled():
        return _llm_association(
            query,
            llm_call=llm_call,
            extract_json=extract_json,
            remove_json_comments=remove_json_comments,
            enabled_sources=enabled_sources,
        )
    return _empty_association(why="no_encoder_or_llm")


def apply_association_to_snapshot(snapshot: SituationSnapshot, association: Dict[str, Any]) -> SituationSnapshot:
    scores = association.get("scores") if isinstance(association.get("scores"), dict) else {}
    share = association.get("share") if isinstance(association.get("share"), dict) else {}

    def _needed(key: str) -> bool:
        return float(scores.get(key) or 0.0) >= ASSOC_MIN or float(share.get(key) or 0.0) >= ASSOC_SHARE_MIN

    if _needed("memory"):
        snapshot.needs_personal_history = "yes"
    if _needed("files"):
        snapshot.needs_file_or_original_material = "yes"
    if _needed("materials"):
        snapshot.needs_external_freshness = "yes"
    if _needed("execution"):
        snapshot.needs_action_execution = "yes"

    ranked = sorted(_ASSOC_KEYS, key=lambda key: float(scores.get(key) or 0.0), reverse=True)
    top = ranked[0] if ranked else ""
    if top == "memory":
        snapshot.domain = "event"
        snapshot.scene_hints = ["memory"]
    elif top in {"files", "materials", "execution"}:
        snapshot.domain = "preference"
        snapshot.scene_hints = [top]
    else:
        snapshot.domain = "unknown"
        snapshot.scene_hints = []
    if _needed("memory") and (_needed("files") or _needed("materials")):
        snapshot.domain = "mixed"
    return snapshot


def _assoc_positive(association: Dict[str, Any], source: str) -> bool:
    scores = association.get("scores") if isinstance(association.get("scores"), dict) else {}
    share = association.get("share") if isinstance(association.get("share"), dict) else {}
    return float(scores.get(source) or 0.0) >= ASSOC_MIN or float(share.get(source) or 0.0) >= ASSOC_SHARE_MIN


def eval_memory_source(
    query_text: str,
    snapshot: SituationSnapshot,
    expansion: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    del expansion
    query = str(query_text or "").strip()
    if not query:
        return empty_source_result("memory", why="empty_query")
    rows: List[Dict[str, Any]] = []
    seen_row_keys: set[str] = set()
    life_sources: List[str] = []
    errors: List[str] = []
    try:
        from server.app.core_tool.core.tinydb_util import db_manager

        for row in db_manager.query_semantic_facts(query, top_k=4):
            row_key = str(row.get("id") or row.get("normalized_key") or row.get("text") or "")
            if row_key and row_key in seen_row_keys:
                continue
            if row_key:
                seen_row_keys.add(row_key)
            rows.append(row)
        entities = list(snapshot.entities or [])[:4]
        if entities:
            for row in db_manager.query_semantic_facts_by_entity_refs(
                entities,
                query_text=query,
                top_k=3,
            ):
                row_key = str(row.get("id") or row.get("normalized_key") or row.get("text") or "")
                if row_key and row_key not in seen_row_keys:
                    seen_row_keys.add(row_key)
                    rows.append(row)
    except Exception as exc:
        errors.append(f"semantic:{exc}")
    try:
        from server.app.core_tool.knowledge_agent.life_data import detect_life_data_sources

        life_sources = _dedupe_text_list(detect_life_data_sources(query) or [], limit=4)
    except Exception as exc:
        errors.append(f"life:{exc}")
    if not rows and not life_sources and errors:
        return empty_source_result("memory", why=f"eval_failed:{';'.join(errors[:2])}")

    matches: List[str] = []
    best_score = 0.0
    for row in rows[:4]:
        text = str(row.get("text") or row.get("value") or "").strip()
        if not text:
            continue
        score = float(row.get("score") or row.get("vector_confidence") or 0.0)
        best_score = max(best_score, score)
        matches.append(text[:120])
    if life_sources:
        matches.append("本地生活数据: " + ", ".join(life_sources[:4]))
        best_score = max(best_score, 0.38)
    hit_count = len(matches)
    available = hit_count > 0 and best_score >= MEMORY_HIT_MIN
    return {
        "source": "memory",
        "available": available,
        "score": round(min(0.95, best_score), 3),
        "hit_count": hit_count,
        "why": "命中长期记忆/生活数据候选" if available else "未发现明显本地记忆候选",
        "matches": matches[:4],
        "queries_used": [query],
    }


def _is_channel_file(path_text: str, row: Optional[Dict[str, Any]] = None) -> bool:
    try:
        from server.app.core_tool.file.library_layout import is_source_channel_material
    except Exception:
        path = str(path_text or "").replace("\\", "/").strip("/")
        return path.startswith("source_hub/") or "/source_hub/" in f"/{path}"
    return bool(is_source_channel_material(row, path_text))


def _filename_identity_score(query: str, file_name: str) -> float:
    query_text = str(query or "").strip().lower()
    name = Path(str(file_name or "")).name.strip()
    if not query_text or not name:
        return 0.0
    lowered = name.lower()
    stem = Path(name).stem.strip()
    compact_query = "".join(query_text.split())
    compact_stem = "".join(stem.lower().split())
    if lowered in query_text:
        return 0.9
    if len(stem) >= FILENAME_IDENTITY_MIN_CHARS and stem.lower() in query_text:
        return 0.85
    if len(compact_stem) >= FILENAME_IDENTITY_MIN_CHARS and compact_stem in compact_query:
        return 0.85
    return 0.0


def _library_summary_rows() -> List[Dict[str, Any]]:
    try:
        from server.app.core_tool.file.file_summary_manager import file_summary_manager
    except Exception:
        return []
    try:
        from server.app.core_tool.file.manual_knowledge_base import manual_knowledge_base

        enrolled = manual_knowledge_base.enrolled_paths()
    except Exception:
        enrolled = set()
    rows: List[Dict[str, Any]] = []
    for key, row in (file_summary_manager.get_all_summaries() or {}).items():
        if not isinstance(row, dict):
            continue
        path = str(row.get("file_path") or key or "").strip()
        if path.replace("\\", "/").strip("/") not in enrolled:
            continue
        if _is_channel_file(path, row):
            continue
        rows.append(row)
    return rows


def _default_file_search(query: str, *, top_k: int = 6) -> List[Dict[str, Any]]:
    try:
        from server.app.core_tool.file.manual_knowledge_base import manual_knowledge_base
    except Exception as exc:
        logger.info("Source Eval manual knowledge base unavailable: %s", exc)
        return []
    try:
        payload = manual_knowledge_base.search(query, limit=top_k, use_query_model=False)
        return [
            {
                "file_path": item.get("path"),
                "file_name": item.get("name"),
                "summary": str(item.get("text") or "")[:120],
                "score": max(FILE_HIT_MIN, min(0.95, float(item.get("score") or 0.0))),
            }
            for item in list(payload.get("hits") or [])
            if isinstance(item, dict)
        ]
    except Exception as exc:
        logger.info("Source Eval manual knowledge search failed: %s", exc)
        return []


def eval_file_source(
    query_text: str,
    expansion: Optional[Dict[str, Any]] = None,
    *,
    search_hits: Optional[List[Dict[str, Any]]] = None,
    summary_rows: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    del expansion
    query = str(query_text or "").strip()
    if not query:
        return empty_source_result("files", why="empty_query")

    scored: Dict[str, Dict[str, Any]] = {}
    rows = summary_rows if summary_rows is not None else _library_summary_rows()
    rows_by_path = {
        str(row.get("file_path") or "").replace("\\", "/").strip("/"): row
        for row in rows
        if str(row.get("file_path") or "").strip()
    }

    hits = search_hits if search_hits is not None else _default_file_search(query)
    for item in hits:
        if not isinstance(item, dict):
            continue
        path = str(item.get("file_path") or "").replace("\\", "/").strip("/")
        if not path:
            continue
        row = rows_by_path.get(path) or {"file_path": path, "file_name": item.get("file_name")}
        if _is_channel_file(path, row):
            continue
        name = str(item.get("file_name") or row.get("file_name") or Path(path).name)
        score = max(float(item.get("confidence") or item.get("score") or 0.0), _filename_identity_score(query, name))
        if score < FILE_HIT_MIN and _filename_identity_score(query, name) < 0.8:
            continue
        summary = str(item.get("summary") or row.get("summary") or "")[:80]
        scored[path] = {
            "score": round(min(0.95, score), 3),
            "text": f"{name}: {summary}".strip(": "),
        }

    for row in rows:
        path = str(row.get("file_path") or "").replace("\\", "/").strip("/")
        name = str(row.get("file_name") or Path(path).name)
        identity = _filename_identity_score(query, name)
        if identity < 0.8:
            continue
        current = scored.get(path)
        if current and float(current.get("score") or 0.0) >= identity:
            continue
        scored[path] = {
            "score": round(min(0.95, identity), 3),
            "text": f"{name}: {str(row.get('summary') or row.get('content_preview') or '')[:80]}".strip(": "),
        }

    ranked = sorted(scored.values(), key=lambda item: float(item.get("score") or 0.0), reverse=True)
    matches = [item["text"] for item in ranked[:4] if item.get("text")]
    best_score = float(ranked[0].get("score") or 0.0) if ranked else 0.0
    available = bool(matches) and best_score >= FILE_HIT_MIN
    return {
        "source": "files",
        "available": available,
        "score": round(best_score, 3),
        "hit_count": len(matches),
        "why": "命中手动知识库原文" if available else "未发现已加入知识库的相关原文",
        "matches": matches,
        "queries_used": [query],
    }


def eval_material_source(
    query_text: str,
    expansion: Optional[Dict[str, Any]] = None,
    *,
    infer_topic_filters: Optional[Callable[[str], Dict[str, str]]] = None,
    infer_topic_date: Optional[Callable[[str], str]] = None,
    search_fn: Optional[Callable[..., Any]] = None,
) -> Dict[str, Any]:
    del expansion
    query = str(query_text or "").strip()
    if not query:
        return empty_source_result("materials", why="empty_query")
    try:
        if search_fn is None:
            from server.app.extend_util.source_hub.plugins.topic_news import NewsFocusSearchService

            search_fn = NewsFocusSearchService().search
        filters = infer_topic_filters(query) if infer_topic_filters else {}
        if not isinstance(filters, dict):
            filters = {}
        date_text = str(infer_topic_date(query) or "").strip() if infer_topic_date else ""
        result = search_fn(
            query=query,
            profile_id=str(filters.get("profile_id") or ""),
            entity=str(filters.get("entity") or ""),
            date=date_text,
            top_k=4,
            include_vector=True,
            include_details=False,
        )
        if result is None:
            rows = []
        elif isinstance(result, dict):
            rows = list(result.get("results") or [])
        else:
            rows = list(getattr(result, "results", None) or [])
    except Exception as exc:
        return empty_source_result("materials", why=f"eval_failed:{exc}")

    matches: List[str] = []
    best_score = 0.0
    seen: set[str] = set()
    for row in rows[:6]:
        if not isinstance(row, dict):
            continue
        title = str(
            row.get("title")
            or row.get("entity")
            or row.get("summary")
            or row.get("source_layer")
            or ""
        ).strip()
        date_text = str(row.get("date") or "").strip()
        profile = str(row.get("profile_id") or "").strip()
        score = float(row.get("score") or 0.0)
        best_score = max(best_score, score)
        label = " / ".join(part for part in (profile, date_text, title[:90]) if part)
        if label and label not in seen:
            seen.add(label)
            matches.append(label)
        if len(matches) >= 4:
            break
    normalized_score = min(0.95, best_score / 3.0 if best_score > 1 else best_score)
    available = bool(matches) and normalized_score >= MATERIAL_HIT_MIN
    return {
        "source": "materials",
        "available": available,
        "score": round(normalized_score, 3),
        "hit_count": len(matches),
        "why": "命中本地专题/已收集资料候选" if available else "未发现明显本地专题资料候选",
        "matches": matches,
        "queries_used": [query],
    }


def _blend_score(assoc: float, hit: float) -> float:
    return round(min(1.0, 0.62 * max(0.0, assoc) + 0.38 * max(0.0, hit)), 3)


def build_route_hints(
    source_eval: Dict[str, Dict[str, Any]],
    association: Optional[Dict[str, Any]] = None,
    snapshot: Optional[SituationSnapshot] = None,
    *,
    recommend_threshold: float = ASSOC_MIN,
    enabled_sources: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    del snapshot, recommend_threshold
    association = association or _empty_association()
    scores = association.get("scores") if isinstance(association.get("scores"), dict) else {}
    execution_score = float(scores.get("execution") or 0.0)
    enabled = tuple(
        source for source in (enabled_sources or _SOURCE_KEYS)
        if source in _SOURCE_KEYS
    ) or _SOURCE_KEYS
    data_peak = max(float(scores.get(key) or 0.0) for key in enabled)
    execution_leads = execution_score >= ASSOC_MIN and execution_score >= data_peak + EXEC_MARGIN

    ranked: List[Dict[str, Any]] = []
    for source in enabled:
        result = source_eval.get(source) if isinstance(source_eval.get(source), dict) else {}
        hit_score = float(result.get("score") or 0.0)
        hit_count = int(result.get("hit_count") or 0)
        available = bool(result.get("available"))
        assoc = float(scores.get(source) or 0.0)
        associated = _assoc_positive(association, source)
        if source == "files":
            should_recommend = associated and available
            why = (
                str(result.get("why") or "问句靠近手动知识库，且已有原文命中")
                if should_recommend
                else (
                    "问句靠近手动知识库，但没有足够原文命中"
                    if associated
                    else str(result.get("why") or "")
                )
            )
        elif source == "memory":
            should_recommend = associated or available
            why = (
                "问句靠近个人记忆/生活记录"
                if associated and not available
                else str(result.get("why") or "问句靠近个人记忆/生活记录")
            )
        else:
            should_recommend = associated or available
            why = (
                "问句靠近专题资料或公开时效信息"
                if associated and not available
                else str(result.get("why") or "问句靠近专题资料或公开时效信息")
            )
        if execution_leads and not (source == "files" and available and associated):
            should_recommend = False
            why = "问句更靠近执行交付，资料模块仅作弱证据"
        entry = {
            "module": SOURCE_TO_MODULE[source],
            "source": source,
            "score": _blend_score(assoc, hit_score if available else 0.0),
            "association": round(assoc, 3),
            "hit_score": round(hit_score, 3) if available else 0.0,
            "hit_count": hit_count if available else 0,
            "available": available,
            "associated": associated,
            "reason": why,
        }
        entry["recommend"] = bool(should_recommend)
        ranked.append(entry)

    ranked.sort(
        key=lambda item: (
            -int(bool(item.get("recommend"))),
            -float(item.get("score") or 0.0),
            -int(item.get("hit_count") or 0),
        )
    )
    recommended = [item for item in ranked if item.get("recommend")]
    skip_or_low = [
        {
            "module": item.get("module"),
            "source": item.get("source"),
            "score": item.get("score"),
            "reason": item.get("reason"),
        }
        for item in ranked
        if not item.get("recommend")
    ]
    return {
        "recommended": recommended,
        "skip_or_low": skip_or_low,
        "policy": "soft",
    }


def _without_memory_association(association: Dict[str, Any]) -> Dict[str, Any]:
    """Strip memory from association when memory is delegated to Context Scout."""
    payload = dict(association or {})
    for key in ("scores", "share"):
        values = payload.get(key)
        if isinstance(values, dict):
            payload[key] = {name: value for name, value in values.items() if name != "memory"}
    return payload


def build_source_eval_payload(
    query_text: str,
    snapshot: SituationSnapshot,
    *,
    llm_call: Optional[Callable[..., str]] = None,
    extract_json: Optional[Callable[[str], str]] = None,
    remove_json_comments: Optional[Callable[[str], str]] = None,
    infer_topic_filters: Optional[Callable[[str], Dict[str, str]]] = None,
    infer_topic_date: Optional[Callable[[str], str]] = None,
    encode_texts: Optional[Callable[[Sequence[str]], List[List[float]]]] = None,
    file_search_hits: Optional[List[Dict[str, Any]]] = None,
    association: Optional[Dict[str, Any]] = None,
    include_memory: bool = True,
) -> Dict[str, Any]:
    query = str(query_text or "").strip()
    if not query:
        return {}

    active_sources = _SOURCE_KEYS if include_memory else ("files", "materials")
    assoc = association or compute_association(
        query,
        encode_texts=encode_texts,
        llm_call=llm_call,
        extract_json=extract_json,
        remove_json_comments=remove_json_comments,
        enabled_sources=tuple(active_sources) + ("execution",),
    )
    if not include_memory:
        assoc = _without_memory_association(assoc)
    apply_association_to_snapshot(snapshot, assoc)

    source_results = {
        "memory": (
            eval_memory_source(query, snapshot)
            if include_memory
            else empty_source_result("memory", why="delegated_to_context_scout")
        ),
        "files": eval_file_source(query, search_hits=file_search_hits),
        "materials": eval_material_source(
            query,
            infer_topic_filters=infer_topic_filters,
            infer_topic_date=infer_topic_date,
        ),
    }
    route_hints = build_route_hints(
        source_results,
        assoc,
        snapshot,
        enabled_sources=active_sources,
    )
    evidence: List[str] = []
    for item in route_hints.get("recommended") or []:
        source = str(item.get("source") or "")
        result = source_results.get(source) or {}
        for match in list(result.get("matches") or [])[:2]:
            text = str(match or "").strip()
            if text and text not in evidence:
                evidence.append(text)
        if len(evidence) >= 4:
            break

    return {
        "enabled_sources": list(active_sources),
        "association": {
            "source": assoc.get("source") or "none",
            "scores": assoc.get("scores") or {key: 0.0 for key in _ASSOC_KEYS},
        },
        "source_eval": source_results,
        "route_hints": route_hints,
        "recommended": [
            {
                "module": item.get("module"),
                "source": item.get("source"),
                "score": item.get("score"),
                "why": item.get("reason"),
            }
            for item in (route_hints.get("recommended") or [])
        ],
        "evidence": evidence[:4],
        "eval_policy": (
            "Source Eval 是资料关联度与本地证据的软建议，不是执行计划，也不是强制路由。"
            "association 高就可以考虑对应模块；files 还需要手动知识库原文命中。"
            "materials 没有本地命中时交 delegate_agent 的资料收集包，不直接联网。"
            "能力硬边界（执行/委派/系统动作）不由本结果决定。"
        ),
        "situation_snapshot": snapshot.to_dict(),
    }


def render_source_eval_context(payload: Dict[str, Any]) -> str:
    if not payload:
        return ""
    association_scores = (payload.get("association") or {}).get("scores") or payload.get("association")
    if isinstance(association_scores, dict):
        enabled_sources = set(payload.get("enabled_sources") or _SOURCE_KEYS)
        association_scores = {
            key: value
            for key, value in association_scores.items()
            if key != "memory" or "memory" in enabled_sources
        }
    compact = {
        "association": association_scores,
        "recommended": payload.get("recommended")
        or [
            {
                "module": item.get("module"),
                "source": item.get("source"),
                "score": item.get("score"),
                "why": item.get("reason"),
            }
            for item in ((payload.get("route_hints") or {}).get("recommended") or [])
        ],
        "evidence": list(payload.get("evidence") or [])[:3],
        "soft_only": True,
    }
    return json.dumps(compact, ensure_ascii=False, separators=(",", ":"))


class SourceEvalCache:
    """Per-processor cache for Source Eval payloads."""

    def __init__(self) -> None:
        self.cache_key = ""
        self.context = ""

    def clear(self) -> None:
        self.cache_key = ""
        self.context = ""

    def get_or_build(
        self,
        *,
        session_id: str,
        conversation_id: str,
        query: str,
        builder: Callable[[], str],
    ) -> str:
        key = "|".join(
            [
                str(session_id or ""),
                str(conversation_id or ""),
                str(query or "").strip(),
            ]
        )
        if key and key == self.cache_key and self.context:
            return self.context
        context = builder()
        self.cache_key = key
        self.context = context
        return context
