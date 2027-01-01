from __future__ import annotations

import json
import hashlib
import logging
import re
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from server.app.core_tool.core.global_params import DATA_PATH

logger = logging.getLogger(__name__)

NODE_TYPES = {
    "decision",
    "effective_practice",
    "innovation",
    "user_preference",
    "work_lesson",
    "risk",
    "followup",
    "artifact",
}

NODE_LABELS = {
    "decision": "关键决策",
    "effective_practice": "已验证做法",
    "innovation": "创新点",
    "user_preference": "用户反馈",
    "work_lesson": "工作心得",
    "risk": "风险修正",
    "followup": "后续事项",
    "artifact": "重要交付",
}

PROMOTABLE_NODE_TYPES = {
    "decision", "effective_practice", "innovation", "user_preference", "work_lesson", "risk"
}

# A functional domain is an index over task packages.  It deliberately does
# not change a package's project ownership or a graph node's source of truth.
# Extracted project nodes are usable by default. User edits/deletion/ignore are
# corrective controls, not an approval queue.
CARD_SOURCE_TYPES = {
    "decision", "effective_practice", "innovation", "work_lesson", "risk"
}
CARD_LIMITS = {
    "title": 40,
    "applicable_when": 80,
    "recommended_practice": 180,
    "risk_boundary": 80,
    "evidence": 120,
}

REPORT_FIELD_MAP = {
    "key_decisions": "decision",
    "effective_practices": "effective_practice",
    "innovations": "innovation",
    "user_preference_signals": "user_preference",
    "reusable_lessons": "work_lesson",
    "work_lessons": "work_lesson",
    "risks_or_unresolved_issues": "risk",
    "blockers": "risk",
    "recommended_next_steps": "followup",
    "next_steps": "followup",
    "deliverables": "artifact",
}

REPORT_HEADING_MAP = {
    "completion status": "completion_status",
    "完成状态": "completion_status",
    "task summary": "task_summary",
    "任务摘要": "task_summary",
    "key decisions": "key_decisions",
    "关键决策": "key_decisions",
    "effective practices": "effective_practices",
    "有效做法": "effective_practices",
    "已验证做法": "effective_practices",
    "innovations": "innovations",
    "创新点": "innovations",
    "explicit user preference signals": "user_preference_signals",
    "user preference signals": "user_preference_signals",
    "用户反馈": "user_preference_signals",
    "用户偏好信号": "user_preference_signals",
    "reusable lessons": "reusable_lessons",
    "work lessons": "work_lessons",
    "可复用经验": "reusable_lessons",
    "工作心得": "work_lessons",
    "risks or unresolved issues": "risks_or_unresolved_issues",
    "风险或未解决问题": "risks_or_unresolved_issues",
    "风险修正": "risks_or_unresolved_issues",
    "blockers": "blockers",
    "阻塞事项": "blockers",
    "recommended next steps": "recommended_next_steps",
    "后续事项": "recommended_next_steps",
    "deliverables": "deliverables",
    "重要交付": "deliverables",
    "交付物": "deliverables",
}

_GENERIC_NODE_TEXT = {
    "done", "completed", "complete", "success", "successful", "passed",
    "完成", "已完成", "任务完成", "成功", "运行成功", "测试通过", "构建通过",
}


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _loads(value: Any, fallback: Any) -> Any:
    if isinstance(value, (dict, list)):
        return value
    try:
        parsed = json.loads(str(value or ""))
    except Exception:
        return fallback
    return parsed


def _short(value: Any, limit: int = 240) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text[:limit]


def _items(value: Any, *, limit: int = 12) -> List[str]:
    if isinstance(value, str):
        raw = [line.strip().lstrip("-* ").strip() for line in value.splitlines()]
    elif isinstance(value, list):
        raw = [str(item or "").strip() for item in value]
    else:
        raw = []
    result: List[str] = []
    seen = set()
    for item in raw:
        if not item or item.lower() in {"none", "n/a", "无", "暂无"}:
            continue
        key = re.sub(r"\s+", " ", item).strip().lower()
        if key in seen:
            continue
        seen.add(key)
        result.append(item[:1200])
        if len(result) >= limit:
            break
    return result


_EXPERIENCE_TERM_ALIASES = {
    "剪片": "剪辑",
    "剪辑": "剪片",
    "短视频": "视频",
    "演示文稿": "ppt",
    "幻灯片": "ppt",
    "配音": "音频",
    "音频": "配音",
    "演讲稿": "演讲",
}


def _experience_terms(value: Any) -> set[str]:
    """Small dependency-free lexical matcher for active task experience.

    A few common Chinese production terms are folded onto each other so a
    natural request like “剪片” can still match a card written as “剪辑”.
    This is deliberately a small alias table, not a second semantic index.
    """
    text = str(value or "").strip().lower()
    latin = set(re.findall(r"[a-z0-9_+-]{2,}", text))
    chinese = "".join(re.findall(r"[\u4e00-\u9fff]", text))
    chinese_terms = {chinese[index:index + 2] for index in range(max(0, len(chinese) - 1))}
    if len(chinese) == 1:
        chinese_terms.add(chinese)
    terms = latin | chinese_terms
    for term in list(terms):
        alias = _EXPERIENCE_TERM_ALIASES.get(term)
        if alias:
            terms.add(alias)
    return terms


def _project_profile_text(value: Any) -> str:
    """Bound a project/task profile to durable matching signals, not raw logs."""
    if isinstance(value, str):
        return _short(value, 1600)
    if not isinstance(value, dict):
        return ""
    parts: List[str] = []
    for key in ("title", "project_title", "functional_scope", "user_goal", "goal", "background", "summary"):
        text = _short(value.get(key), 320)
        if text:
            parts.append(text)
    for key in ("requirements", "deliverables", "constraints", "success_criteria"):
        values = value.get(key)
        if isinstance(values, list):
            parts.extend(_short(item, 180) for item in values[:8] if _short(item, 180))
    return _short(" ".join(parts), 1600)


def _experience_retrieval_text(query: Any, profile: Any) -> str:
    """Build a compact semantic query that favors task identity over formatting detail."""
    if isinstance(profile, dict):
        parts: List[str] = []
        for key in ("title", "project_title", "functional_scope", "user_goal", "goal"):
            text = _short(profile.get(key), 360)
            if text:
                parts.append(text)
        for key in ("deliverables", "success_criteria"):
            values = profile.get(key)
            if isinstance(values, list):
                parts.extend(_short(item, 160) for item in values[:4] if _short(item, 160))
        if parts:
            return _short(" ".join(parts), 1200)
    return _short(query, 1200)


def _semantic_experience_scores(query: str, candidates: List[str]) -> List[Optional[float]]:
    """Batch cosine scores using the shared local encoder; unavailable means lexical fallback."""
    if not query or not candidates:
        return [None] * len(candidates)
    try:
        from server.app.core_tool.core.main_manager.resource_manager import resource_manager
        import numpy as np

        encoder = resource_manager.get_encoder()
        vectors = np.asarray(encoder.encode([query, *candidates], normalize_embeddings=True))
        query_vector = vectors[0]
        scores: List[Optional[float]] = []
        for vector in vectors[1:]:
            score = float(np.dot(query_vector, vector))
            scores.append(score if np.isfinite(score) else None)
        return scores
    except Exception as exc:
        logger.info("Semantic experience recall unavailable; using lexical fallback: %s", exc)
        return [None] * len(candidates)


def _is_meaningful_node(node_type: str, value: Any) -> bool:
    """Reject status/log noise; semantic selection is primarily enforced by the protocol."""
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if not text:
        return False
    normalized = re.sub(r"[\s。.!！,，;；:：]+", "", text).lower()
    if normalized in _GENERIC_NODE_TEXT:
        return False
    if node_type not in {"artifact", "followup"} and len(normalized) < 6:
        return False
    return True


def _node_source_key(task_id: str, node_type: str, content: str) -> str:
    normalized = re.sub(r"\s+", " ", str(content or "")).strip().lower()
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:20]
    return f"{task_id}:{node_type}:{digest}"


def _functional_domain_key(value: Any) -> str:
    """Stable key for a package-purpose domain without inventing a new fact."""
    normalized = re.sub(r"\s+", " ", str(value or "")).strip().lower()
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:20]
    return f"domain-{digest}"


def _experience_card_key(domain_id: str, node_id: str) -> str:
    digest = hashlib.sha256(f"{domain_id}:{node_id}".encode("utf-8")).hexdigest()[:20]
    return f"card-{digest}"


def _domain_similarity(left: Any, right: Any) -> float:
    """Lexical near-duplicate check for free-text functional scopes.

    This is intentionally small and deterministic: it only folds scopes whose
    vocabulary is overwhelmingly shared (for example several wordings of
    "academic PPT + script delivery"), not merely related topics.
    """
    left_terms = _experience_terms(left)
    right_terms = _experience_terms(right)
    if not left_terms or not right_terms:
        return 0.0
    intersection = left_terms & right_terms
    if len(intersection) < 4:
        return 0.0
    return len(intersection) / max(1, min(len(left_terms), len(right_terms)))


def _practice_similarity(left: Any, right: Any) -> float:
    left_text = re.sub(r"\s+", "", str(left or "")).strip().lower()
    right_text = re.sub(r"\s+", "", str(right or "")).strip().lower()
    if not left_text or not right_text:
        return 0.0
    if left_text == right_text:
        return 1.0
    left_terms = _experience_terms(left_text)
    right_terms = _experience_terms(right_text)
    union = left_terms | right_terms
    return len(left_terms & right_terms) / max(1, len(union))


def _best_risk_boundary(content: Any, risks: List[str]) -> str:
    if not risks:
        return ""
    node_terms = _experience_terms(content)
    if not node_terms:
        return risks[0]
    best, best_score = risks[0], 0.0
    for risk in risks:
        risk_terms = _experience_terms(risk)
        union = node_terms | risk_terms
        score = len(node_terms & risk_terms) / max(1, len(union))
        if score > best_score:
            best, best_score = risk, score
    return best if best_score >= 0.12 else risks[0]


def _project_capture_enabled(conversation_id: str) -> bool:
    cid = str(conversation_id or "").strip()
    if not cid:
        return False
    try:
        from server.app.core_tool.delegate_agent.agent_threads import (
            conversation_agent_store,
        )

        return conversation_agent_store.get_project_capture(cid)
    except Exception:
        return False


class ProjectMemoryService:
    """Persistent project/task graph; nodes are active until corrected or removed."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        root = Path(DATA_PATH) / "project_memory"
        root.mkdir(parents=True, exist_ok=True)
        self.db_path = Path(db_path or (root / "project_memory.db"))
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._last_sync = 0.0
        self._ensure_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=20)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    @contextmanager
    def _connection(self):
        conn = self._connect()
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _ensure_schema(self) -> None:
        with self._connection() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS projects (
                    project_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    title_source TEXT NOT NULL DEFAULT 'conversation',
                    summary TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'active',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS tasks (
                    task_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    user_goal TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'running',
                    agent_slot_id TEXT NOT NULL DEFAULT '',
                    thread_id TEXT NOT NULL DEFAULT '',
                    package_path TEXT NOT NULL DEFAULT '',
                    package_json TEXT NOT NULL DEFAULT '{}',
                    report_json TEXT NOT NULL DEFAULT '{}',
                    artifacts_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(project_id) REFERENCES projects(project_id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS nodes (
                    node_id TEXT PRIMARY KEY,
                    source_key TEXT NOT NULL UNIQUE,
                    project_id TEXT NOT NULL,
                    task_id TEXT,
                    node_type TEXT NOT NULL,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    review_status TEXT NOT NULL DEFAULT 'kept',
                    promoted_to_work INTEGER NOT NULL DEFAULT 0,
                    promoted_memory_id TEXT NOT NULL DEFAULT '',
                    evidence TEXT NOT NULL DEFAULT '',
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(project_id) REFERENCES projects(project_id) ON DELETE CASCADE,
                    FOREIGN KEY(task_id) REFERENCES tasks(task_id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS functional_domains (
                    domain_id TEXT PRIMARY KEY,
                    label TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    description TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS task_functional_domains (
                    task_id TEXT NOT NULL,
                    domain_id TEXT NOT NULL,
                    domain_role TEXT NOT NULL DEFAULT 'primary',
                    source TEXT NOT NULL DEFAULT 'package_functional_scope',
                    confidence REAL NOT NULL DEFAULT 1.0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY(task_id, domain_id),
                    FOREIGN KEY(task_id) REFERENCES tasks(task_id) ON DELETE CASCADE,
                    FOREIGN KEY(domain_id) REFERENCES functional_domains(domain_id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS experience_cards (
                    card_id TEXT PRIMARY KEY,
                    domain_id TEXT NOT NULL,
                    task_id TEXT NOT NULL,
                    node_id TEXT NOT NULL,
                    card_kind TEXT NOT NULL,
                    title TEXT NOT NULL,
                    applicable_when TEXT NOT NULL DEFAULT '',
                    recommended_practice TEXT NOT NULL DEFAULT '',
                    risk_boundary TEXT NOT NULL DEFAULT '',
                    evidence TEXT NOT NULL DEFAULT '',
                    source_node_ids_json TEXT NOT NULL DEFAULT '[]',
                    support_count INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(domain_id,node_id),
                    FOREIGN KEY(domain_id) REFERENCES functional_domains(domain_id) ON DELETE CASCADE,
                    FOREIGN KEY(task_id) REFERENCES tasks(task_id) ON DELETE CASCADE,
                    FOREIGN KEY(node_id) REFERENCES nodes(node_id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS pending_sync (
                    sync_key TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    task_id TEXT NOT NULL,
                    record_json TEXT NOT NULL,
                    result_json TEXT NOT NULL DEFAULT '{}',
                    last_error TEXT NOT NULL DEFAULT '',
                    attempt_count INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_tasks_project ON tasks(project_id, updated_at DESC);
                CREATE INDEX IF NOT EXISTS idx_nodes_project ON nodes(project_id, review_status, updated_at DESC);
                CREATE INDEX IF NOT EXISTS idx_nodes_task ON nodes(task_id, node_type);
                CREATE INDEX IF NOT EXISTS idx_task_functional_domains_domain ON task_functional_domains(domain_id, task_id);
                CREATE INDEX IF NOT EXISTS idx_experience_cards_domain ON experience_cards(domain_id, updated_at DESC);
                CREATE INDEX IF NOT EXISTS idx_experience_cards_task ON experience_cards(task_id, card_kind);
                CREATE INDEX IF NOT EXISTS idx_pending_sync_project ON pending_sync(project_id, updated_at DESC);
                """
            )
            project_columns = {
                str(row["name"]) for row in conn.execute("PRAGMA table_info(projects)").fetchall()
            }
            if "title_source" not in project_columns:
                conn.execute(
                    "ALTER TABLE projects ADD COLUMN title_source TEXT NOT NULL DEFAULT 'legacy'"
                )
                conn.execute(
                    """UPDATE projects
                          SET title_source=CASE
                            WHEN title='' OR title=project_id THEN 'legacy'
                            WHEN EXISTS(
                                SELECT 1 FROM tasks
                                 WHERE tasks.project_id=projects.project_id
                                   AND tasks.title=projects.title
                            ) THEN 'legacy_task'
                            ELSE 'manual'
                          END"""
                )
            # Legacy `candidate` meant "not reviewed yet". The product now
            # treats every undeleted/unignored node as usable by default.
            conn.execute("UPDATE nodes SET review_status='kept' WHERE review_status='candidate'")

    @staticmethod
    def _sync_identity(record: Dict[str, Any]) -> tuple[str, str, str]:
        project_id = str(record.get("conversation_id") or "").strip()
        task_id = str(record.get("package_id") or record.get("task_id") or "").strip()
        return project_id, task_id, f"{project_id}:{task_id}" if project_id and task_id else ""

    def _queue_failed_sync(self, record: Dict[str, Any], *, result: Any, error: Exception) -> Dict[str, Any]:
        project_id, task_id, sync_key = self._sync_identity(record)
        if not sync_key:
            return {"queued": False, "reason": "record_has_no_project_or_task"}
        now = _now()
        with self._lock, self._connection() as conn:
            conn.execute(
                """INSERT INTO pending_sync(sync_key,project_id,task_id,record_json,result_json,last_error,attempt_count,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(sync_key) DO UPDATE SET
                     record_json=excluded.record_json,result_json=excluded.result_json,last_error=excluded.last_error,
                     attempt_count=pending_sync.attempt_count+1,updated_at=excluded.updated_at""",
                (
                    sync_key, project_id, task_id, _json(record), _json(result or {}), str(error)[:800],
                    1, now, now,
                ),
            )
        return {"queued": True, "project_id": project_id, "task_id": task_id, "error": str(error)[:800]}

    def sync_task_record_or_queue(self, record: Dict[str, Any], *, result: Any = None) -> Dict[str, Any]:
        """Synchronise immediately, but preserve a retryable record on failure.

        Project indexing must never block dispatch, yet an indexing failure must
        be observable and recoverable rather than silently dropping the graph
        update.
        """
        try:
            self.sync_task_record(record, result=result)
        except Exception as exc:
            return self._queue_failed_sync(record, result=result, error=exc)
        project_id, task_id, sync_key = self._sync_identity(record)
        if sync_key:
            with self._lock, self._connection() as conn:
                conn.execute("DELETE FROM pending_sync WHERE sync_key=?", (sync_key,))
        return {"queued": False, "synced": True, "project_id": project_id, "task_id": task_id}

    def retry_pending_sync(self, *, project_id: str = "", limit: int = 40) -> Dict[str, int]:
        """Retry a bounded batch of persisted project-index updates."""
        pid = str(project_id or "").strip()
        with self._connection() as conn:
            if pid:
                rows = conn.execute(
                    "SELECT * FROM pending_sync WHERE project_id=? ORDER BY updated_at LIMIT ?",
                    (pid, max(1, min(int(limit), 200))),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM pending_sync ORDER BY updated_at LIMIT ?",
                    (max(1, min(int(limit), 200)),),
                ).fetchall()
        retried = synced = failed = 0
        for row in rows:
            retried += 1
            pending = dict(row)
            record = _loads(pending.get("record_json"), {})
            result = _loads(pending.get("result_json"), {})
            if not isinstance(record, dict):
                failed += 1
                continue
            try:
                self.sync_task_record(record, result=result)
            except Exception as exc:
                failed += 1
                with self._lock, self._connection() as conn:
                    conn.execute(
                        "UPDATE pending_sync SET last_error=?,attempt_count=attempt_count+1,updated_at=? WHERE sync_key=?",
                        (str(exc)[:800], _now(), str(pending.get("sync_key") or "")),
                    )
                continue
            with self._lock, self._connection() as conn:
                conn.execute("DELETE FROM pending_sync WHERE sync_key=?", (str(pending.get("sync_key") or ""),))
            synced += 1
        return {"retried": retried, "synced": synced, "failed": failed}

    def pending_sync_status(self, *, project_id: str = "", limit: int = 40) -> Dict[str, Any]:
        pid = str(project_id or "").strip()
        with self._connection() as conn:
            if pid:
                total = conn.execute("SELECT COUNT(*) FROM pending_sync WHERE project_id=?", (pid,)).fetchone()[0]
                rows = conn.execute(
                    "SELECT project_id,task_id,last_error,attempt_count,created_at,updated_at FROM pending_sync WHERE project_id=? ORDER BY updated_at DESC LIMIT ?",
                    (pid, max(1, min(int(limit), 100))),
                ).fetchall()
            else:
                total = conn.execute("SELECT COUNT(*) FROM pending_sync").fetchone()[0]
                rows = conn.execute(
                    "SELECT project_id,task_id,last_error,attempt_count,created_at,updated_at FROM pending_sync ORDER BY updated_at DESC LIMIT ?",
                    (max(1, min(int(limit), 100)),),
                ).fetchall()
        return {"pending_count": int(total or 0), "items": [dict(row) for row in rows]}

    @staticmethod
    def _domain_label_for_task(package: Dict[str, Any], *, title: str, user_goal: str) -> str:
        """Use the task contract's declared functional scope as the domain.

        This intentionally does not ask an LLM to invent a category: the
        package's functional scope is already the stable, user/supervisor
        supplied statement of what kind of work the package is for.  Older
        packages without one retain a bounded title/goal fallback.
        """
        scope = _short(package.get("functional_scope"), 120)
        return scope or _short(user_goal or title, 120)

    def _sync_task_functional_domain(
        self,
        conn: sqlite3.Connection,
        *,
        task_id: str,
        package: Dict[str, Any],
        title: str,
        user_goal: str,
        now: str,
    ) -> str:
        label = self._domain_label_for_task(package, title=title, user_goal=user_goal)
        # Functional domains are a separate, derived index.  Replacing the
        # automatic link on a package edit is safe; it never moves the task.
        conn.execute("DELETE FROM task_functional_domains WHERE task_id=? AND source='package_functional_scope'", (task_id,))
        if not label:
            return ""
        domain_id = _functional_domain_key(label)
        # Reuse a near-identical existing scope instead of creating another
        # "PPT + script" variant.  Exact key remains the fallback for a new one.
        best_id, best_score = "", 0.0
        for row in conn.execute("SELECT domain_id,label FROM functional_domains").fetchall():
            score = _domain_similarity(label, row["label"])
            if score > best_score:
                best_id, best_score = str(row["domain_id"]), score
        if best_id and best_score >= 0.62:
            domain_id = best_id
            conn.execute(
                "UPDATE functional_domains SET updated_at=? WHERE domain_id=?",
                (now, domain_id),
            )
        else:
            conn.execute(
                """INSERT INTO functional_domains(domain_id,label,description,created_at,updated_at)
                   VALUES(?,?,?,?,?)
                   ON CONFLICT(domain_id) DO UPDATE SET label=excluded.label,updated_at=excluded.updated_at""",
                (domain_id, label, "任务包功能用途的跨项目索引", now, now),
            )
        conn.execute(
            """INSERT INTO task_functional_domains(task_id,domain_id,domain_role,source,confidence,created_at,updated_at)
               VALUES(?,?,?,?,?,?,?)
               ON CONFLICT(task_id,domain_id) DO UPDATE SET
                 domain_role=excluded.domain_role,source=excluded.source,confidence=excluded.confidence,updated_at=excluded.updated_at""",
            (task_id, domain_id, "primary", "package_functional_scope", 1.0, now, now),
        )
        return domain_id

    def _refresh_experience_cards_for_task(self, conn: sqlite3.Connection, *, task_id: str, now: str) -> None:
        """Build short ReasoningBank-style cards from active graph evidence.

        The card is a read model: deleting/rebuilding it cannot alter a graph
        node, task package, or project. A card has one active source node so
        each recommendation remains auditable and bounded.
        """
        domains = [dict(row) for row in conn.execute(
            """SELECT d.domain_id,d.label FROM functional_domains d
                 JOIN task_functional_domains td ON td.domain_id=d.domain_id
                WHERE td.task_id=?""",
            (task_id,),
        ).fetchall()]
        if not domains:
            conn.execute("DELETE FROM experience_cards WHERE task_id=?", (task_id,))
            return
        task = conn.execute("SELECT title,user_goal FROM tasks WHERE task_id=?", (task_id,)).fetchone()
        if not task:
            return
        nodes = [dict(row) for row in conn.execute(
            """SELECT node_id,node_type,title,content,evidence,promoted_to_work,metadata_json
                 FROM nodes
                WHERE task_id=? AND review_status='kept' AND node_type IN ({})
                ORDER BY updated_at DESC""".format(",".join("?" for _ in CARD_SOURCE_TYPES)),
            [task_id, *sorted(CARD_SOURCE_TYPES)],
        ).fetchall()]
        active_node_ids = {str(node["node_id"]) for node in nodes}
        if active_node_ids:
            placeholders = ",".join("?" for _ in active_node_ids)
            conn.execute(
                f"DELETE FROM experience_cards WHERE task_id=? AND node_id NOT IN ({placeholders})",
                [task_id, *sorted(active_node_ids)],
            )
        else:
            conn.execute("DELETE FROM experience_cards WHERE task_id=?", (task_id,))
            return

        risks = [_short(node.get("content"), CARD_LIMITS["risk_boundary"]) for node in nodes if node.get("node_type") == "risk"]
        task_hint = _short(task["user_goal"] or task["title"], 52)
        for domain in domains:
            domain_id = str(domain["domain_id"])
            domain_label = _short(domain["label"], 62)
            for node in nodes:
                node_id = str(node["node_id"])
                kind = str(node["node_type"])
                metadata = _loads(node.get("metadata_json"), {})
                is_audit = str(metadata.get("source") or "") == "audit"
                practice = _short(
                    metadata.get("recommended_practice") if is_audit else None,
                    CARD_LIMITS["recommended_practice"],
                ) or _short(node.get("content"), CARD_LIMITS["recommended_practice"])
                if kind == "risk":
                    risk_boundary = _short(
                        metadata.get("risk_boundary") if is_audit else practice,
                        CARD_LIMITS["risk_boundary"],
                    ) or practice
                    if not is_audit:
                        practice = _short(
                            f"先核对风险条件：{practice}", CARD_LIMITS["recommended_practice"]
                        )
                else:
                    risk_boundary = _short(
                        metadata.get("risk_boundary") if is_audit else "",
                        CARD_LIMITS["risk_boundary"],
                    ) or _best_risk_boundary(node.get("content"), risks)
                applicable_prefix = (
                    str(metadata.get("criterion") or "").strip()
                    if is_audit else ""
                )
                applicable = _short(
                    (f"验收项：{applicable_prefix}；" if applicable_prefix else "")
                    + f"用途域：{domain_label}"
                    + (f"；任务：{task_hint}" if task_hint else ""),
                    CARD_LIMITS["applicable_when"],
                )
                evidence = _short(
                    metadata.get("evidence") if is_audit else None,
                    CARD_LIMITS["evidence"],
                ) or _short(node.get("evidence") or task["title"], CARD_LIMITS["evidence"])
                card_id = _experience_card_key(domain_id, node_id)
                conn.execute(
                    """INSERT INTO experience_cards(
                         card_id,domain_id,task_id,node_id,card_kind,title,applicable_when,recommended_practice,
                         risk_boundary,evidence,source_node_ids_json,support_count,created_at,updated_at
                       ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(domain_id,node_id) DO UPDATE SET
                         card_id=excluded.card_id,domain_id=excluded.domain_id,task_id=excluded.task_id,
                         card_kind=excluded.card_kind,title=excluded.title,applicable_when=excluded.applicable_when,
                         recommended_practice=excluded.recommended_practice,risk_boundary=excluded.risk_boundary,
                         evidence=excluded.evidence,source_node_ids_json=excluded.source_node_ids_json,
                         updated_at=excluded.updated_at""",
                    (
                        card_id, domain_id, task_id, node_id, kind,
                        _short(node.get("title") or practice, CARD_LIMITS["title"]), applicable, practice,
                        risk_boundary, evidence, _json([node_id]), 1, now, now,
                    ),
                )
        # Support means independently completed task packages that contributed
        # a substantially similar active lesson to the same domain. Exact
        # string equality undercounted paraphrases; 0.9 lexical overlap keeps
        # this conservative while folding wording variants.
        for domain in domains:
            rows = [dict(row) for row in conn.execute(
                """SELECT card_id,task_id,card_kind,recommended_practice
                     FROM experience_cards WHERE domain_id=?""",
                (str(domain["domain_id"]),),
            ).fetchall()]
            for row in rows:
                supporting_tasks = {
                    str(peer.get("task_id") or "")
                    for peer in rows
                    if str(peer.get("task_id") or "")
                    and str(peer.get("card_kind") or "") == str(row.get("card_kind") or "")
                    and _practice_similarity(
                        row.get("recommended_practice"), peer.get("recommended_practice")
                    ) >= 0.9
                }
                conn.execute(
                    "UPDATE experience_cards SET support_count=? WHERE card_id=?",
                    (max(1, len(supporting_tasks)), str(row.get("card_id") or "")),
                )

    def _refresh_functional_index_for_task(self, conn: sqlite3.Connection, *, task_id: str, now: str) -> None:
        task = conn.execute("SELECT title,user_goal,package_json FROM tasks WHERE task_id=?", (task_id,)).fetchone()
        if not task:
            return
        package = _loads(task["package_json"], {})
        package = package if isinstance(package, dict) else {}
        self._sync_task_functional_domain(
            conn,
            task_id=task_id,
            package=package,
            title=str(task["title"] or ""),
            user_goal=str(task["user_goal"] or ""),
            now=now,
        )
        self._refresh_experience_cards_for_task(conn, task_id=task_id, now=now)
        conn.execute(
            "DELETE FROM functional_domains WHERE domain_id NOT IN (SELECT DISTINCT domain_id FROM task_functional_domains)"
        )

    def refresh_functional_index_for_task(self, task_id: str) -> None:
        """Publicly small refresh hook used after a human node review."""
        wanted = str(task_id or "").strip()
        if not wanted:
            return
        with self._lock, self._connection() as conn:
            self._refresh_functional_index_for_task(conn, task_id=wanted, now=_now())

    def _sync_project_event(self, project_id: str) -> None:
        """Refresh the one-event fact projection for a project (global only)."""
        if globals().get("project_memory_service") is not self:
            return
        if not _project_capture_enabled(project_id):
            return
        try:
            from .project_event_projector import project_event_projector

            project_event_projector.sync_project(project_id)
        except Exception:
            logger.debug("project event projection failed", exc_info=True)

    def _sync_primary_packages(self) -> None:
        """Only the process-global service may scan the shared task folders.

        Temporary services are used by tests and isolated inspections; scanning
        the global conversations folder into their local SQLite database would
        leak unrelated projects and make their indexes non-deterministic.
        """
        if globals().get("project_memory_service") is self:
            self.sync_from_task_packages()

    def functional_index(self, *, limit: int = 80) -> Dict[str, Any]:
        self._sync_primary_packages()
        with self._connection() as conn:
            domains = [dict(row) for row in conn.execute(
                """SELECT d.*,
                       (SELECT COUNT(*) FROM task_functional_domains td WHERE td.domain_id=d.domain_id) AS task_count,
                       (SELECT COUNT(*) FROM experience_cards c WHERE c.domain_id=d.domain_id) AS card_count,
                       (SELECT MAX(c.updated_at) FROM experience_cards c WHERE c.domain_id=d.domain_id) AS last_card_at
                    FROM functional_domains d
                   ORDER BY COALESCE(last_card_at,d.updated_at) DESC, d.label ASC LIMIT ?""",
                (max(1, min(int(limit), 300)),),
            ).fetchall()]
        return {"domains": domains, "count": len(domains)}

    def functional_domain(self, domain_id: str) -> Dict[str, Any]:
        self._sync_primary_packages()
        wanted = str(domain_id or "").strip()
        with self._connection() as conn:
            domain = conn.execute("SELECT * FROM functional_domains WHERE domain_id=?", (wanted,)).fetchone()
            if not domain:
                return {}
            tasks = [dict(row) for row in conn.execute(
                """SELECT t.task_id,t.project_id,t.title,t.user_goal,t.status,td.domain_role,td.source,td.confidence
                     FROM tasks t JOIN task_functional_domains td ON td.task_id=t.task_id
                    WHERE td.domain_id=? ORDER BY t.updated_at DESC""",
                (wanted,),
            ).fetchall()]
            cards = [dict(row) for row in conn.execute(
                "SELECT * FROM experience_cards WHERE domain_id=? ORDER BY support_count DESC,updated_at DESC",
                (wanted,),
            ).fetchall()]
        for card in cards:
            card["source_node_ids"] = _loads(card.pop("source_node_ids_json", "[]"), [])
        return {"domain": dict(domain), "tasks": tasks, "cards": cards}

    def retrieve_related_task_experience(
        self,
        query: str,
        *,
        exclude_task_id: str = "",
        current_task_id: str = "",
        project_id: str = "",
        project_profile: Optional[Dict[str, Any]] = None,
        limit: int = 3,
        sync_index: bool = True,
    ) -> List[Dict[str, Any]]:
        """Return short active experience cards from related functional domains.

        This replaces flat node recall.  The source graph still supplies the
        evidence, while the functional index is the primary routing signal and
        a bounded project profile is a secondary ranking signal. Raw logs,
        Ignored/deleted nodes and unfinished-task observations remain excluded.
        """
        retrieval_text = _experience_retrieval_text(query, project_profile)
        terms = _experience_terms(retrieval_text)
        if not terms:
            return []
        # Package opening is the source-of-truth recall point and refreshes the
        # derived index.  Prompt-time scouts intentionally skip this expensive
        # filesystem sync; they may only inspect the already persisted index.
        if sync_index:
            self._sync_primary_packages()
        excluded = str(exclude_task_id or "").strip()
        current_task = str(current_task_id or "").strip()
        current_project_id = str(project_id or "").strip()
        current_profile_text = _project_profile_text(project_profile or {})
        current_project_risks: List[str] = []
        current_project_guard_ids: set[str] = set()
        with self._connection() as conn:
            if current_project_id:
                current_project = conn.execute(
                    "SELECT title,summary FROM projects WHERE project_id=?", (current_project_id,)
                ).fetchone()
                if current_project:
                    current_profile_text = _short(
                        " ".join(part for part in (
                            current_profile_text, current_project["title"], current_project["summary"],
                        ) if part),
                        1800,
                    )
                guard_rows = conn.execute(
                    """SELECT node_id,node_type,content FROM nodes
                         WHERE project_id=? AND review_status='kept' AND node_type IN ('decision','risk')
                         ORDER BY updated_at DESC LIMIT 12""",
                    (current_project_id,),
                ).fetchall()
                for row in guard_rows:
                    text = _short(row["content"], 180)
                    if row["node_id"]:
                        current_project_guard_ids.add(str(row["node_id"]))
                    if text:
                        current_profile_text = _short(f"{current_profile_text} {text}", 1800)
                        if row["node_type"] == "risk" and len(current_project_risks) < 3:
                            current_project_risks.append(text)
        current_project_terms = _experience_terms(current_profile_text)
        sql = """SELECT c.card_id,c.domain_id,c.task_id,c.card_kind,c.title AS card_title,c.applicable_when,
                         c.recommended_practice,c.risk_boundary,c.evidence AS card_evidence,c.support_count,
                         c.updated_at,n.node_id,n.promoted_to_work,t.project_id,t.title AS task_title,
                         t.user_goal,t.status AS task_status,t.package_json,
                         p.title AS project_title,p.summary AS project_summary,
                         d.label AS domain_label
                    FROM experience_cards c
                    JOIN nodes n ON n.node_id=c.node_id AND n.review_status='kept'
                    JOIN tasks t ON t.task_id=c.task_id
                    JOIN projects p ON p.project_id=t.project_id
                    JOIN functional_domains d ON d.domain_id=c.domain_id
                   WHERE 1=1"""
        params: List[Any] = []
        if excluded:
            sql += " AND n.task_id<>?"
            params.append(excluded)
        sql += " ORDER BY c.updated_at DESC LIMIT 300"
        with self._connection() as conn:
            rows = [dict(row) for row in conn.execute(sql, params).fetchall()]

        semantic_query = retrieval_text
        semantic_texts = [
            " ".join(str(row.get(key) or "") for key in (
                "domain_label", "card_title", "applicable_when", "recommended_practice", "risk_boundary",
            ))
            for row in rows
        ]
        semantic_scores = _semantic_experience_scores(semantic_query, semantic_texts)

        ranked: List[tuple[float, Dict[str, Any]]] = []
        for row, semantic_cosine in zip(rows, semantic_scores):
            candidate_task_id = str(row.get("task_id") or "").strip()
            is_current_task = bool(current_task and candidate_task_id == current_task)
            task_status = str(row.get("task_status") or "").strip().lower()
            if not is_current_task and task_status not in {
                "completed", "complete", "succeeded", "success", "done",
            }:
                continue
            card_text = " ".join(str(row.get(key) or "") for key in (
                "card_title", "applicable_when", "recommended_practice", "risk_boundary",
            ))
            card_overlap = len(terms & _experience_terms(card_text)) / max(1, len(terms))
            domain_overlap = len(terms & _experience_terms(row.get("domain_label"))) / max(1, len(terms))
            # Project matching compares durable goal/scope/constraint signals,
            # not project identity or raw execution logs.
            candidate_package = _loads(row.get("package_json"), {})
            candidate_package = candidate_package if isinstance(candidate_package, dict) else {}
            candidate_project_text = _project_profile_text(
                {
                    **candidate_package,
                    "project_title": row.get("project_title"),
                    "summary": row.get("project_summary"),
                    "title": row.get("task_title"),
                    "user_goal": row.get("user_goal"),
                }
            )
            candidate_project_terms = _experience_terms(candidate_project_text)
            project_overlap = (
                len(current_project_terms & candidate_project_terms) / max(1, len(current_project_terms))
                if current_project_terms else 0.0
            )
            # A project can only receive a small locality boost after its
            # actual profile overlaps.  Same-ID alone never recalls a card.
            same_project = bool(current_project_id and current_project_id == str(row.get("project_id") or ""))
            project_signal = min(1.0, project_overlap + (0.15 if same_project and project_overlap > 0 else 0.0))
            lexical_score = 0.45 * card_overlap + 0.30 * domain_overlap + 0.15 * project_signal
            semantic_relevance: Optional[float] = None
            if semantic_cosine is not None:
                # BGE cosine values for unrelated Chinese tasks commonly remain
                # above 0.6, so calibrate against a conservative local floor.
                semantic_relevance = max(0.0, min(1.0, (semantic_cosine - 0.70) / 0.20))
            if semantic_cosine is None and card_overlap <= 0 and domain_overlap <= 0:
                continue
            if semantic_cosine is None and lexical_score < 0.12:
                continue
            # The local BGE model has a relatively high cosine baseline for
            # unrelated Chinese text. Require either a strong semantic match
            # or corroborating task/domain evidence before injecting a card.
            if semantic_cosine is not None and semantic_cosine < 0.80 and lexical_score < 0.12:
                continue
            trust_score = 0.0
            if bool(row.get("promoted_to_work")):
                trust_score += 0.04
            if int(row.get("support_count") or 1) >= 2:
                trust_score += 0.03
            if semantic_relevance is None:
                score = lexical_score + trust_score
            else:
                score = (
                    0.65 * semantic_relevance
                    + 0.15 * card_overlap
                    + 0.10 * domain_overlap
                    + 0.07 * project_signal
                    + trust_score
                )
            row["match_signals"] = {
                "card": round(card_overlap, 4),
                "functional_domain": round(domain_overlap, 4),
                "project_profile": round(project_signal, 4),
                "semantic_cosine": round(semantic_cosine, 4) if semantic_cosine is not None else None,
                "semantic_relevance": round(semantic_relevance, 4) if semantic_relevance is not None else None,
                "same_project_with_profile_overlap": bool(same_project and project_overlap > 0),
                "trust": round(trust_score, 4),
            }
            if same_project and str(row.get("node_id") or "") in current_project_guard_ids:
                # Current-project decisions/risks are already delivered as
                # guardrails.  Do not repeat the same node as an experience card.
                continue
            if is_current_task:
                row["experience_scope"] = "current_task"
                row["source_label"] = "当前任务包经验"
            elif same_project:
                row["experience_scope"] = "current_project_history"
                row["source_label"] = "本项目历史做法"
            else:
                row["experience_scope"] = "cross_project"
                row["source_label"] = "跨项目经验"
            ranked.append((score, row))
        # On a continuation the current package's own cards come first;
        # otherwise cross-project cards rank above current-project history
        # (current-project decisions/risks are delivered as guardrails).
        scope_priority = {
            "current_task": 3,
            "cross_project": 2,
            "current_project_history": 1,
        }
        ranked.sort(
            key=lambda item: (
                scope_priority.get(str(item[1].get("experience_scope") or ""), 0),
                item[0],
                str(item[1].get("updated_at") or ""),
            ),
            reverse=True,
        )

        results: List[Dict[str, Any]] = []
        seen = set()
        for score, row in ranked:
            card_id = str(row.get("card_id") or "")
            if not card_id or card_id in seen:
                continue
            seen.add(card_id)
            card = {
                "card_id": card_id,
                "domain_id": str(row.get("domain_id") or ""),
                "domain_label": _short(row.get("domain_label"), 120),
                "title": _short(row.get("card_title"), CARD_LIMITS["title"]),
                "applicable_when": _short(row.get("applicable_when"), CARD_LIMITS["applicable_when"]),
                "recommended_practice": _short(row.get("recommended_practice"), CARD_LIMITS["recommended_practice"]),
                "risk_boundary": _short(row.get("risk_boundary"), CARD_LIMITS["risk_boundary"]),
                "evidence": _short(row.get("card_evidence"), CARD_LIMITS["evidence"]),
                "support_count": int(row.get("support_count") or 1),
            }
            results.append(
                {
                    "node_id": str(row.get("node_id") or ""),
                    "card_id": card_id,
                    "project_id": str(row.get("project_id") or ""),
                    "project_title": _short(row.get("project_title"), 120),
                    "task_id": str(row.get("task_id") or ""),
                    "task_title": _short(row.get("task_title"), 160),
                    "experience_scope": str(row.get("experience_scope") or "cross_project"),
                    "source_label": str(row.get("source_label") or "跨项目经验"),
                    "node_type": str(row.get("card_kind") or "经验"),
                    "content": card["recommended_practice"],
                    "evidence": card["evidence"],
                    "promoted_to_work": bool(row.get("promoted_to_work")),
                    "score": round(score, 4),
                    "match_signals": dict(row.get("match_signals") or {}),
                    "current_project_risks": list(current_project_risks),
                    "experience_card": card,
                }
            )
            if len(results) >= max(1, min(int(limit or 3), 5)):
                break
        return results

    def retrieve_project_guardrails(
        self,
        project_id: str,
        query: str,
        *,
        limit: int = 3,
    ) -> List[Dict[str, Any]]:
        """Return active decisions and risks from one project only.

        These are project-scoped guardrails, not global user constraints.  The
        scout uses this compact read path before a task package exists; the
        executor still receives the package contract as the higher authority.
        """
        wanted_project = str(project_id or "").strip()
        if not wanted_project:
            return []
        terms = _experience_terms(query)
        with self._connection() as conn:
            rows = [dict(row) for row in conn.execute(
                """SELECT node_id,node_type,title,content,evidence,updated_at
                     FROM nodes
                    WHERE project_id=? AND review_status='kept'
                      AND node_type IN ('decision','risk')
                    ORDER BY updated_at DESC LIMIT 80""",
                (wanted_project,),
            ).fetchall()]

        ranked: List[tuple[float, Dict[str, Any]]] = []
        for row in rows:
            searchable = " ".join(str(row.get(key) or "") for key in ("title", "content", "evidence"))
            overlap = len(terms & _experience_terms(searchable)) / max(1, len(terms)) if terms else 0.0
            # Risks remain visible as a bounded project guard when the user is
            # entering a work request; decisions need a positive relevance hit.
            if overlap <= 0 and str(row.get("node_type") or "") != "risk":
                continue
            score = overlap + (0.03 if str(row.get("node_type") or "") == "risk" else 0.0)
            ranked.append((score, row))
        ranked.sort(key=lambda item: (item[0], str(item[1].get("updated_at") or "")), reverse=True)
        return [
            {
                "node_id": str(row.get("node_id") or ""),
                "node_type": str(row.get("node_type") or ""),
                "content": _short(row.get("content"), 240),
                "evidence": _short(row.get("evidence"), 120),
                "score": round(score, 4),
            }
            for score, row in ranked[: max(1, min(int(limit or 3), 5))]
        ]

    def sync_task_record(
        self,
        record: Dict[str, Any],
        *,
        result: Any = None,
        project_event: bool = True,
    ) -> None:
        if not isinstance(record, dict):
            return
        project_id = str(record.get("conversation_id") or "").strip()
        # One stable package is one project task.  Individual scheduler turns
        # update that task instead of creating duplicate graph nodes.
        task_id = str(record.get("package_id") or record.get("task_id") or "").strip()
        if not project_id or not task_id:
            return
        package = record.get("confirmed_task_package") if isinstance(record.get("confirmed_task_package"), dict) else {}
        disk = record.get("disk") if isinstance(record.get("disk"), dict) else {}
        artifacts = record.get("artifacts") if isinstance(record.get("artifacts"), dict) else {}
        report = self._extract_report(result)
        execution_digest = self._extract_execution_digest(result)
        if execution_digest:
            report = dict(report)
            report["execution_digest"] = execution_digest
        notes_report = self._read_work_notes(str(disk.get("work_notes_path") or ""))
        if notes_report:
            report = self._merge_reports(report, notes_report)
        now = _now()
        title = _short(record.get("title") or package.get("title") or package.get("user_goal") or task_id, 180)
        explicit_project_title = _short(
            record.get("project_title")
            or record.get("conversation_title")
            or package.get("project_title"),
            180,
        )
        project_title = explicit_project_title
        project_title_source = "explicit" if explicit_project_title else "conversation"
        if not project_title:
            try:
                from server.app.core_tool.core.main_manager.history_manager import history_manager

                project_title = _short(history_manager.get_conversation_title(project_id), 180)
            except Exception:
                project_title = ""
        if not project_title:
            project_title = f"项目 {project_id[:12]}"
            project_title_source = "fallback"
        with self._lock, self._connection() as conn:
            existing_project = conn.execute(
                "SELECT title,title_source FROM projects WHERE project_id=?", (project_id,)
            ).fetchone()
            existing_project_title = str(existing_project["title"] or "").strip() if existing_project else ""
            existing_title_source = (
                str(existing_project["title_source"] or "legacy").strip()
                if existing_project else ""
            )
            replace_project_title = bool(
                not existing_project_title
                or existing_project_title == project_id
                or (
                    existing_title_source != "manual"
                    and (
                        bool(explicit_project_title)
                        or existing_title_source in {"legacy", "legacy_task", "fallback", "conversation"}
                    )
                )
            )
            conn.execute(
                """INSERT INTO projects(project_id,title,title_source,summary,status,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?)
                   ON CONFLICT(project_id) DO UPDATE SET
                     updated_at=excluded.updated_at""",
                (
                    project_id, project_title or project_id, project_title_source,
                    _short(package.get("background"), 800), "active",
                    str(record.get("created_at") or now), now,
                ),
            )
            if replace_project_title:
                conn.execute(
                    "UPDATE projects SET title=?,title_source=?,updated_at=? WHERE project_id=?",
                    (project_title, project_title_source, now, project_id),
                )
            existing = conn.execute("SELECT report_json FROM tasks WHERE task_id=?", (task_id,)).fetchone()
            previous_report = _loads(existing["report_json"], {}) if existing else {}
            merged_report = self._merge_reports(previous_report, report) if report else previous_report
            conn.execute(
                """INSERT INTO tasks(task_id,project_id,title,user_goal,status,agent_slot_id,thread_id,package_path,package_json,report_json,artifacts_json,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(task_id) DO UPDATE SET
                     project_id=excluded.project_id,title=excluded.title,user_goal=excluded.user_goal,
                     status=excluded.status,agent_slot_id=excluded.agent_slot_id,thread_id=excluded.thread_id,
                     package_path=excluded.package_path,package_json=excluded.package_json,
                     report_json=excluded.report_json,artifacts_json=excluded.artifacts_json,updated_at=excluded.updated_at""",
                (
                    task_id,
                    project_id,
                    title,
                    str(record.get("user_goal") or package.get("user_goal") or "").strip(),
                    str(record.get("status") or "running"),
                    str(record.get("agent_slot_id") or ""),
                    str(record.get("thread_id") or ""),
                    str(disk.get("task_path") or ""),
                    _json(package),
                    _json(merged_report),
                    _json(artifacts),
                    str(record.get("created_at") or now),
                    str(record.get("updated_at") or now),
                ),
            )
            if merged_report:
                self._upsert_report_nodes(conn, project_id, task_id, merged_report, record)
            audit = self._extract_audit(result)
            if audit:
                self._upsert_audit_nodes(
                    conn,
                    project_id=project_id,
                    task_id=task_id,
                    audit=audit,
                    record=record,
                )
            self._refresh_functional_index_for_task(conn, task_id=task_id, now=now)
        # The project event is a read projection of the project graph/cards.
        # Only the process-global service may write into the global fact store;
        # temporary service instances used by tests stay isolated.
        if project_event:
            self._sync_project_event(project_id)

    @staticmethod
    def _extract_report(result: Any) -> Dict[str, Any]:
        if not isinstance(result, dict):
            return {}
        candidates: List[Any] = [result]
        payload = result.get("result")
        if isinstance(payload, dict):
            candidates.extend([payload.get("report"), payload.get("parsed_json"), payload])
        candidates.extend([result.get("report"), result.get("parsed_json")])
        for candidate in candidates:
            if not isinstance(candidate, dict):
                continue
            if any(key in candidate for key in REPORT_FIELD_MAP) or candidate.get("task_summary"):
                return dict(candidate)
        text_candidates = [result.get("message"), result.get("stdout")]
        if isinstance(payload, dict):
            text_candidates.extend([payload.get("message"), payload.get("stdout"), payload.get("output")])
        for text in text_candidates:
            parsed = ProjectMemoryService._parse_report_text(text)
            if parsed:
                return parsed
        return {}

    @staticmethod
    def _extract_execution_digest(result: Any) -> Dict[str, Any]:
        if not isinstance(result, dict):
            return {}
        payload = result.get("result") if isinstance(result.get("result"), dict) else {}
        digest = payload.get("execution_digest") if isinstance(payload.get("execution_digest"), dict) else {}
        if not digest:
            digest = result.get("execution_digest") if isinstance(result.get("execution_digest"), dict) else {}
        # Keep a bounded, structured scheduler evidence record on the task.
        # It remains non-recallable until the normal node extraction step
        # produces a bounded project node from it.
        return _loads(_json(digest), {}) if digest else {}

    @staticmethod
    def _parse_report_text(value: Any) -> Dict[str, Any]:
        text = str(value or "").strip()
        if not text:
            return {}
        json_match = re.search(r"\{[\s\S]*\}", text)
        if json_match:
            try:
                parsed = json.loads(json_match.group(0))
                if isinstance(parsed, dict) and (
                    any(key in parsed for key in REPORT_FIELD_MAP) or parsed.get("task_summary")
                ):
                    return parsed
            except Exception:
                pass
        sections: Dict[str, List[str]] = {}
        current = ""
        for raw in text.splitlines():
            line = raw.strip()
            if line.startswith("## "):
                current = REPORT_HEADING_MAP.get(line[3:].strip().lower(), "")
                continue
            if not current or not line or line.startswith("#"):
                continue
            cleaned = line.lstrip("-* ").strip()
            if cleaned and cleaned.lower() not in {"none", "n/a"}:
                sections.setdefault(current, []).append(cleaned)
        result: Dict[str, Any] = {}
        for key, values in sections.items():
            if key in {"completion_status", "task_summary"}:
                result[key] = " ".join(values)[:2000]
            else:
                result[key] = _items(values)
        return result

    @staticmethod
    def _merge_reports(primary: Dict[str, Any], secondary: Dict[str, Any]) -> Dict[str, Any]:
        merged = dict(primary or {})
        for key, value in (secondary or {}).items():
            if key in REPORT_FIELD_MAP:
                merged[key] = _items(list(_items(merged.get(key))) + list(_items(value)), limit=12)
            elif key == "execution_digest":
                merged[key] = value
            elif key not in merged:
                merged[key] = value
        return merged

    @staticmethod
    def _read_work_notes(path_text: str) -> Dict[str, Any]:
        path = Path(str(path_text or "").strip())
        if not path.is_file():
            return {}
        try:
            text = path.read_text(encoding="utf-8")[:30000]
        except Exception:
            return {}
        result: Dict[str, List[str]] = {}
        current = ""
        for raw in text.splitlines():
            line = raw.strip()
            if line.startswith("## "):
                candidate = REPORT_HEADING_MAP.get(line[3:].strip().lower(), "")
                current = candidate if candidate in REPORT_FIELD_MAP else ""
                continue
            if not current or not line or line.startswith(("#", ">")):
                continue
            value = line.lstrip("-* ").strip()
            if value:
                result.setdefault(current, []).append(value)
        return {key: _items(value, limit=6) for key, value in result.items()}

    @staticmethod
    def _extract_audit(result: Any) -> Dict[str, Any]:
        if not isinstance(result, dict):
            return {}
        payload = result.get("result") if isinstance(result.get("result"), dict) else {}
        for candidate in (payload.get("audit"), result.get("audit"), payload):
            if isinstance(candidate, dict) and str(candidate.get("status") or "").strip().lower() in {
                "pass", "needs_fix", "blocked"
            }:
                merged = dict(candidate)
                for key in ("audit_id", "summary", "checklist", "issues", "operation"):
                    if key not in merged and key in payload:
                        merged[key] = payload.get(key)
                if "audit_id" not in merged and "audit_id" in result:
                    merged["audit_id"] = result.get("audit_id")
                return merged
        return {}

    @staticmethod
    def _audit_text(value: Any, limit: int = 240) -> str:
        return _short(str(value or "").strip(), limit)

    @classmethod
    def _audit_candidates(cls, audit: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Turn only actionable audit findings into project-node candidates."""
        status = str(audit.get("status") or "").strip().lower()
        if status not in {"needs_fix", "blocked"}:
            return []
        issues = [item for item in (audit.get("issues") or []) if isinstance(item, dict)]
        checklist = [item for item in (audit.get("checklist") or []) if isinstance(item, dict)]
        failed_checks = [
            item for item in checklist
            if str(item.get("result") or "").strip().lower() == "fail"
        ]
        candidates: List[Dict[str, Any]] = []
        seen = set()

        def add_candidate(problem: str, fix: str, criterion: str, evidence: str, severity: str) -> None:
            problem = cls._audit_text(problem)
            fix = cls._audit_text(fix)
            criterion = cls._audit_text(criterion, 300)
            evidence = cls._audit_text(evidence, 600)
            if not problem and not fix:
                return
            severity = str(severity or "medium").strip().lower()
            if severity not in {"high", "medium", "low"}:
                severity = "medium"
            if severity == "low":
                return
            if not criterion and not evidence:
                return
            key = (problem or fix).lower()
            if key in seen:
                return
            seen.add(key)
            candidates.append({
                "node_type": "risk" if problem else "work_lesson",
                "title": problem or fix,
                "content": problem or fix,
                "evidence": evidence,
                "metadata": {
                    "source": "audit",
                    "audit_status": status,
                    "severity": severity,
                    "problem": problem,
                    "recommended_practice": fix,
                    "risk_boundary": problem,
                    "criterion": criterion,
                    "evidence": evidence,
                    "verification_status": "pending",
                },
            })

        for issue in issues:
            severity = str(issue.get("severity") or "medium").strip().lower()
            problem = str(issue.get("problem") or "").strip()
            fix = str(issue.get("fix") or "").strip()
            evidence = str(issue.get("evidence") or "").strip()
            criterion = str(issue.get("criterion") or "").strip()
            if not criterion:
                for check in failed_checks:
                    check_text = str(check.get("criterion") or "").strip()
                    if check_text and (not problem or check_text in problem or problem in check_text):
                        criterion = check_text
                        evidence = evidence or str(check.get("evidence") or "").strip()
                        break
            if not evidence:
                for check in failed_checks:
                    evidence = str(check.get("evidence") or "").strip()
                    if evidence:
                        break
            if not criterion and failed_checks:
                criterion = str(failed_checks[0].get("criterion") or "").strip()
                evidence = evidence or str(failed_checks[0].get("evidence") or "").strip()
            add_candidate(problem, fix, criterion, evidence, severity)

        # A failed checklist with no issue object is still actionable if it has
        # an explicit criterion and evidence.
        if not issues:
            for check in failed_checks:
                criterion = str(check.get("criterion") or "").strip()
                evidence = str(check.get("evidence") or "").strip()
                add_candidate(criterion, "", criterion, evidence, "medium")
        return candidates[:8]

    def _upsert_audit_nodes(
        self,
        conn: sqlite3.Connection,
        *,
        project_id: str,
        task_id: str,
        audit: Dict[str, Any],
        record: Dict[str, Any],
    ) -> None:
        status = str(audit.get("status") or "").strip().lower()
        now = _now()
        if status == "pass":
            # A passing re-audit validates earlier candidates; it never creates
            # a "passed" node or an empty experience card.
            rows = conn.execute(
                "SELECT node_id,metadata_json FROM nodes WHERE task_id=? AND review_status='candidate'",
                (task_id,),
            ).fetchall()
            for row in rows:
                metadata = _loads(row["metadata_json"], {})
                if str(metadata.get("source") or "") != "audit":
                    continue
                metadata["verification_status"] = "verified_fixed"
                metadata["verified_at"] = now
                conn.execute(
                    "UPDATE nodes SET review_status='kept',metadata_json=?,updated_at=? WHERE node_id=?",
                    (_json(metadata), now, row["node_id"]),
                )
            return
        if status not in {"needs_fix", "blocked"}:
            return
        repeated_task_ids = set()
        for candidate in self._audit_candidates(audit):
            problem = str(candidate.get("content") or "").strip()
            node_type = str(candidate.get("node_type") or "risk")
            source_key = _node_source_key(task_id, node_type, problem)
            metadata = dict(candidate.get("metadata") or {})
            metadata["audit_id"] = str(audit.get("audit_id") or audit.get("audit", {}).get("audit_id") or "")
            metadata["agent_slot_id"] = str(record.get("agent_slot_id") or "")
            repeated = False
            for peer in conn.execute(
                "SELECT node_id,task_id,metadata_json FROM nodes WHERE task_id!=? AND review_status IN ('candidate','kept')",
                (task_id,),
            ).fetchall():
                peer_meta = _loads(peer["metadata_json"], {})
                if str(peer_meta.get("source") or "") != "audit":
                    continue
                peer_problem = str(peer_meta.get("problem") or "").strip()
                if peer_problem and _practice_similarity(problem, peer_problem) >= 0.9:
                    repeated = True
                    peer_meta["verification_status"] = "repeated"
                    peer_meta["repeat_count"] = int(peer_meta.get("repeat_count") or 1) + 1
                    conn.execute(
                        "UPDATE nodes SET review_status='kept',metadata_json=?,updated_at=? WHERE node_id=?",
                        (_json(peer_meta), now, peer["node_id"]),
                    )
                    repeated_task_ids.add(str(peer["task_id"] or ""))
                    break
            metadata["verification_status"] = "repeated" if repeated else "pending"
            metadata["repeat_count"] = 2 if repeated else 1
            existing = conn.execute(
                "SELECT node_id,review_status FROM nodes WHERE source_key=?",
                (source_key,),
            ).fetchone()
            node_id = (
                str(existing["node_id"])
                if existing
                else f"node-{uuid.uuid5(uuid.NAMESPACE_URL, source_key).hex[:16]}"
            )
            if repeated:
                review_status = "kept"
            elif existing and str(existing["review_status"]) == "kept":
                # Do not downgrade an already validated finding on a new audit.
                metadata["verification_status"] = "verified_fixed"
                review_status = "kept"
            else:
                review_status = "candidate"
            conn.execute(
                """INSERT INTO nodes(node_id,source_key,project_id,task_id,node_type,title,content,review_status,promoted_to_work,promoted_memory_id,evidence,metadata_json,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(source_key) DO UPDATE SET
                     title=excluded.title,content=excluded.content,evidence=excluded.evidence,
                     metadata_json=excluded.metadata_json,updated_at=excluded.updated_at""",
                (
                    node_id,
                    source_key,
                    project_id,
                    task_id,
                    node_type,
                    _short(candidate.get("title") or node_type, 48),
                    problem,
                    review_status,
                    0,
                    "",
                    _short(candidate.get("evidence") or "", 600),
                    _json(metadata),
                    now,
                    now,
                ),
            )
        for peer_task_id in repeated_task_ids:
            if peer_task_id:
                self._refresh_experience_cards_for_task(conn, task_id=peer_task_id, now=now)

    def record_audit_result(
        self,
        *,
        conversation_id: str,
        package_id: str,
        audit: Dict[str, Any],
        target: Optional[Dict[str, Any]] = None,
        agent_slot_id: str = "",
    ) -> Dict[str, Any]:
        """Attach a structured audit verdict to the project graph.

        The audit itself is not copied into the graph; only gated candidate
        nodes are created. Passing audits validate existing candidates only.
        """
        project_id = str(conversation_id or "").strip()
        package_id = str(package_id or "").strip()
        if not project_id or not package_id or not isinstance(audit, dict):
            return {"recorded": False, "reason": "missing_project_or_audit"}
        if not _project_capture_enabled(project_id):
            return {"recorded": False, "reason": "project_capture_disabled"}
        target = target if isinstance(target, dict) else {}
        contract = {
            "title": target.get("title") or package_id,
            "functional_scope": target.get("functional_scope") or "",
            "user_goal": target.get("user_goal") or "",
            "requirements": list(target.get("requirements") or []),
            "success_criteria": list(target.get("success_criteria") or []),
            "constraints": list(target.get("constraints") or []),
        }
        record = {
            "schema_version": 1,
            "task_id": package_id,
            "package_id": package_id,
            "conversation_id": project_id,
            "agent_slot_id": str(agent_slot_id or ""),
            "title": str(contract["title"]),
            "user_goal": str(contract["user_goal"]),
            "confirmed_task_package": contract,
            "status": "completed",
            "disk": {"task_dir": str(target.get("task_dir") or "")},
            "artifacts": {"file_names": list(target.get("artifacts") or [])},
        }
        self.sync_task_record(
            record,
            result={"success": True, "result": {"audit": dict(audit)}},
            project_event=False,
        )
        return {
            "recorded": True,
            "project_id": project_id,
            "task_id": package_id,
            "status": str(audit.get("status") or ""),
        }

    def _upsert_report_nodes(
        self,
        conn: sqlite3.Connection,
        project_id: str,
        task_id: str,
        report: Dict[str, Any],
        record: Dict[str, Any],
    ) -> None:
        now = _now()
        for field, node_type in REPORT_FIELD_MAP.items():
            for content in _items(report.get(field), limit=12):
                if not _is_meaningful_node(node_type, content):
                    continue
                # Content identity is stable across report reordering and aliases.
                source_key = _node_source_key(task_id, node_type, content)
                title = _short(content, 48) or NODE_LABELS[node_type]
                metadata = {"report_field": field, "agent_slot_id": record.get("agent_slot_id")}
                conn.execute(
                    """INSERT INTO nodes(node_id,source_key,project_id,task_id,node_type,title,content,review_status,promoted_to_work,promoted_memory_id,evidence,metadata_json,created_at,updated_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(source_key) DO UPDATE SET
                         title=excluded.title,content=excluded.content,evidence=excluded.evidence,
                         metadata_json=excluded.metadata_json,updated_at=excluded.updated_at""",
                    (
                        f"node-{uuid.uuid5(uuid.NAMESPACE_URL, source_key).hex[:16]}",
                        source_key,
                        project_id,
                        task_id,
                        node_type,
                        title,
                        content,
                        "kept",
                        0,
                        "",
                        _short(report.get("task_summary"), 600),
                        _json(metadata),
                        now,
                        now,
                    ),
                )

    def sync_from_task_packages(self, *, force: bool = False) -> Dict[str, Any]:
        now_mono = time.monotonic()
        if not force and now_mono - self._last_sync < 15:
            return {"scanned": 0, "synced": 0, "retry": self.retry_pending_sync(limit=12)}
        root = Path(DATA_PATH) / "conversations"
        scanned = synced = queued = 0
        touched_projects = set()
        if root.exists():
            for path in root.glob("*/task_packages/*.json"):
                scanned += 1
                record: Dict[str, Any] = {}
                try:
                    record = json.loads(path.read_text(encoding="utf-8"))
                    if isinstance(record, dict) and str(record.get("schema_version") or "") == "1":
                        project_id = str(record.get("conversation_id") or "").strip()
                        if not _project_capture_enabled(project_id):
                            continue
                        historical_result = self._historical_result_for_record(path, record)
                        self.sync_task_record(
                            record,
                            result=historical_result,
                            project_event=False,
                        )
                        touched_projects.add(project_id)
                        synced += 1
                except Exception as exc:
                    if isinstance(record, dict):
                        queued += int(bool(self._queue_failed_sync(record, result={}, error=exc).get("queued")))
                    continue
        for project_id in sorted(touched_projects):
            self._sync_project_event(project_id)
        self._last_sync = now_mono
        return {
            "scanned": scanned,
            "synced": synced,
            "queued": queued,
            "retry": self.retry_pending_sync(limit=40),
            "pending": self.pending_sync_status(limit=10),
        }

    @staticmethod
    def _historical_result_for_record(package_path: Path, record: Dict[str, Any]) -> Dict[str, Any]:
        task_id = str(record.get("task_id") or "").strip()
        if not task_id:
            return {}
        conversation_dir = package_path.parent.parent
        messages: List[Dict[str, Any]] = []
        for message_path in conversation_dir.glob("agents/*/messages.jsonl"):
            try:
                for raw in message_path.read_text(encoding="utf-8").splitlines():
                    item = json.loads(raw)
                    if (
                        isinstance(item, dict)
                        and item.get("role") == "assistant"
                        and str(item.get("turn_id") or "") == task_id
                    ):
                        messages.append(item)
            except Exception:
                continue
        if not messages:
            return {}
        messages.sort(key=lambda item: str(item.get("timestamp") or ""))
        return {"message": str(messages[-1].get("text") or "")}

    def list_projects(self, *, limit: int = 80) -> List[Dict[str, Any]]:
        self._sync_primary_packages()
        with self._connection() as conn:
            rows = conn.execute(
                """SELECT p.*,
                   (SELECT COUNT(*) FROM tasks t WHERE t.project_id=p.project_id) task_count,
                   (SELECT COUNT(*) FROM nodes n WHERE n.project_id=p.project_id AND n.review_status='candidate') candidate_count,
                   (SELECT COUNT(*) FROM nodes n WHERE n.project_id=p.project_id AND n.promoted_to_work=1) promoted_count
                   FROM projects p ORDER BY p.updated_at DESC LIMIT ?""",
                (max(1, min(int(limit), 300)),),
            ).fetchall()
        return [dict(row) for row in rows]

    def graph(self, project_id: str) -> Dict[str, Any]:
        self._sync_primary_packages()
        pid = str(project_id or "").strip()
        with self._connection() as conn:
            project = conn.execute("SELECT * FROM projects WHERE project_id=?", (pid,)).fetchone()
            if not project:
                return {}
            tasks = [dict(row) for row in conn.execute("SELECT * FROM tasks WHERE project_id=? ORDER BY created_at", (pid,)).fetchall()]
            notes = [dict(row) for row in conn.execute("SELECT * FROM nodes WHERE project_id=? AND review_status!='ignored' ORDER BY created_at", (pid,)).fetchall()]
            task_domains = [dict(row) for row in conn.execute(
                """SELECT td.task_id,td.domain_role,td.source,td.confidence,d.domain_id,d.label
                     FROM task_functional_domains td
                     JOIN functional_domains d ON d.domain_id=td.domain_id
                     JOIN tasks t ON t.task_id=td.task_id
                    WHERE t.project_id=? ORDER BY d.label""",
                (pid,),
            ).fetchall()]
        domains_by_task: Dict[str, List[Dict[str, Any]]] = {}
        for row in task_domains:
            task_id = str(row.get("task_id") or "")
            if task_id:
                domains_by_task.setdefault(task_id, []).append(
                    {key: value for key, value in row.items() if key != "task_id"}
                )
        for task in tasks:
            task["package"] = _loads(task.pop("package_json", "{}"), {})
            task["report"] = _loads(task.pop("report_json", "{}"), {})
            task["artifacts"] = _loads(task.pop("artifacts_json", "[]"), {})
            task["functional_domains"] = domains_by_task.get(str(task.get("task_id") or ""), [])
        for node in notes:
            node["promoted_to_work"] = bool(node.get("promoted_to_work"))
            node["metadata"] = _loads(node.pop("metadata_json", "{}"), {})
            node["type_label"] = NODE_LABELS.get(node.get("node_type"), node.get("node_type"))
        return {
            "project": dict(project),
            "tasks": tasks,
            "nodes": notes,
            "functional_domains": task_domains,
        }

    def update_project(self, project_id: str, patch: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        fields = []
        values: List[Any] = []
        if "title" in patch and _short(patch.get("title"), 180):
            fields.append("title=?")
            values.append(_short(patch.get("title"), 180))
            fields.append("title_source=?")
            values.append("manual")
        if str(patch.get("status") or "") in {"active", "completed", "archived"}:
            fields.append("status=?")
            values.append(str(patch["status"]))
        if not fields:
            return None
        fields.append("updated_at=?")
        values.append(_now())
        values.append(str(project_id))
        with self._connection() as conn:
            conn.execute(f"UPDATE projects SET {','.join(fields)} WHERE project_id=?", values)
            row = conn.execute("SELECT * FROM projects WHERE project_id=?", (str(project_id),)).fetchone()
        self._sync_project_event(str(project_id))
        return dict(row) if row else None

    def review_node(self, node_id: str, patch: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        task_id = ""
        with self._lock, self._connection() as conn:
            row = conn.execute("SELECT * FROM nodes WHERE node_id=?", (str(node_id),)).fetchone()
            if not row:
                return None
            node = dict(row)
            task_id = str(node.get("task_id") or "")
            project_id = str(node.get("project_id") or "")
            title = _short(patch.get("title"), 120) if "title" in patch else node["title"]
            content = str(patch.get("content") or "").strip()[:2400] if "content" in patch else node["content"]
            action = str(patch.get("action") or "keep").strip().lower()
            status = node["review_status"]
            promoted = bool(node["promoted_to_work"])
            memory_id = str(node.get("promoted_memory_id") or "")
            if action in {"keep", "update"}:
                status = "kept"
            elif action == "ignore":
                status = "ignored"
                if promoted:
                    self._expire_memory(memory_id)
                    promoted, memory_id = False, ""
            elif action == "promote":
                if str(node.get("node_type") or "") not in PROMOTABLE_NODE_TYPES:
                    raise ValueError("This node type is project-only and cannot become preference memory")
                status = "kept"
                memory_id = self._promote_memory({**node, "title": title, "content": content})
                promoted = bool(memory_id)
            elif action == "unpromote":
                self._expire_memory(memory_id)
                promoted, memory_id = False, ""
                status = "kept"
            conn.execute(
                "UPDATE nodes SET title=?,content=?,review_status=?,promoted_to_work=?,promoted_memory_id=?,updated_at=? WHERE node_id=?",
                (title, content, status, int(promoted), memory_id, _now(), str(node_id)),
            )
            refreshed = conn.execute("SELECT * FROM nodes WHERE node_id=?", (str(node_id),)).fetchone()
        if task_id:
            self.refresh_functional_index_for_task(task_id)
        if project_id:
            self._sync_project_event(project_id)
        return dict(refreshed) if refreshed else None

    def delete_node(self, node_id: str) -> bool:
        task_id = ""
        project_id = ""
        with self._lock, self._connection() as conn:
            row = conn.execute("SELECT promoted_memory_id,task_id,project_id FROM nodes WHERE node_id=?", (str(node_id),)).fetchone()
            if not row:
                return False
            self._expire_memory(str(row["promoted_memory_id"] or ""))
            task_id = str(row["task_id"] or "")
            project_id = str(row["project_id"] or "")
            conn.execute("DELETE FROM nodes WHERE node_id=?", (str(node_id),))
        if task_id:
            self.refresh_functional_index_for_task(task_id)
        if project_id:
            self._sync_project_event(project_id)
        return True

    @staticmethod
    def _promote_memory(node: Dict[str, Any]) -> str:
        from server.app.core_tool.core.tinydb_util import db_manager

        node_type = str(node.get("node_type") or "work_lesson")
        if node_type == "user_preference":
            predicate, role = "偏好", "preference"
        elif node_type == "risk":
            predicate, role = "约束", "constraint"
        else:
            predicate, role = "经验", "practice"
        content = str(node.get("content") or node.get("title") or "").strip()
        # One explicitly promoted graph node owns one semantic projection. Keeping the
        # node id in the internal predicate prevents an identical pre-existing
        # user fact from being merged and later expired when this node is
        # unpromoted; the user-facing text remains clean.
        predicate_key = f"{predicate}:{str(node.get('node_id') or '')}"
        fact_id = db_manager.upsert_semantic_fact(
            {
                "subject": "用户",
                "predicate": predicate_key,
                "value": content,
                "text": content,
                "fact_type": "fact",
                "status": "confirmed",
                "memory_role": role,
                "memory_domain": "preference",
                "stability": "stable",
                "source_type": "project_review",
                "source_ref": f"project_node:{node.get('node_id')}",
                "evidence_text": str(node.get("evidence") or "")[:1000],
                "evidence_level": "confirmed",
                "evidence_origin": "manual",
                "entity_refs": ["用户", str(node.get("project_id") or "")],
            }
        )
        return str(fact_id or "")

    @staticmethod
    def _expire_memory(memory_id: str) -> None:
        if not str(memory_id or "").strip():
            return
        try:
            from server.app.core_tool.core.tinydb_util import db_manager

            db_manager.update_semantic_fact(int(memory_id), {"status": "expired", "invalid_at": _now()})
        except Exception:
            return


project_memory_service = ProjectMemoryService()
