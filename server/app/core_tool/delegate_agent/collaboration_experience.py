"""Small deterministic journal for collaboration routing experience.

This is deliberately not semantic memory.  It stores capability surveys and
validated sub-task outcomes beside the owning workspace so a later steward can
reuse concrete evidence without searching the user's global memory database.
"""

from __future__ import annotations

import json
import re
from collections import deque
from pathlib import Path
from typing import Any, Dict, Iterable, List, Sequence


MAX_RECORDS = 500


def _terms(value: Any) -> set[str]:
    text = str(value or "").strip().lower()
    terms = set(re.findall(r"[a-z0-9_+-]{2,}", text))
    chinese = "".join(re.findall(r"[\u4e00-\u9fff]", text))
    terms.update(chinese[index:index + 2] for index in range(max(0, len(chinese) - 1)))
    return {item for item in terms if item not in {"这个", "一个", "我们", "任务", "可以", "需要"}}


def read_records(path_value: Path | str, *, limit: int = MAX_RECORDS) -> List[Dict[str, Any]]:
    path = Path(path_value).expanduser()
    if not path.is_file():
        return []
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as handle:
            lines = deque(handle, maxlen=max(1, int(limit or MAX_RECORDS)))
    except OSError:
        return []
    rows: List[Dict[str, Any]] = []
    for line in lines:
        try:
            item = json.loads(line)
        except (TypeError, ValueError):
            continue
        if isinstance(item, dict):
            rows.append(item)
    return rows


def append_record(
    path_value: Path | str,
    record: Dict[str, Any],
    *,
    max_records: int = MAX_RECORDS,
) -> None:
    path = Path(path_value).expanduser()
    rows = read_records(path, limit=max_records)
    record_id = str(record.get("record_id") or "").strip()
    if record_id and any(str(item.get("record_id") or "") == record_id for item in rows):
        return
    rows.append(dict(record))
    rows = rows[-max(1, int(max_records or MAX_RECORDS)):]
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.tmp")
    temp.write_text(
        "\n".join(json.dumps(item, ensure_ascii=False, separators=(",", ":")) for item in rows) + "\n",
        encoding="utf-8",
    )
    temp.replace(path)


def render_relevant_experience(
    path_value: Path | str,
    *,
    task_text: str,
    allowed_providers: Sequence[str] | None = None,
    limit: int = 6,
) -> str:
    allowed = {str(item or "").strip().lower() for item in (allowed_providers or []) if str(item or "").strip()}
    query_terms = _terms(task_text)
    ranked = []
    for index, row in enumerate(read_records(path_value)):
        provider = str(row.get("provider") or "").strip().lower()
        if allowed and provider and provider != "multiple" and provider not in allowed:
            continue
        candidate = " ".join(
            str(row.get(key) or "")
            for key in ("task", "objective", "summary", "capability_summary", "task_kind")
        )
        overlap = len(query_terms & _terms(candidate))
        validated = 2 if row.get("validated") is True or row.get("validation") else 0
        success = 1 if row.get("success") is True or row.get("status") == "completed" else 0
        score = overlap * 3 + validated + success
        if score > 0:
            ranked.append((score, index, row))
    ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
    selected = [item[2] for item in ranked[: max(1, int(limit or 1))]]
    if not selected:
        return ""
    lines = ["Verified/recent collaboration experience (guidance only):"]
    for row in reversed(selected):
        provider = str(row.get("provider") or "multiple").strip()
        kind = str(row.get("record_type") or "outcome").strip()
        summary = str(
            row.get("summary")
            or row.get("capability_summary")
            or row.get("objective")
            or row.get("task")
            or ""
        ).replace("\n", " ").strip()[:260]
        status = str(row.get("status") or ("completed" if row.get("success") else "")).strip()
        lines.append(f"- {kind} · {provider} · {status or 'observed'}: {summary}")
    return "\n".join(lines)


def normalize_provider_list(values: Iterable[Any]) -> List[str]:
    result: List[str] = []
    for value in values:
        item = str(value or "").strip().lower()
        if item and item not in result:
            result.append(item)
    return result
