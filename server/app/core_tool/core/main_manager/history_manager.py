import json
import os
import shutil
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Dict, Iterable, Iterator, List, Optional

from server.app.core_tool.core.global_params import DATA_PATH, PROJECT_ROOT
from server.app.core_tool.core.main_manager.memory_identity import (
    SHARED_CONVERSATION_TITLE,
    get_shared_conversation_id,
    get_memory_owner_session_id,
    normalize_conversation_id,
)


def _now_local() -> datetime:
    return datetime.now()


class HistoryManager:
    """Unified storage for raw chat turns and episodic memory."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db_path = db_path or self._resolve_db_path()
        self._write_lock = threading.RLock()
        self._init_database()

    def _resolve_db_path(self) -> str:
        preferred = os.path.join(DATA_PATH, "chat_history.db")
        legacy = os.path.join(PROJECT_ROOT, "server", "data", "chat_history.db")

        os.makedirs(os.path.dirname(preferred), exist_ok=True)
        if not os.path.exists(preferred) and os.path.exists(legacy):
            try:
                shutil.copy2(legacy, preferred)
            except Exception:
                return legacy
        return preferred

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=20)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    def _init_database(self) -> None:
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)

        with self._write_lock, self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS chat_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT,
                    client_type TEXT,
                    conversation_id TEXT,
                    user_input TEXT NOT NULL,
                    assistant_response TEXT NOT NULL,
                    memory_refs_json TEXT NOT NULL DEFAULT '[]',
                    timestamp TEXT NOT NULL,
                    date TEXT NOT NULL,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS memory_episodes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT,
                    conversation_id TEXT,
                    topic TEXT NOT NULL,
                    summary_text TEXT NOT NULL,
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    date TEXT NOT NULL,
                    start_record_id INTEGER,
                    end_record_id INTEGER,
                    salience REAL NOT NULL DEFAULT 0.5,
                    status TEXT NOT NULL DEFAULT 'finalized',
                    source TEXT NOT NULL DEFAULT 'daily_consolidation',
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            self._ensure_column(cursor, "chat_history", "session_id", "TEXT")
            self._ensure_column(cursor, "chat_history", "client_type", "TEXT")
            self._ensure_column(cursor, "chat_history", "conversation_id", "TEXT")
            self._ensure_column(cursor, "chat_history", "memory_refs_json", "TEXT NOT NULL DEFAULT '[]'")
            self._ensure_column(cursor, "memory_episodes", "session_id", "TEXT")
            self._ensure_column(cursor, "memory_episodes", "conversation_id", "TEXT")
            self._migrate_single_user_scope(cursor)
            cursor.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_chat_history_session_conversation
                ON chat_history (session_id, conversation_id, id DESC)
                """
            )
            cursor.execute(
                "CREATE INDEX IF NOT EXISTS idx_chat_history_session_date "
                "ON chat_history (session_id, date)"
            )
            cursor.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_memory_episodes_session_conversation
                ON memory_episodes (session_id, conversation_id, id DESC)
                """
            )
            conn.commit()

    @staticmethod
    def _ensure_column(cursor: sqlite3.Cursor, table: str, column: str, column_type: str) -> None:
        cursor.execute(f"PRAGMA table_info({table})")
        columns = {row[1] for row in cursor.fetchall()}
        if column not in columns:
            cursor.execute(f"ALTER TABLE {table} ADD COLUMN {column} {column_type}")

    @staticmethod
    def _migrate_single_user_scope(cursor: sqlite3.Cursor) -> None:
        owner_session_id = get_memory_owner_session_id()
        shared_conversation_id = get_shared_conversation_id()
        cursor.execute(
            """
            UPDATE chat_history
            SET conversation_id = ?
            WHERE conversation_id IS NULL OR TRIM(conversation_id) = ''
            """,
            (shared_conversation_id,),
        )
        cursor.execute(
            """
            UPDATE chat_history
            SET session_id = ?
            WHERE session_id IS NULL OR TRIM(session_id) = '' OR TRIM(session_id) != ?
            """,
            (owner_session_id, owner_session_id),
        )
        cursor.execute(
            """
            UPDATE memory_episodes
            SET conversation_id = ?
            WHERE conversation_id IS NULL OR TRIM(conversation_id) = ''
            """,
            (shared_conversation_id,),
        )
        cursor.execute(
            """
            UPDATE memory_episodes
            SET session_id = ?
            WHERE session_id IS NULL OR TRIM(session_id) = '' OR TRIM(session_id) != ?
            """,
            (owner_session_id, owner_session_id),
        )
        cursor.execute(
            """
            UPDATE chat_history
            SET conversation_id = ?
            WHERE client_type IS NOT NULL
              AND conversation_id IS NOT NULL
              AND SUBSTR(conversation_id, 1, LENGTH(client_type) + 1) = client_type || '_'
            """,
            (shared_conversation_id,),
        )
        cursor.execute(
            """
            UPDATE memory_episodes
            SET conversation_id = ?
            WHERE conversation_id GLOB 'web_*'
               OR conversation_id GLOB 'mobile_*'
               OR conversation_id GLOB 'floating_window_*'
            """,
            (shared_conversation_id,),
        )

    @staticmethod
    def _normalize_timestamp(timestamp: Optional[str] = None) -> str:
        if timestamp:
            return str(timestamp)
        return _now_local().strftime("%Y-%m-%d %H:%M:%S")

    @staticmethod
    def _normalize_date(date_text: Optional[str], timestamp: str) -> str:
        if date_text:
            return str(date_text)
        return timestamp[:10]

    @staticmethod
    def _normalize_text(text: str) -> str:
        return "".join(str(text or "").strip().lower().split())

    @classmethod
    def _bigrams(cls, text: str) -> set[str]:
        normalized = cls._normalize_text(text)
        if not normalized:
            return set()
        if len(normalized) == 1:
            return {normalized}
        return {normalized[i : i + 2] for i in range(len(normalized) - 1)}

    @classmethod
    def _overlap_score(cls, query: str, text: str) -> float:
        query_terms = cls._bigrams(query)
        if not query_terms:
            return 0.0
        text_terms = cls._bigrams(text)
        if not text_terms:
            return 0.0
        overlap = len(query_terms & text_terms)
        return overlap / max(1, len(query_terms))

    @staticmethod
    def _recency_bonus(timestamp_text: str) -> float:
        try:
            ts = datetime.fromisoformat(timestamp_text.replace("Z", "+00:00"))
        except Exception:
            try:
                ts = datetime.strptime(timestamp_text, "%Y-%m-%d %H:%M:%S")
            except Exception:
                return 0.0
        delta_days = max(0.0, (_now_local() - ts).total_seconds() / 86400.0)
        return max(0.0, 1.0 - min(delta_days / 30.0, 1.0))

    def add_dialogue(
        self,
        user_input: str,
        assistant_response: str,
        *,
        session_id: Optional[str] = None,
        client_type: Optional[str] = None,
        conversation_id: Optional[str] = None,
        memory_refs: Optional[List[Dict[str, Any]]] = None,
        timestamp: Optional[str] = None,
        date: Optional[str] = None,
    ) -> int:
        normalized_session_id = (
            str(session_id or get_memory_owner_session_id()).strip()
            or get_memory_owner_session_id()
        )
        normalized_conversation_id = normalize_conversation_id(conversation_id)
        normalized_timestamp = self._normalize_timestamp(timestamp)
        normalized_date = self._normalize_date(date, normalized_timestamp)
        normalized_memory_refs = self._normalize_memory_refs(memory_refs)

        with self._write_lock, self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO chat_history (
                    session_id,
                    client_type,
                    conversation_id,
                    user_input,
                    assistant_response,
                    memory_refs_json,
                    timestamp,
                    date
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    normalized_session_id,
                    client_type,
                    normalized_conversation_id,
                    user_input,
                    assistant_response,
                    json.dumps(normalized_memory_refs, ensure_ascii=False),
                    normalized_timestamp,
                    normalized_date,
                ),
            )
            conn.commit()
            record_id = int(cursor.lastrowid)
        # Fold older turns into this conversation's compressed context in the
        # background, separately from the model-maintained shared note.
        try:
            from server.app.core_tool.core.main_manager.context_compression import (
                context_compression_store,
            )

            context_compression_store.maybe_compress_async(normalized_conversation_id)
        except Exception:
            pass
        return record_id

    @staticmethod
    def _normalize_memory_refs(value: object) -> List[Dict[str, Any]]:
        refs: List[Dict[str, Any]] = []
        seen = set()
        for raw in value if isinstance(value, list) else []:
            if not isinstance(raw, dict):
                continue
            try:
                doc_id = int(raw.get("id") or raw.get("doc_id"))
            except (TypeError, ValueError):
                continue
            memory_id = str(raw.get("memory_id") or "").strip()
            key = memory_id or str(doc_id)
            if key in seen:
                continue
            seen.add(key)
            try:
                score = float(raw.get("score") or 0.0)
            except (TypeError, ValueError):
                score = 0.0
            refs.append(
                {
                    "id": doc_id,
                    "memory_id": memory_id,
                    "text": str(raw.get("text") or "").strip()[:500],
                    "subject": str(raw.get("subject") or "").strip()[:160],
                    "predicate": str(raw.get("predicate") or "").strip()[:160],
                    "value": str(raw.get("value") or "").strip()[:500],
                    "fact_type": str(raw.get("fact_type") or "fact").strip().lower()[:40],
                    "status": str(raw.get("status") or raw.get("state") or "proposed").strip().lower()[:40],
                    "memory_role": str(raw.get("memory_role") or "").strip().lower()[:80],
                    "memory_domain": str(raw.get("memory_domain") or "").strip().lower()[:40],
                    "revision": max(1, int(raw.get("revision") or 1)),
                    "score": score,
                }
            )
            if len(refs) >= 24:
                break
        return refs

    @classmethod
    def _dialogue_row_to_dict(cls, row: sqlite3.Row) -> Dict[str, Any]:
        payload = dict(row)
        try:
            decoded = json.loads(str(payload.pop("memory_refs_json", "[]") or "[]"))
        except (TypeError, ValueError, json.JSONDecodeError):
            decoded = []
        payload["memory_refs"] = cls._normalize_memory_refs(decoded)
        return payload

    def get_recent_records(
        self,
        *,
        limit: int = 5,
        session_id: Optional[str] = None,
        conversation_id: Optional[str] = None,
        dialogue_only: bool = False,
    ) -> List[Dict[str, Any]]:
        normalized_conversation_id = normalize_conversation_id(conversation_id) if conversation_id is not None else None
        sql = """
            SELECT id, session_id, client_type, conversation_id, user_input, assistant_response, memory_refs_json, timestamp, date
            FROM chat_history
        """
        params: List[Any] = []
        clauses: List[str] = []
        if dialogue_only:
            clauses.extend(["COALESCE(client_type, '') != 'system'", "TRIM(user_input) != ''"])
        if session_id:
            clauses.append("session_id = ?")
            params.append(session_id)
        if normalized_conversation_id:
            clauses.append("conversation_id = ?")
            params.append(normalized_conversation_id)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(max(1, int(limit)))

        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()

        result: List[Dict[str, Any]] = []
        for row in reversed(rows):
            result.append(self._dialogue_row_to_dict(row))
        return result

    def get_recent_dialogues(
        self,
        limit: int = 5,
        *,
        session_id: Optional[str] = None,
        conversation_id: Optional[str] = None,
    ) -> List[str]:
        records = self.get_recent_records(
            limit=limit,
            session_id=session_id,
            conversation_id=conversation_id,
        )
        dialogues: List[str] = []
        for record in records:
            dialogues.append(
                f"[{record['timestamp']}] 用户：{record['user_input']} 助手：{record['assistant_response']}"
            )
        return dialogues

    def search_recent_records(
        self,
        query: str,
        *,
        limit: int = 5,
        session_id: Optional[str] = None,
        conversation_id: Optional[str] = None,
        candidate_limit: int = 80,
    ) -> List[Dict[str, Any]]:
        records = self.get_recent_records(
            limit=candidate_limit,
            session_id=session_id,
            conversation_id=conversation_id,
        )
        ranked: List[tuple[float, Dict[str, Any]]] = []

        for record in records:
            text = f"{record['user_input']} {record['assistant_response']}"
            score = self._overlap_score(query, text)
            if score <= 0:
                continue
            score += self._recency_bonus(record["timestamp"]) * 0.2
            ranked.append((score, record))

        ranked.sort(key=lambda item: item[0], reverse=True)
        return [item[1] for item in ranked[: max(1, int(limit))]]

    def get_today_dialogues(
        self,
        *,
        session_id: Optional[str] = None,
        conversation_id: Optional[str] = None,
    ) -> List[str]:
        today = _now_local().strftime("%Y-%m-%d")
        records = self.get_daily_records_by_date(
            today,
            session_id=session_id,
            conversation_id=conversation_id,
        )
        return [
            f"[{record['timestamp']}] 用户：{record['user_input']} 助手：{record['assistant_response']}"
            for record in records
        ]

    def get_dialogue_count(self) -> int:
        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM chat_history")
            value = cursor.fetchone()
        return int(value[0]) if value else 0

    @staticmethod
    def _build_conversation_title(text: object, conversation_id: object) -> str:
        raw = " ".join(str(text or "").strip().split())
        if raw:
            if len(raw) > 28:
                return raw[:28].rstrip() + "..."
            return raw
        fallback = str(conversation_id or "").strip() or "未命名话题"
        if len(fallback) > 28:
            return fallback[:28].rstrip() + "..."
        return fallback

    @staticmethod
    def _build_conversation_preview(text: object) -> str:
        raw = " ".join(str(text or "").strip().split())
        if len(raw) > 72:
            return raw[:72].rstrip() + "..."
        return raw

    def count_conversation_records(
        self, conversation_id: str, *, after_id: int = 0
    ) -> int:
        """Cheap turn count used by the memory-fold trigger."""
        normalized = normalize_conversation_id(conversation_id)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM chat_history WHERE conversation_id = ? AND id > ?",
                (normalized, int(after_id or 0)),
            ).fetchone()
        return int(row[0] or 0) if row else 0

    def clear_conversation(self, conversation_id: str) -> int:
        """Drop a conversation's dialogue history.

        The shared note files and schedules are deliberately untouched; the
        wake module's derived compression state is cleared separately by the
        caller.
        """
        normalized = normalize_conversation_id(conversation_id)
        with self._write_lock, self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "DELETE FROM chat_history WHERE conversation_id = ?",
                (normalized,),
            )
            conn.commit()
            return int(cursor.rowcount or 0)

    def clear_old_records(self, days: int = 30) -> None:
        cutoff_date = _now_local().strftime("%Y-%m-%d")
        with self._write_lock, self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                DELETE FROM chat_history
                WHERE date < date(?, ?)
                """,
                (cutoff_date, f"-{int(days)} days"),
            )
            conn.commit()

    def search_dialogues(
        self,
        *,
        session_id: str,
        conversation_id: str | None = None,
        dates: tuple[str, str] | None = None,
        keyword: str = "",
        clock: str = "",
        before_id: int | None = None,
        limit: int = 9,
    ) -> List[Dict[str, Any]]:
        clauses = ["session_id = ?"]
        params: List[Any] = [session_id]
        if conversation_id is not None:
            clauses.append("conversation_id = ?")
            params.append(normalize_conversation_id(conversation_id))
        if dates:
            clauses.append("date BETWEEN ? AND ?")
            params.extend(dates)
        if keyword:
            clauses.append("(instr(lower(user_input), lower(?)) > 0 OR instr(lower(assistant_response), lower(?)) > 0)")
            params.extend((keyword, keyword))
        if clock:
            clauses.append("substr(timestamp, 12, ?) = ?")
            params.extend((len(clock), clock))
        if before_id is not None:
            clauses.append("id < ?")
            params.append(before_id)
        params.append(max(1, min(100, limit)))
        sql = "SELECT * FROM chat_history WHERE " + " AND ".join(clauses) + " ORDER BY id DESC LIMIT ?"
        with self._connect() as conn:
            return [self._dialogue_row_to_dict(row) for row in conn.execute(sql, params)]

    def get_daily_records_by_date(
        self,
        date: str,
        *,
        session_id: Optional[str] = None,
        conversation_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        normalized_conversation_id = normalize_conversation_id(conversation_id) if conversation_id is not None else None
        sql = """
            SELECT id, session_id, client_type, conversation_id, user_input, assistant_response, memory_refs_json, timestamp, date
            FROM chat_history
            WHERE date = ?
        """
        params: List[Any] = [date]
        if session_id:
            sql += " AND session_id = ?"
            params.append(session_id)
        if normalized_conversation_id:
            sql += " AND conversation_id = ?"
            params.append(normalized_conversation_id)
        sql += " ORDER BY id"

        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._dialogue_row_to_dict(row) for row in rows]

    def get_conversation_records(
        self,
        conversation_id: str,
        *,
        session_id: Optional[str] = None,
        client_type: Optional[str] = None,
        limit: Optional[int] = None,
        after_id: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        normalized_conversation_id = normalize_conversation_id(conversation_id)
        sql = """
            SELECT id, session_id, client_type, conversation_id, user_input, assistant_response, memory_refs_json, timestamp, date
            FROM chat_history
            WHERE conversation_id = ?
        """
        params: List[Any] = [normalized_conversation_id]
        if session_id:
            sql += " AND session_id = ?"
            params.append(session_id)
        if client_type:
            sql += " AND client_type = ?"
            params.append(client_type)
        if after_id is not None:
            sql += " AND id > ?"
            params.append(after_id)
        newest_first = after_id is None and limit is not None and limit > 0
        sql += " ORDER BY id DESC" if newest_first else " ORDER BY id"
        if limit is not None and limit > 0:
            sql += " LIMIT ?"
            params.append(limit)

        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()

        return [self._dialogue_row_to_dict(row) for row in (reversed(rows) if newest_first else rows)]

    def get_conversation_title(self, conversation_id: str) -> str:
        """Return the stable conversation-level title used by project memory."""
        normalized = normalize_conversation_id(conversation_id)
        if normalized == get_shared_conversation_id():
            return SHARED_CONVERSATION_TITLE
        with self._connect() as conn:
            first = conn.execute(
                """SELECT user_input,assistant_response FROM chat_history
                     WHERE conversation_id=? ORDER BY id LIMIT 1""",
                (normalized,),
            ).fetchone()
        if not first:
            return ""
        title_source = first["user_input"] or first["assistant_response"] or ""
        return self._build_conversation_title(title_source, normalized)

    def list_conversations(
        self,
        *,
        session_id: Optional[str] = None,
        client_type: Optional[str] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        sql = """
            SELECT conversation_id,
                   MIN(id) AS first_record_id,
                   MAX(id) AS last_record_id,
                   COUNT(*) AS turn_count,
                   MIN(timestamp) AS started_at,
                   MAX(timestamp) AS updated_at
            FROM chat_history
            WHERE conversation_id IS NOT NULL
              AND TRIM(conversation_id) != ''
        """
        params: List[Any] = []
        if session_id:
            sql += " AND session_id = ?"
            params.append(session_id)
        if client_type:
            sql += " AND client_type = ?"
            params.append(client_type)
        sql += """
            GROUP BY conversation_id
            ORDER BY last_record_id DESC
            LIMIT ?
        """
        params.append(max(1, int(limit)))

        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
            result: List[Dict[str, Any]] = []
            for row in rows:
                first_record = conn.execute(
                    """
                    SELECT user_input, assistant_response, timestamp
                    FROM chat_history
                    WHERE id = ?
                    """,
                    (row["first_record_id"],),
                ).fetchone()
                last_record = conn.execute(
                    """
                    SELECT user_input, assistant_response, timestamp
                    FROM chat_history
                    WHERE id = ?
                    """,
                    (row["last_record_id"],),
                ).fetchone()
                title_source = ""
                preview_source = ""
                if first_record:
                    title_source = (
                        first_record["user_input"]
                        or first_record["assistant_response"]
                        or ""
                    )
                if last_record:
                    preview_source = (
                        last_record["assistant_response"]
                        or last_record["user_input"]
                        or ""
                    )
                conversation_id = str(row["conversation_id"] or "").strip()
                is_default = conversation_id == get_shared_conversation_id()
                if is_default:
                    title = SHARED_CONVERSATION_TITLE
                else:
                    title = self._build_conversation_title(title_source, conversation_id)
                result.append(
                    {
                        "conversation_id": conversation_id,
                        "title": title,
                        "preview": self._build_conversation_preview(preview_source),
                        "turn_count": int(row["turn_count"] or 0),
                        "started_at": row["started_at"],
                        "updated_at": row["updated_at"],
                        "is_default": is_default,
                    }
                )

        # The default (home) conversation is a permanent fixture: it exists in
        # the rail from the very first launch, always first, even before any
        # message was recorded.
        if not any(item.get("is_default") for item in result):
            result.insert(
                0,
                {
                    "conversation_id": get_shared_conversation_id(),
                    "title": SHARED_CONVERSATION_TITLE,
                    "preview": "",
                    "turn_count": 0,
                    "started_at": "",
                    "updated_at": "",
                    "is_default": True,
                },
            )
        else:
            result.sort(key=lambda item: 0 if item.get("is_default") else 1)
        return result

    def list_available_dates(self) -> List[str]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT DISTINCT date FROM chat_history ORDER BY date"
            ).fetchall()
        return [str(row[0]) for row in rows if row and row[0]]

    def create_episode(
        self,
        *,
        session_id: Optional[str],
        conversation_id: Optional[str] = None,
        date: str,
        topic: str,
        summary_text: str,
        tags: Optional[Iterable[str]] = None,
        start_record_id: Optional[int] = None,
        end_record_id: Optional[int] = None,
        salience: float = 0.5,
        status: str = "finalized",
        source: str = "daily_consolidation",
    ) -> int:
        tags_json = json.dumps(list(tags or []), ensure_ascii=False)
        normalized_session_id = (
            str(session_id or get_memory_owner_session_id()).strip()
            or get_memory_owner_session_id()
        )
        normalized_conversation_id = normalize_conversation_id(conversation_id)
        with self._write_lock, self._connect() as conn:
            cursor = conn.cursor()
            existing = cursor.execute(
                """
                SELECT id
                FROM memory_episodes
                WHERE session_id = ? AND conversation_id = ? AND date = ? AND source = ?
                ORDER BY id DESC
                LIMIT 1
                """,
                (normalized_session_id, normalized_conversation_id, date, source),
            ).fetchone()
            if existing:
                episode_id = int(existing["id"])
                cursor.execute(
                    """
                    UPDATE memory_episodes
                    SET topic = ?, summary_text = ?, tags_json = ?,
                        start_record_id = ?, end_record_id = ?, salience = ?,
                        status = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (
                        topic,
                        summary_text,
                        tags_json,
                        start_record_id,
                        end_record_id,
                        float(salience),
                        status,
                        episode_id,
                    ),
                )
                conn.commit()
                return episode_id
            cursor.execute(
                """
                INSERT INTO memory_episodes (
                    session_id,
                    conversation_id,
                    topic,
                    summary_text,
                    tags_json,
                    date,
                    start_record_id,
                    end_record_id,
                    salience,
                    status,
                    source,
                    updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                """,
                (
                    normalized_session_id,
                    normalized_conversation_id,
                    topic,
                    summary_text,
                    tags_json,
                    date,
                    start_record_id,
                    end_record_id,
                    max(0.0, min(float(salience), 1.0)),
                    status,
                    source,
                ),
            )
            conn.commit()
            return int(cursor.lastrowid)

    def list_recent_episodes(
        self,
        *,
        limit: int = 5,
        session_id: Optional[str] = None,
        conversation_id: Optional[str] = None,
        date: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        normalized_conversation_id = normalize_conversation_id(conversation_id) if conversation_id is not None else None
        sql = """
            SELECT id, session_id, conversation_id, topic, summary_text, tags_json, date, start_record_id, end_record_id,
                   salience, status, source, created_at, updated_at
            FROM memory_episodes
            WHERE 1 = 1
        """
        params: List[Any] = []
        if session_id:
            sql += " AND session_id = ?"
            params.append(session_id)
        if normalized_conversation_id:
            sql += " AND conversation_id = ?"
            params.append(normalized_conversation_id)
        if date:
            sql += " AND date = ?"
            params.append(date)
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(max(1, int(limit)))

        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [dict(row) for row in rows]

    def search_episodes(
        self,
        query: str,
        *,
        limit: int = 5,
        session_id: Optional[str] = None,
        conversation_id: Optional[str] = None,
        candidate_limit: int = 120,
    ) -> List[Dict[str, Any]]:
        episodes = self.list_recent_episodes(
            limit=candidate_limit,
            session_id=session_id,
            conversation_id=conversation_id,
        )
        ranked: List[tuple[float, Dict[str, Any]]] = []

        for episode in episodes:
            tags_text = str(episode.get("tags_json") or "")
            searchable = f"{episode.get('topic', '')} {episode.get('summary_text', '')} {tags_text}"
            score = self._overlap_score(query, searchable)
            if score <= 0:
                continue
            score += max(0.0, min(float(episode.get("salience") or 0.0), 1.0)) * 0.35
            score += self._recency_bonus(f"{episode.get('date', '')} 00:00:00") * 0.2
            ranked.append((score, episode))

        ranked.sort(key=lambda item: item[0], reverse=True)
        return [item[1] for item in ranked[: max(1, int(limit))]]


history_manager = HistoryManager()
