from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional


NODE_TO_FIELD = {
    "decision": "key_decisions",
    "effective_practice": "effective_practices",
    "innovation": "innovations",
    "user_preference": "user_preference_signals",
    "work_lesson": "reusable_lessons",
    "risk": "risks_or_unresolved_issues",
    "followup": "recommended_next_steps",
    "artifact": "deliverables",
}


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _read_json(path: Path) -> Dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return value if isinstance(value, dict) else {}


def _write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def _normalize_candidates(value: Any) -> List[Dict[str, str]]:
    raw = value if isinstance(value, list) else []
    out: List[Dict[str, str]] = []
    counts: Dict[str, int] = {}
    seen = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        node_type = str(item.get("type") or "").strip().lower()
        content = re.sub(r"\s+", " ", str(item.get("content") or "")).strip()[:1200]
        if node_type not in NODE_TO_FIELD or not content:
            continue
        key = (node_type, content.lower())
        if key in seen or counts.get(node_type, 0) >= 2:
            continue
        seen.add(key)
        counts[node_type] = counts.get(node_type, 0) + 1
        out.append({"type": node_type, "content": content})
        if len(out) >= 8:
            break
    return out


def _report_candidates(result: Dict[str, Any]) -> tuple[bool, List[Dict[str, str]]]:
    from .service import REPORT_FIELD_MAP

    payload = result.get("result") if isinstance(result.get("result"), dict) else {}
    sources = [
        payload.get("report"), payload.get("parsed_json"), payload,
        result.get("report"), result.get("parsed_json"), result,
    ]
    for source in sources:
        if not isinstance(source, dict):
            continue
        present = [field for field in REPORT_FIELD_MAP if field in source]
        if not present:
            continue
        candidates: List[Dict[str, str]] = []
        for field in present:
            node_type = REPORT_FIELD_MAP[field]
            values = source.get(field)
            if isinstance(values, str):
                values = [values]
            for content in values if isinstance(values, list) else []:
                candidates.append({"type": node_type, "content": str(content or "")})
        return True, _normalize_candidates(candidates)
    return False, []


def _work_note_candidates(path_text: str) -> List[Dict[str, str]]:
    from .service import ProjectMemoryService, REPORT_FIELD_MAP

    report = ProjectMemoryService._read_work_notes(path_text)
    candidates: List[Dict[str, str]] = []
    for field, values in report.items():
        node_type = REPORT_FIELD_MAP.get(field)
        if not node_type:
            continue
        for content in values if isinstance(values, list) else []:
            candidates.append({"type": node_type, "content": str(content or "")})
    return _normalize_candidates(candidates)


def _bounded_text(path_text: str, limit: int) -> str:
    path = Path(str(path_text or "").strip())
    if not path.is_file():
        return ""
    try:
        return path.read_text(encoding="utf-8")[:limit]
    except Exception:
        return ""


def _default_fallback(context: str) -> Dict[str, Any]:
    from server.app.core_tool.core.chat_llm import Chat_llm_json

    prompt = """你是项目节点补抽取器。只根据提供的任务与执行结果判断本轮是否有项目节点。
节点必须同时满足：项目相关；影响后续决策/继续执行/成果找回/复用/避错；有明确证据；单一完整；不重复。
不要抽取命令流水、普通改动、任务复述、进度、已完成/测试通过等状态句、临时调试、无证据推测或通用常识。
类型只能是 decision、effective_practice、innovation、user_preference、work_lesson、risk、followup、artifact。
user_preference 只能来自用户明确表达。每类最多2条，总数最多8条；没有合格节点时返回空数组。
若输入含“执行摘要”，它只用于识别可重复的调度/执行规律：必须同时有选择依据、可观察结果和适用或风险条件才可抽取；不得把单次选模型、会话 ID、命令或普通完成状态写成经验。
只返回 JSON 对象，键固定为 checked 和 candidates；候选项只有 type、content 两个键：
{"checked":true,"candidates":[{"type":"decision","content":"选择 + 原因 + 影响或取舍"}]}"""
    raw = Chat_llm_json(message=context, prompt=prompt, flag=0)
    try:
        parsed = json.loads(str(raw or ""))
    except Exception:
        return {"checked": False, "candidates": [], "error": str(raw or "")[:240]}
    return parsed if isinstance(parsed, dict) else {"checked": False, "candidates": []}


def _inject_candidates(result: Dict[str, Any], review: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(result or {})
    payload = out.get("result") if isinstance(out.get("result"), dict) else {}
    payload = dict(payload)
    report = payload.get("report") if isinstance(payload.get("report"), dict) else {}
    report = dict(report)
    candidates = _normalize_candidates(review.get("candidates"))
    for item in candidates:
        field = NODE_TO_FIELD[item["type"]]
        values = report.get(field) if isinstance(report.get(field), list) else []
        content = item["content"]
        if content not in values:
            report[field] = [*values, content]
    if report:
        payload["report"] = report
    payload["node_review"] = {
        "status": str(review.get("status") or ""),
        "source": str(review.get("source") or ""),
        "candidate_count": len(candidates),
    }
    out["result"] = payload
    return out


def ensure_node_review(
    result: Dict[str, Any],
    *,
    node_review_path: str,
    task_path: str = "",
    current_turn_path: str = "",
    work_notes_path: str = "",
    fallback_extractor: Optional[Callable[[str], Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Ensure one turn explicitly records candidates or a reviewed-empty decision."""
    path_text = str(node_review_path or "").strip()
    if not path_text:
        return dict(result or {})
    path = Path(path_text)
    stored = _read_json(path)
    if str(stored.get("status") or "").strip().lower() == "reviewed":
        stored["candidates"] = _normalize_candidates(stored.get("candidates"))
        return _inject_candidates(result, stored)

    explicit, candidates = _report_candidates(result)
    source = "executor_report"
    if not explicit:
        candidates = _work_note_candidates(work_notes_path)
        explicit = bool(candidates)
        source = "work_notes"
    if explicit:
        review = {
            **stored, "schema_version": 1, "status": "reviewed", "source": source,
            "candidates": candidates, "checked_at": _now(),
        }
        _write_json(path, review)
        return _inject_candidates(result, review)

    payload = result.get("result") if isinstance(result.get("result"), dict) else {}
    execution_digest = payload.get("execution_digest") if isinstance(payload.get("execution_digest"), dict) else {}
    context = "\n\n".join(
        part for part in [
            "[完整任务]\n" + _bounded_text(task_path, 5000),
            "[当前轮次]\n" + _bounded_text(current_turn_path, 3000),
            "[执行结果]\n" + str(result.get("message") or "")[:5000],
            "[执行摘要]\n" + json.dumps(execution_digest, ensure_ascii=False, default=str)[:1800] if execution_digest else "",
            "[机器结果]\n" + json.dumps(payload, ensure_ascii=False, default=str)[:5000],
        ] if part.strip().split("\n", 1)[-1].strip()
    )
    extractor = fallback_extractor or _default_fallback
    try:
        extracted = extractor(context)
    except Exception as exc:
        extracted = {"checked": False, "error": str(exc), "candidates": []}
    checked = bool(extracted.get("checked")) if isinstance(extracted, dict) else False
    review = {
        **stored,
        "schema_version": 1,
        "status": "reviewed" if checked else "supplement_failed",
        "source": "supplement_llm",
        "candidates": _normalize_candidates(extracted.get("candidates") if isinstance(extracted, dict) else []),
        "checked_at": _now(),
    }
    if not checked:
        review["error"] = str((extracted or {}).get("error") or "invalid supplement response")[:500]
    _write_json(path, review)
    return _inject_candidates(result, review)

