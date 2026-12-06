"""SQLite 视频仓库."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Optional

from bilinote.models import VideoMeta, VideoSource, VideoStatus, utcnow


def _dt_to_str(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    return dt.isoformat()


def _str_to_dt(s: Optional[str]) -> Optional[datetime]:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return None


class Warehouse:
    def __init__(self, db_path: Path | str):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS videos (
                    bvid TEXT PRIMARY KEY,
                    aid INTEGER,
                    title TEXT,
                    description TEXT,
                    owner_mid INTEGER,
                    owner_name TEXT,
                    duration INTEGER DEFAULT 0,
                    pic TEXT,
                    tags TEXT,
                    tid INTEGER,
                    tname TEXT,
                    pubdate INTEGER,
                    view_count INTEGER DEFAULT 0,
                    like_count INTEGER DEFAULT 0,
                    coin INTEGER DEFAULT 0,
                    favorite INTEGER DEFAULT 0,
                    share INTEGER DEFAULT 0,
                    danmaku INTEGER DEFAULT 0,
                    reply INTEGER DEFAULT 0,
                    url TEXT,
                    source TEXT,
                    status TEXT,
                    local_video_path TEXT,
                    local_audio_path TEXT,
                    transcript_path TEXT,
                    note_path TEXT,
                    user_tags TEXT,
                    notes_summary TEXT,
                    score REAL DEFAULT 0,
                    extra TEXT,
                    created_at TEXT,
                    updated_at TEXT
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_videos_status ON videos(status)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_videos_source ON videos(source)"
            )

    def _row_to_meta(self, row: sqlite3.Row) -> VideoMeta:
        d = dict(row)
        return VideoMeta(
            bvid=d["bvid"],
            aid=d["aid"],
            title=d["title"] or "",
            description=d["description"] or "",
            owner_mid=d["owner_mid"],
            owner_name=d["owner_name"] or "",
            duration=d["duration"] or 0,
            pic=d["pic"] or "",
            tags=json.loads(d["tags"] or "[]"),
            tid=d["tid"],
            tname=d["tname"] or "",
            pubdate=d["pubdate"],
            view=d["view_count"] or 0,
            like=d["like_count"] or 0,
            coin=d["coin"] or 0,
            favorite=d["favorite"] or 0,
            share=d["share"] or 0,
            danmaku=d["danmaku"] or 0,
            reply=d["reply"] or 0,
            url=d["url"] or "",
            source=VideoSource(d["source"] or "manual"),
            status=VideoStatus(d["status"] or "in_warehouse"),
            local_video_path=d["local_video_path"],
            local_audio_path=d["local_audio_path"],
            transcript_path=d["transcript_path"],
            note_path=d["note_path"],
            user_tags=json.loads(d["user_tags"] or "[]"),
            notes_summary=d["notes_summary"] or "",
            score=d["score"] or 0.0,
            extra=json.loads(d["extra"] or "{}"),
            created_at=_str_to_dt(d["created_at"]),
            updated_at=_str_to_dt(d["updated_at"]),
        )

    def add(self, video: VideoMeta, upsert: bool = True) -> VideoMeta:
        video.ensure_url()
        now = utcnow()
        existing = self.get(video.bvid)
        if existing and not upsert:
            return existing
        if existing:
            video.created_at = existing.created_at or now
            # 保留已有路径/产物，除非新值非空
            video.local_video_path = video.local_video_path or existing.local_video_path
            video.local_audio_path = video.local_audio_path or existing.local_audio_path
            video.transcript_path = video.transcript_path or existing.transcript_path
            video.note_path = video.note_path or existing.note_path
            if video.status == VideoStatus.IN_WAREHOUSE and existing.status not in (
                VideoStatus.CANDIDATE,
                VideoStatus.IN_WAREHOUSE,
            ):
                video.status = existing.status
        else:
            video.created_at = video.created_at or now
        video.updated_at = now

        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO videos (
                    bvid, aid, title, description, owner_mid, owner_name,
                    duration, pic, tags, tid, tname, pubdate,
                    view_count, like_count, coin, favorite, share, danmaku, reply,
                    url, source, status, local_video_path, local_audio_path,
                    transcript_path, note_path, user_tags, notes_summary,
                    score, extra, created_at, updated_at
                ) VALUES (
                    ?,?,?,?,?,?, ?,?,?,?,?,?, ?,?,?,?,?,?,?, ?,?,?,?,?, ?,?,?,?, ?,?,?,?
                )
                ON CONFLICT(bvid) DO UPDATE SET
                    aid=excluded.aid,
                    title=excluded.title,
                    description=excluded.description,
                    owner_mid=excluded.owner_mid,
                    owner_name=excluded.owner_name,
                    duration=excluded.duration,
                    pic=excluded.pic,
                    tags=excluded.tags,
                    tid=excluded.tid,
                    tname=excluded.tname,
                    pubdate=excluded.pubdate,
                    view_count=excluded.view_count,
                    like_count=excluded.like_count,
                    coin=excluded.coin,
                    favorite=excluded.favorite,
                    share=excluded.share,
                    danmaku=excluded.danmaku,
                    reply=excluded.reply,
                    url=excluded.url,
                    source=excluded.source,
                    status=excluded.status,
                    local_video_path=COALESCE(excluded.local_video_path, videos.local_video_path),
                    local_audio_path=COALESCE(excluded.local_audio_path, videos.local_audio_path),
                    transcript_path=COALESCE(excluded.transcript_path, videos.transcript_path),
                    note_path=COALESCE(excluded.note_path, videos.note_path),
                    user_tags=excluded.user_tags,
                    notes_summary=excluded.notes_summary,
                    score=excluded.score,
                    extra=excluded.extra,
                    updated_at=excluded.updated_at
                """,
                (
                    video.bvid,
                    video.aid,
                    video.title,
                    video.description,
                    video.owner_mid,
                    video.owner_name,
                    video.duration,
                    video.pic,
                    json.dumps(video.tags, ensure_ascii=False),
                    video.tid,
                    video.tname,
                    video.pubdate,
                    video.view,
                    video.like,
                    video.coin,
                    video.favorite,
                    video.share,
                    video.danmaku,
                    video.reply,
                    video.url,
                    video.source.value,
                    video.status.value,
                    video.local_video_path,
                    video.local_audio_path,
                    video.transcript_path,
                    video.note_path,
                    json.dumps(video.user_tags, ensure_ascii=False),
                    video.notes_summary,
                    video.score,
                    json.dumps(video.extra, ensure_ascii=False),
                    _dt_to_str(video.created_at),
                    _dt_to_str(video.updated_at),
                ),
            )
        return video

    def add_batch(self, videos: list[VideoMeta]) -> int:
        n = 0
        for v in videos:
            self.add(v)
            n += 1
        return n

    def get(self, bvid: str) -> Optional[VideoMeta]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM videos WHERE bvid = ?", (bvid,)
            ).fetchone()
        return self._row_to_meta(row) if row else None

    def list(
        self,
        status: Optional[str] = None,
        source: Optional[str] = None,
        q: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[VideoMeta]:
        clauses: list[str] = []
        params: list[object] = []
        if status:
            clauses.append("status = ?")
            params.append(status)
        if source:
            clauses.append("source = ?")
            params.append(source)
        if q:
            clauses.append("(title LIKE ? OR description LIKE ? OR bvid LIKE ?)")
            like = f"%{q}%"
            params.extend([like, like, like])
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        sql = f"SELECT * FROM videos{where} ORDER BY updated_at DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        with self._conn() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._row_to_meta(r) for r in rows]

    def update_paths(
        self,
        bvid: str,
        video: Optional[str] = None,
        audio: Optional[str] = None,
    ) -> Optional[VideoMeta]:
        meta = self.get(bvid)
        if not meta:
            return None
        if video is not None:
            meta.local_video_path = video
        if audio is not None:
            meta.local_audio_path = audio
            if audio:
                if meta.status in (VideoStatus.IN_WAREHOUSE, VideoStatus.CANDIDATE):
                    meta.status = VideoStatus.AUDIO_READY
        return self.add(meta)

    def update_status(self, bvid: str, status: VideoStatus | str) -> Optional[VideoMeta]:
        meta = self.get(bvid)
        if not meta:
            return None
        meta.status = VideoStatus(status) if isinstance(status, str) else status
        return self.add(meta)

    def set_transcript(self, bvid: str, path: str) -> Optional[VideoMeta]:
        meta = self.get(bvid)
        if not meta:
            return None
        meta.transcript_path = path
        meta.status = VideoStatus.TRANSCRIBED
        return self.add(meta)

    def set_note(self, bvid: str, path: str, summary: str = "") -> Optional[VideoMeta]:
        meta = self.get(bvid)
        if not meta:
            return None
        meta.note_path = path
        if summary:
            meta.notes_summary = summary
        meta.status = VideoStatus.NOTED
        return self.add(meta)

    def remove(self, bvid: str) -> bool:
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM videos WHERE bvid = ?", (bvid,))
            return cur.rowcount > 0

    def count(self) -> int:
        with self._conn() as conn:
            row = conn.execute("SELECT COUNT(*) AS c FROM videos").fetchone()
        return int(row["c"]) if row else 0

    def all_bvids(self) -> set[str]:
        with self._conn() as conn:
            rows = conn.execute("SELECT bvid FROM videos").fetchall()
        return {r["bvid"] for r in rows}
