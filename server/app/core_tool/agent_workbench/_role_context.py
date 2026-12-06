from __future__ import annotations

import json
import re
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Dict, Iterable, List, Sequence, Tuple


PREFERENCES_FILENAME = "PREFERENCES.md"
WORK_LOG_FILENAME = "WORK_LOG.jsonl"
WORK_LOG_MAX_RECORDS = 500
PREFERENCES_MAX_CHARS = 3200
AUTO_START = "<!-- CHACO_AUTO_PREFERENCES_START -->"
AUTO_END = "<!-- CHACO_AUTO_PREFERENCES_END -->"

_DEFAULT_PREFERENCES = """# 角色偏好与行为修正

本文件只保留能复用于后续同类任务的偏好、行为修正、模型建议和 Skill 组合。内容应保持精简；修改已有结论时优先替换或合并原文，不要在末尾不断追加近似条目。

## 用户确认的偏好

- 暂无。

## 行为修正

- 暂无。

## 交付检查

- 最终结果应能直接使用；涉及文件时需确认文件存在且可打开。

<!-- CHACO_AUTO_PREFERENCES_START -->
## 系统根据任务结果维护的建议

- 暂无足够的历史结果。
<!-- CHACO_AUTO_PREFERENCES_END -->
"""


def _read_text(path: Path, *, limit: int = PREFERENCES_MAX_CHARS) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")[:limit].strip()
    except OSError:
        return ""


def _write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.tmp")
    temp.write_text(text.rstrip() + "\n", encoding="utf-8")
    temp.replace(path)


def ensure_role_memory_files(role_root: Path | str) -> Dict[str, str]:
    root = Path(role_root).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    work_log_path = root / WORK_LOG_FILENAME
    if not work_log_path.exists():
        work_log_path.touch()
    # The old preference-learning loop is retired.  PREFERENCES.md is no longer
    # generated; an existing file is left untouched for manual reference.
    preferences_path = root / PREFERENCES_FILENAME
    return {
        "preferences_path": str(preferences_path) if preferences_path.exists() else "",
        "work_log_path": str(work_log_path),
        "role_skills_root": "",
    }


def list_role_skill_paths(role_skills_root: Path | str) -> List[str]:
    root = Path(role_skills_root).expanduser()
    if not root.is_dir():
        return []
    return [str(path.resolve()) for path in sorted(root.rglob("SKILL.md")) if path.is_file()]


def classify_task_kind(text: Any) -> str:
    value = str(text or "").lower()
    groups: Sequence[Tuple[str, Sequence[str]]] = (
        ("presentation", ("ppt", "pptx", "幻灯片", "演示文稿", "presentation", "slide")),
        ("spreadsheet", ("xlsx", "excel", "csv", "表格", "电子表格", "数据透视", "spreadsheet")),
        ("writing", ("文案", "文章", "稿件", "润色", "报告", "说明书", "copywriting", "write")),
        ("local_project", ("代码", "项目", "仓库", "编译", "构建", "启动", "测试", "repository", "build", "run")),
    )
    for kind, markers in groups:
        if any(marker in value for marker in markers):
            return kind
    return "general"


def read_work_records(work_log_path: Path | str, *, limit: int = 300) -> List[Dict[str, Any]]:
    path = Path(work_log_path).expanduser()
    if not path.exists():
        return []
    max_items = max(int(limit or 300), 1)
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as handle:
            lines = deque(handle, maxlen=max_items)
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


def append_work_record(
    work_log_path: Path | str,
    record: Dict[str, Any],
    *,
    max_records: int = WORK_LOG_MAX_RECORDS,
) -> bool:
    """Append once and keep the role journal bounded without losing recency."""
    path = Path(work_log_path).expanduser()
    run_id = str(record.get("run_id") or "").strip()
    records = read_work_records(path, limit=max(1, int(max_records or WORK_LOG_MAX_RECORDS)))
    if run_id and any(str(item.get("run_id") or "") == run_id for item in records):
        return False
    records.append(dict(record))
    records = records[-max(1, int(max_records or WORK_LOG_MAX_RECORDS)):]
    payload = "\n".join(
        json.dumps(item, ensure_ascii=False, separators=(",", ":"))
        for item in records
    )
    _write_text_atomic(path, payload)
    return True


def _related_records(records: Sequence[Dict[str, Any]], task_text: str, *, limit: int = 4) -> List[Dict[str, Any]]:
    task_kind = classify_task_kind(task_text)
    query_terms = _memory_terms(task_text)
    ranked: List[Tuple[int, int, Dict[str, Any]]] = []
    for index, row in enumerate(records):
        candidate = " ".join(
            str(row.get(key) or "")
            for key in ("task", "summary", "task_kind")
        )
        overlap = len(query_terms & _memory_terms(candidate))
        kind_bonus = 4 if str(row.get("task_kind") or "") == task_kind else 0
        status_bonus = 1 if str(row.get("status") or "") == "completed" else 0
        ranked.append((overlap * 3 + kind_bonus + status_bonus, index, row))
    ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
    selected = [item[2] for item in ranked[: max(1, int(limit or 1))] if item[0] > 0]
    return list(reversed(selected))


def _memory_terms(value: Any) -> set[str]:
    text = str(value or "").strip().lower()
    terms = set(re.findall(r"[a-z0-9_+-]{2,}", text))
    chinese = "".join(re.findall(r"[\u4e00-\u9fff]", text))
    terms.update(chinese[index:index + 2] for index in range(max(0, len(chinese) - 1)))
    return {item for item in terms if item not in {"这个", "一个", "我们", "任务", "进行", "可以", "需要"}}


def build_role_context_block(
    *,
    role_root: Path | str,
    task_text: str = "",
    role_path: Path | str | None = None,
    preferences_path: Path | str | None = None,
    work_log_path: Path | str | None = None,
    role_skills_root: Path | str | None = None,
    include_report_contract: bool = True,
) -> str:
    paths = ensure_role_memory_files(role_root)
    root = Path(role_root).expanduser().resolve()
    role_file = Path(role_path).expanduser() if role_path else root / "ROLE.md"
    prefs_file = Path(preferences_path).expanduser() if preferences_path else Path(paths["preferences_path"])
    log_file = Path(work_log_path).expanduser() if work_log_path else Path(paths["work_log_path"])
    skills_root = Path(role_skills_root).expanduser() if role_skills_root else Path(paths["role_skills_root"])
    preference_text = _read_text(prefs_file)
    records = _related_records(read_work_records(log_file), task_text)
    skill_paths = list_role_skill_paths(skills_root)
    lines = [
        "## 角色定义、记忆与 Skills",
        f"- 角色定义：`{role_file}`。它描述固定职责，由角色配置维护；执行时遵循，但不要写入任务过程。",
        f"- 任务记录：`{log_file}`。它是系统维护的精简历史，只用于参考相似任务；不要修改、重写或把聊天全文追加进去。",
        f"- 偏好与行为修正：`{prefs_file}`。执行前遵循其中规则；它必须保持精简，修改结论时以替换、合并旧文为主，不得无限追加。",
        f"- 角色 Skills 目录：`{skills_root}`。这些 Skills 属于角色，切换 CLI 不会改变；本轮先选择相关 Skill，再完整阅读对应 `SKILL.md`。",
    ]
    if preference_text:
        lines.extend(["", "### 当前角色偏好", preference_text])
    if records:
        lines.extend(["", "### 少量相关任务记录"])
        for row in records:
            summary = str(row.get("summary") or row.get("task") or "").replace("\n", " ").strip()[:220]
            provider = str(row.get("cli_provider") or "").strip()
            model = str(row.get("model") or "").strip()
            outcome = str(row.get("status") or "").strip()
            executor = "/".join(part for part in (provider, model) if part) or "未记录执行器"
            lines.append(f"- [{row.get('task_kind') or 'general'}] {outcome} · {executor}：{summary}")
    if skill_paths:
        lines.extend(["", "### 本角色可用 Skills"])
        lines.extend(f"- `{path}`" for path in skill_paths[:40])
    else:
        lines.extend(["", "### 本角色可用 Skills", "- 当前角色尚未分配 Skill；不要声称已使用未列出的 Skill。"])
    if include_report_contract:
        lines.extend(
            [
                "",
                "### 任务结果回报",
                "完成实际任务时，在正常答复末尾附加一行机器可读报告；系统会从用户可见答复中移除它：",
                '<!-- CHACO_WORKBENCH_REPORT {"used_skills":[],"validation":[],"lessons":[]} -->',
                "`used_skills` 只写实际读取并采用的 Skill 名称；`validation` 写实际完成的检查；`lessons` 只写可复用经验。",
            ]
        )
    return "\n".join(lines).strip()


_REPORT_PATTERN = re.compile(r"<!--\s*CHACO_WORKBENCH_REPORT\s*(\{.*?\})\s*-->", re.IGNORECASE | re.DOTALL)


def extract_execution_report(text: Any) -> Tuple[str, Dict[str, List[str]]]:
    value = str(text or "")
    matches = list(_REPORT_PATTERN.finditer(value))
    report: Dict[str, List[str]] = {"used_skills": [], "validation": [], "lessons": []}
    if matches:
        try:
            raw = json.loads(matches[-1].group(1))
        except (TypeError, ValueError):
            raw = {}
        if isinstance(raw, dict):
            for key in report:
                items = raw.get(key)
                if isinstance(items, str):
                    items = [items]
                if isinstance(items, list):
                    report[key] = _dedupe(str(item or "").strip()[:180] for item in items if str(item or "").strip())[:12]
        value = _REPORT_PATTERN.sub("", value).rstrip()
    return value, report


def extract_explicit_preference_signal(text: Any) -> str:
    """Do not infer global preferences from task text with phrase matching.

    Conversation-level semantic memory owns user preference extraction.  A role's
    PREFERENCES.md is intentionally narrower: it is rebuilt from validated task
    outcomes, model/CLI performance and reusable lessons.
    """
    del text
    return ""


def _dedupe(values: Iterable[str]) -> List[str]:
    out: List[str] = []
    seen = set()
    for value in values:
        if not value or value in seen:
            continue
        seen.add(value)
        out.append(value)
    return out


def _bound_preferences(text: str) -> str:
    value = text.strip()
    if len(value) <= PREFERENCES_MAX_CHARS:
        return value
    auto_index = value.find(AUTO_START)
    auto_block = value[auto_index:] if auto_index >= 0 else ""
    room = max(PREFERENCES_MAX_CHARS - len(auto_block) - 120, 800)
    manual = value[:auto_index] if auto_index >= 0 else value
    return (manual[:room].rstrip() + "\n\n> 较早的冗长条目已由系统压缩。\n\n" + auto_block).strip()[:PREFERENCES_MAX_CHARS]


def refresh_preferences_from_work_log(
    role_root: Path | str,
    *,
    allowed_cli_providers: Sequence[str] | None = None,
) -> str:
    paths = ensure_role_memory_files(role_root)
    prefs_path = Path(paths["preferences_path"])
    records = read_work_records(paths["work_log_path"], limit=300)

    executor_stats: Dict[Tuple[str, str, str], List[int]] = defaultdict(lambda: [0, 0, 0])
    skill_stats: Dict[Tuple[str, Tuple[str, ...]], List[int]] = defaultdict(lambda: [0, 0])
    corrections: List[str] = []
    recent_failures: List[str] = []
    reusable_lessons: List[str] = []
    for row in records:
        kind = str(row.get("task_kind") or "general")
        provider = str(row.get("cli_provider") or "").strip()
        model = str(row.get("model") or "").strip()
        status = str(row.get("status") or "").strip()
        completed = status == "completed"
        validated = bool(row.get("validation"))
        if provider and (allowed_cli_providers is None or provider in allowed_cli_providers):
            stat = executor_stats[(kind, provider, model)]
            stat[1] += 1
            stat[0] += int(completed)
            stat[2] += int(completed and validated)
        skills = tuple(_dedupe(str(item or "").strip() for item in (row.get("skills") or []) if str(item or "").strip()))
        if skills:
            stat = skill_stats[(kind, skills)]
            stat[1] += 1
            stat[0] += int(completed)
        signal = str(row.get("preference_signal") or "").strip()
        if signal:
            corrections.append(signal)
        if status == "failed":
            error = re.sub(r"\s+", " ", str(row.get("error") or row.get("summary") or "")).strip()[:180]
            if error:
                recent_failures.append(error)
        if completed:
            reusable_lessons.extend(
                str(item or "").strip()[:180]
                for item in (row.get("lessons") or [])
                if str(item or "").strip()
            )

    auto_lines = [
        AUTO_START,
        "## 系统根据任务结果维护的建议",
        "",
        "以下内容由任务结果重算，不采用无限追加方式；样本少时仅作参考。",
    ]
    if executor_stats:
        by_kind: Dict[str, List[Tuple[Tuple[str, str, str], List[int]]]] = defaultdict(list)
        for key, stat in executor_stats.items():
            if stat[0] >= 2:
                by_kind[key[0]].append((key, stat))
        recommendations: List[str] = []
        for kind, rows in sorted(by_kind.items()):
            key, stat = max(rows, key=lambda item: (item[1][0] / max(item[1][1], 1), item[1][2], item[1][1]))
            _, provider, model = key
            label = f"{provider} / {model}" if model else provider
            recommendations.append(f"- {kind}：{label}（完成 {stat[0]}/{stat[1]}，含验证 {stat[2]} 次）")
        if recommendations:
            auto_lines.extend(["", "### CLI / 模型建议", *recommendations])
    if skill_stats:
        by_kind_skills: Dict[str, List[Tuple[Tuple[str, Tuple[str, ...]], List[int]]]] = defaultdict(list)
        for key, stat in skill_stats.items():
            if stat[0] >= 2:
                by_kind_skills[key[0]].append((key, stat))
        recommendations = []
        for kind, rows in sorted(by_kind_skills.items()):
            key, stat = max(rows, key=lambda item: (item[1][0] / max(item[1][1], 1), item[1][1]))
            recommendations.append(f"- {kind}：{' → '.join(key[1])}（完成 {stat[0]}/{stat[1]}）")
        if recommendations:
            auto_lines.extend(["", "### Skill 组合建议", *recommendations])
    deduped_lessons = _dedupe(reusable_lessons)[-6:]
    if deduped_lessons:
        auto_lines.extend(["", "### 已验证的可复用做法"])
        auto_lines.extend(f"- {item}" for item in deduped_lessons)
    deduped_corrections = _dedupe(corrections)[-6:]
    if deduped_corrections:
        auto_lines.extend(["", "### 用户明确提出的偏好或修正"])
        auto_lines.extend(f"- {item}" for item in deduped_corrections)
    deduped_failures = _dedupe(recent_failures)[-3:]
    if deduped_failures:
        auto_lines.extend(["", "### 近期需规避"])
        auto_lines.extend(f"- {item}" for item in deduped_failures)
    if len(auto_lines) == 4:
        auto_lines.extend(["", "- 暂无足够的历史结果。"])
    auto_lines.append(AUTO_END)
    auto_block = "\n".join(auto_lines)

    current = _read_text(prefs_path) or _DEFAULT_PREFERENCES.strip()
    start = current.find(AUTO_START)
    end = current.find(AUTO_END)
    if start >= 0 and end >= start:
        updated = current[:start].rstrip() + "\n\n" + auto_block + current[end + len(AUTO_END):]
    else:
        updated = current.rstrip() + "\n\n" + auto_block
    updated = _bound_preferences(updated)
    _write_text_atomic(prefs_path, updated)
    return str(prefs_path)
