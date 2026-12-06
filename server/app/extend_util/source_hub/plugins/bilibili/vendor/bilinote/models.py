"""领域数据模型."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class VideoStatus(str, Enum):
    """仓库中视频的处理状态."""

    CANDIDATE = "candidate"
    IN_WAREHOUSE = "in_warehouse"
    AUDIO_READY = "audio_ready"
    TRANSCRIBED = "transcribed"
    NOTED = "noted"
    ARCHIVED = "archived"


class VideoSource(str, Enum):
    SEARCH = "search"
    HISTORY = "history"
    FAVORITE = "favorite"
    MANUAL = "manual"
    RECOMMEND = "recommend"


class VideoMeta(BaseModel):
    """统一视频元数据（仓库核心实体）."""

    bvid: str
    aid: Optional[int] = None
    title: str = ""
    description: str = ""
    owner_mid: Optional[int] = None
    owner_name: str = ""
    duration: int = 0
    pic: str = ""
    tags: list[str] = Field(default_factory=list)
    tid: Optional[int] = None
    tname: str = ""
    pubdate: Optional[int] = None
    view: int = 0
    like: int = 0
    coin: int = 0
    favorite: int = 0
    share: int = 0
    danmaku: int = 0
    reply: int = 0
    url: str = ""

    source: VideoSource = VideoSource.MANUAL
    status: VideoStatus = VideoStatus.IN_WAREHOUSE
    local_video_path: Optional[str] = None
    local_audio_path: Optional[str] = None
    transcript_path: Optional[str] = None
    note_path: Optional[str] = None
    user_tags: list[str] = Field(default_factory=list)
    notes_summary: str = ""
    score: float = 0.0
    extra: dict[str, Any] = Field(default_factory=dict)
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    def ensure_url(self) -> str:
        if not self.url and self.bvid:
            self.url = f"https://www.bilibili.com/video/{self.bvid}"
        return self.url


class FavoriteFolder(BaseModel):
    media_id: int
    title: str = ""
    media_count: int = 0


class UserProfile(BaseModel):
    """用户画像：偏好标签 + 行为信号."""

    tags: dict[str, float] = Field(default_factory=dict)
    preferred_ups: list[int] = Field(default_factory=list)
    blocked_ups: list[int] = Field(default_factory=list)
    duration_prefer_sec: int = 900
    duration_tolerance_sec: int = 1800
    tids: list[int] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    negative_keywords: list[str] = Field(default_factory=list)
    auto_learn: bool = True
    learned_tags: dict[str, float] = Field(default_factory=dict)
    learned_ups: dict[int, float] = Field(default_factory=dict)

    def effective_tags(self) -> dict[str, float]:
        merged = dict(self.tags)
        for k, v in self.learned_tags.items():
            merged[k] = merged.get(k, 0.0) + v
        return merged


class RecommendItem(BaseModel):
    video: VideoMeta
    score: float
    reasons: list[str] = Field(default_factory=list)
    breakdown: dict[str, float] = Field(default_factory=dict)


class TranscriptSegment(BaseModel):
    start: float
    end: float
    text: str


class Transcript(BaseModel):
    bvid: str
    language: str = "zh"
    engine: str = ""
    model: str = ""
    source: str = "asr"  # subtitle | asr
    downloader: str = ""
    full_text: str = ""
    segments: list[TranscriptSegment] = Field(default_factory=list)
    created_at: Optional[datetime] = None
    extra: dict[str, Any] = Field(default_factory=dict)


class NoteDoc(BaseModel):
    bvid: str
    title: str = ""
    style: str = "structured"
    content_md: str = ""
    key_points: list[str] = Field(default_factory=list)
    created_at: Optional[datetime] = None
