"""配置加载：YAML + 环境变量."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field

from bilinote.models import UserProfile

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class BilibiliCredConfig(BaseModel):
    sessdata: str = ""
    bili_jct: str = ""
    buvid3: str = ""
    dedeuserid: str = ""

    def is_logged_in(self) -> bool:
        return bool(self.sessdata)


class RecommendConfig(BaseModel):
    weight_tag: float = 0.35
    weight_keyword: float = 0.20
    weight_up: float = 0.15
    weight_popularity: float = 0.15
    weight_recency: float = 0.10
    weight_duration: float = 0.05
    candidate_per_keyword: int = 20
    top_k: int = 15
    history_boost: float = 0.3
    favorite_boost: float = 0.5


class TranscribeConfig(BaseModel):
    engine: str = "auto"
    model: str = "base"
    language: str = "zh"
    prefer_subtitle: bool = True
    keep_audio: bool = True
    allow_download: bool = True
    audio_dir: str = "data/audio"
    transcript_dir: str = "data/transcripts"
    downloaders: list[str] = Field(default_factory=lambda: ["ytdlp", "bbdown"])


class NotesConfig(BaseModel):
    # 默认走环境里的 DeepSeek（SYSTEM_LLM_*）；也可显式配置
    provider: str = "deepseek"
    base_url: str = "https://api.deepseek.com"
    model: str = "deepseek-chat"
    api_key_env: str = "SYSTEM_LLM_API_KEY"  # 优先读此环境变量
    notes_dir: str = "data/notes"
    default_style: str = "structured"


class WebConfig(BaseModel):
    host: str = "127.0.0.1"
    port: int = 8765


class AppConfig(BaseModel):
    data_dir: str = "data"
    bilibili: BilibiliCredConfig = Field(default_factory=BilibiliCredConfig)
    profile: UserProfile = Field(default_factory=UserProfile)
    recommend: RecommendConfig = Field(default_factory=RecommendConfig)
    transcribe: TranscribeConfig = Field(default_factory=TranscribeConfig)
    notes: NotesConfig = Field(default_factory=NotesConfig)
    web: WebConfig = Field(default_factory=WebConfig)

    def resolve_path(self, p: str | Path) -> Path:
        path = Path(p)
        if path.is_absolute():
            return path
        return (PROJECT_ROOT / path).resolve()

    @property
    def warehouse_db(self) -> Path:
        return self.resolve_path(self.data_dir) / "warehouse" / "warehouse.db"

    @property
    def audio_dir(self) -> Path:
        return self.resolve_path(self.transcribe.audio_dir)

    @property
    def transcript_dir(self) -> Path:
        return self.resolve_path(self.transcribe.transcript_dir)

    @property
    def notes_dir(self) -> Path:
        return self.resolve_path(self.notes.notes_dir)


def _strip_env(val: str) -> str:
    """去掉 .env 引号与首尾空白."""
    val = (val or "").strip()
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
        val = val[1:-1]
    return val.strip()


def _env_override(cfg: AppConfig) -> AppConfig:
    b = cfg.bilibili
    b.sessdata = _strip_env(os.getenv("BILI_SESSDATA", b.sessdata) or "")
    b.bili_jct = _strip_env(os.getenv("BILI_JCT", b.bili_jct) or "")
    b.buvid3 = _strip_env(os.getenv("BILI_BUVID3", b.buvid3) or "")
    b.dedeuserid = _strip_env(os.getenv("BILI_DEDEUSERID", b.dedeuserid) or "")
    cfg.bilibili = b

    # DeepSeek / 通用 OpenAI 兼容：对齐 Chaco 环境变量
    # SYSTEM_LLM_* 优先，其次 DEEPSEEK_* / OPENAI_*
    n = cfg.notes
    base = (
        os.getenv("SYSTEM_LLM_BASE_URL")
        or os.getenv("DEEPSEEK_BASE_URL")
        or os.getenv("OPENAI_BASE_URL")
        or n.base_url
    )
    model = (
        os.getenv("SYSTEM_LLM_MODEL_NAME")
        or os.getenv("DEEPSEEK_MODEL")
        or os.getenv("OPENAI_MODEL")
        or n.model
    )
    # deepseek 官方根地址补 /v1
    if base.rstrip("/").endswith("api.deepseek.com"):
        base = base.rstrip("/") + "/v1"
    n.base_url = base
    n.model = model
    if "deepseek" in (base or "").lower() or "deepseek" in (model or "").lower():
        n.provider = "deepseek"
    cfg.notes = n
    return cfg


def resolve_llm_api_key(cfg: Optional[AppConfig] = None) -> str:
    """解析笔记用 LLM API Key（DeepSeek / SYSTEM_LLM 优先）."""
    env_name = "SYSTEM_LLM_API_KEY"
    if cfg is not None:
        env_name = cfg.notes.api_key_env or env_name
    for key in (
        env_name,
        "SYSTEM_LLM_API_KEY",
        "DEEPSEEK_API_KEY",
        "TOOL_LLM_API_KEY",
        "OPENAI_API_KEY",
        "XAI_API_KEY",
    ):
        val = os.getenv(key) or ""
        if val.strip():
            return val.strip()
    return ""


def load_config(path: Optional[str | Path] = None) -> AppConfig:
    load_dotenv(PROJECT_ROOT / ".env")

    candidates: list[Path] = []
    if path:
        candidates.append(Path(path))
    candidates.extend(
        [
            PROJECT_ROOT / "config.yaml",
            PROJECT_ROOT / "config.example.yaml",
        ]
    )

    raw: dict[str, Any] = {}
    for c in candidates:
        if c.is_file():
            with open(c, encoding="utf-8") as f:
                raw = yaml.safe_load(f) or {}
            break

    cfg = AppConfig.model_validate(raw)
    return _env_override(cfg)


def save_profile_section(profile: UserProfile, path: Optional[Path] = None) -> Path:
    cfg_path = path or (PROJECT_ROOT / "config.yaml")
    data: dict[str, Any] = {}
    if cfg_path.is_file():
        with open(cfg_path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
    elif (PROJECT_ROOT / "config.example.yaml").is_file():
        with open(PROJECT_ROOT / "config.example.yaml", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
    data["profile"] = profile.model_dump()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    with open(cfg_path, "w", encoding="utf-8") as f:
        yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False)
    return cfg_path


def write_netscape_cookies(cfg: AppConfig, dest: Optional[Path] = None) -> Optional[Path]:
    """把 SESSDATA 等写成 yt-dlp 可用的 Netscape cookies 文件."""
    b = cfg.bilibili
    if not b.sessdata:
        return None
    dest = dest or (cfg.resolve_path(cfg.data_dir) / "cookies.txt")
    dest.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Netscape HTTP Cookie File",
        "# Generated by BiliNote for yt-dlp",
        "",
    ]

    def row(name: str, value: str) -> str:
        return f".bilibili.com\tTRUE\t/\tFALSE\t0\t{name}\t{value}"

    lines.append(row("SESSDATA", b.sessdata))
    if b.bili_jct:
        lines.append(row("bili_jct", b.bili_jct))
    if b.buvid3:
        lines.append(row("buvid3", b.buvid3))
    if b.dedeuserid:
        lines.append(row("DedeUserID", b.dedeuserid))
    dest.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return dest
