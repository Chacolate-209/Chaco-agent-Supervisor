"""任务包与轮次的确定性匹配。

匹配全程不调用 LLM：

- 第一层：任务包。主管点名 ``package_id`` 时直接采用；没有点名时用
  「标题 + 功能范围」与本次要求做近似查重，避免同一个人为换个说法就多建一个包。
- 第二层：包内轮次。同一个包内，用「实体重合 + 字符 2-gram + 可选语义」挑出
  与本次要求最接近的历史轮次，作为本轮参照（``reference_turn_id``）。

打分构成（0..1）：

    base = 0.55 * 实体重合 + 0.45 * 字符2-gram Dice
    score = 0.65 * base + 0.35 * 语义        # 语义不可用时退化为 base；包级匹配取 max

实体（文件路径、文件名、英文标识符、日期、版本号）权重最高：任务说“改同一个
文件”，基本就是同一件事的延续，这比语义更可靠也更便宜。字符 2-gram 对中文友好
且抗词序。语义项只在灰区按需计算，复用本地已加载的 SentenceTransformer，
失败时静默退化为纯文本分。
"""

from __future__ import annotations

import math
import re
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

ENTITY_WEIGHT = 0.55
DICE_WEIGHT = 0.45
SEMANTIC_WEIGHT = 0.35

#: 两个要求至少这么像，才认为在说同一件事。
SAME_TASK_THRESHOLD = 0.55
#: 低于这个分：同包但完全是新的线头，不挂历史参照。
REFERENCE_FLOOR = 0.30
#: 语义只在文本分落在这个灰区时才计算，避免每条都跑编码器。
SEMANTIC_GRAY_LOW = 0.20
SEMANTIC_GRAY_HIGH = 0.60

_ENTITY_PATTERNS = (
    r"[\w./\\-]+\.(?:pdf|docx?|xlsx?|pptx?|md|txt|csv|json|ya?ml|py|js|ts|tsx|jsx|vue|java|kt|go|rs|sh|ipynb|html|css)",
    r"[A-Za-z_][A-Za-z0-9_.-]{2,}",
    r"\b\d{4}[-/.]\d{1,2}(?:[-/.]\d{1,2})?\b",
    r"\bv?\d+\.\d+(?:\.\d+)?\b",
)
_ENTITY_RE = re.compile("|".join(f"(?:{pattern})" for pattern in _ENTITY_PATTERNS))
_STRIP_RE = re.compile(r"[\s，。；：！？、（）()\[\]{}<>《》“”\"'`~!@#$%^&*+=|\\,.;:?/]+")
_STOP_ENTITIES = {"the", "and", "for", "with", "from", "this", "that", "app", "com", "www"}


def normalize_text(value: Any) -> str:
    return _STRIP_RE.sub("", str(value or "")).lower()


def extract_entities(value: Any) -> frozenset:
    text = str(value or "")
    entities = set()
    for match in _ENTITY_RE.finditer(text):
        token = match.group(0).strip("`'\"()[]{}<>,.;:").lower()
        if not token or token in _STOP_ENTITIES:
            continue
        entities.add(token)
    return frozenset(entities)


def entity_overlap(query: str, candidate: str) -> float:
    """How much of the *query*'s concrete anchors appear in the candidate."""
    query_entities = extract_entities(query)
    if not query_entities:
        return 0.0
    overlap = query_entities & extract_entities(candidate)
    return len(overlap) / len(query_entities)


def char_ngrams(text: str, *, size: int = 2) -> frozenset:
    normalized = normalize_text(text)
    if not normalized:
        return frozenset()
    if len(normalized) < size:
        return frozenset({normalized})
    return frozenset(normalized[index:index + size] for index in range(len(normalized) - size + 1))


def dice_similarity(left: str, right: str, *, size: int = 2) -> float:
    left_grams = char_ngrams(left, size=size)
    right_grams = char_ngrams(right, size=size)
    if not left_grams or not right_grams:
        return 0.0
    shared = len(left_grams & right_grams)
    return (2 * shared) / (len(left_grams) + len(right_grams))


def text_similarity(query: str, candidate: str) -> float:
    return (
        ENTITY_WEIGHT * entity_overlap(query, candidate)
        + DICE_WEIGHT * dice_similarity(query, candidate)
    )


def _local_embedding_similarity(left: str, right: str) -> Optional[float]:
    """Cosine similarity with the already-loaded local encoder; fail-open."""
    try:
        from server.app.core_tool.core.main_manager.resource_manager import resource_manager

        encoder = resource_manager.get_encoder()
        if encoder is None:
            return None
        import numpy as np

        vectors = encoder.encode([left, right], normalize_embeddings=True)
        left_vec, right_vec = np.asarray(vectors[0]), np.asarray(vectors[1])
        denominator = float(np.linalg.norm(left_vec) * np.linalg.norm(right_vec))
        if not math.isfinite(denominator) or denominator <= 0:
            return None
        return float(np.dot(left_vec, right_vec) / denominator)
    except Exception:
        return None


def similarity(
    query: str,
    candidate: str,
    *,
    semantic_fn: Optional[Callable[[str, str], Optional[float]]] = None,
    semantic_mode: str = "gray",
    mode: str = "turn",
) -> Dict[str, Any]:
    """Score one candidate against the incoming requirement (0..1, explained).

    ``mode="turn"`` compares two concrete requirements (weighted mix).
    ``mode="package"`` compares a concrete request with a package's identity
    (title + functional scope); those differ in length and phrasing, so a strong
    semantic match is allowed to carry the score on its own.
    """
    base = text_similarity(query, candidate)
    meta: Dict[str, Any] = {
        "score": round(base, 4),
        "entity": round(entity_overlap(query, candidate), 4),
        "ngram": round(dice_similarity(query, candidate), 4),
        "semantic": None,
        "source": "lexical",
        "mode": mode,
    }
    gray = SEMANTIC_GRAY_LOW <= base <= SEMANTIC_GRAY_HIGH
    if semantic_mode == "always" or gray:
        semantic = (semantic_fn or _local_embedding_similarity)(query, candidate)
        if semantic is not None:
            semantic_value = float(semantic)
            if mode == "package":
                score = max(base, 0.85 * semantic_value)
            else:
                score = (1 - SEMANTIC_WEIGHT) * base + SEMANTIC_WEIGHT * semantic_value
            meta["semantic"] = round(semantic_value, 4)
            meta["score"] = round(score, 4)
            meta["source"] = "lexical+semantic"
    return meta


def select_best(
    query: str,
    candidates: Sequence[Dict[str, Any]],
    *,
    text_of: Callable[[Dict[str, Any]], str],
    semantic_fn: Optional[Callable[[str, str], Optional[float]]] = None,
    floor: float = 0.0,
    mode: str = "turn",
    semantic_mode: str = "gray",
    semantic_top_k: int = 3,
) -> Tuple[Optional[Dict[str, Any]], Dict[str, Any]]:
    """Pick the most similar candidate; ties break by recency order."""
    scored: List[Dict[str, Any]] = []
    for index, candidate in enumerate(candidates):
        text = str(text_of(candidate) or "").strip()
        if not text:
            continue
        meta = similarity(query, text, semantic_mode=semantic_mode, mode=mode)
        scored.append({"index": index, "candidate": candidate, "text": text, **meta})
    if not scored:
        return None, {"matched": False, "reason": "no_candidates", "scores": []}

    scored.sort(key=lambda item: (-item["score"], item["index"]))
    if semantic_mode == "always" and semantic_top_k > 0:
        # Encoding is local but not free: only rescore the lexical front-runners.
        encoder = semantic_fn or _local_embedding_similarity
        for item in scored[: max(1, int(semantic_top_k))]:
            semantic = encoder(query, str(item.get("text") or ""))
            if semantic is None:
                continue
            semantic_value = float(semantic)
            if mode == "package":
                score = max(item["score"], 0.85 * semantic_value)
            else:
                score = (1 - SEMANTIC_WEIGHT) * item["score"] + SEMANTIC_WEIGHT * semantic_value
            item["semantic"] = round(semantic_value, 4)
            item["score"] = round(score, 4)
            item["source"] = "lexical+semantic"
        scored.sort(key=lambda item: (-item["score"], item["index"]))

    best = scored[0]
    decision = {
        "matched": best["score"] >= floor if floor else True,
        "score": best["score"],
        "entity": best["entity"],
        "ngram": best["ngram"],
        "semantic": best.get("semantic"),
        "source": best["source"],
        "mode": mode,
        "scores": [
            {"index": item["index"], "score": item["score"], "entity": item["entity"], "ngram": item["ngram"]}
            for item in scored[:5]
        ],
    }
    if floor and best["score"] < floor:
        return None, {**decision, "matched": False, "reason": "below_threshold"}
    return best["candidate"], decision


def package_identity_text(package: Dict[str, Any]) -> str:
    """What identifies a package for dedupe: title + functional scope + goal."""
    contract = package.get("contract") if isinstance(package.get("contract"), dict) else package
    parts = [
        package.get("title") or contract.get("title"),
        package.get("functional_scope") or contract.get("functional_scope"),
        package.get("goal") or contract.get("user_goal") or contract.get("goal"),
    ]
    return " ".join(str(part or "").strip() for part in parts if str(part or "").strip())


def turn_text(turn: Dict[str, Any]) -> str:
    return str(turn.get("query") or turn.get("requirement") or "").strip()
