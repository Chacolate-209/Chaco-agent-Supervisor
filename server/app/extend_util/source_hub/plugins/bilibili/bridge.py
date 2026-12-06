from __future__ import annotations

"""
Thin bridge into bilinote with Chaco monorepo paths.

Runtime model:
- One shared Chaco Python env (desktop-lock / conda Chaco) — no channel-specific venv
- bilinote source is vendored with this Source Hub plugin, not loaded from a sibling project
- Data & credentials only under data/source_hub/**
"""

import os
import sys
from pathlib import Path
from typing import Any, Dict, Optional

from server.app.extend_util.source_hub.paths import (
    materials_archive_channel_dir,
    source_hub_data_dir,
)


def bilinote_repo_root() -> Path:
    """Internal vendor root containing the bundled ``bilinote`` package."""
    return Path(__file__).resolve().parent / "vendor"


def ensure_bilinote_path() -> Path:
    """
    Make ``import bilinote`` resolve to the Source Hub bundled source.

    Keeping this compatibility shim means the imported code can retain its original
    package name, while Chaco has no runtime dependency on ``./bili-note`` or an
    editable install from that directory.
    """
    root = bilinote_repo_root()
    package_dir = root / "bilinote"
    if not package_dir.is_dir():
        raise FileNotFoundError(f"Bundled bilinote package not found: {package_dir}")

    root_s = str(root)
    if root_s in sys.path:
        sys.path.remove(root_s)
    sys.path.insert(0, root_s)

    loaded = sys.modules.get("bilinote")
    if loaded is not None:
        loaded_file = Path(getattr(loaded, "__file__", "") or "").resolve()
        if package_dir not in loaded_file.parents:
            raise RuntimeError(
                "An external bilinote package is already loaded. Restart the Chaco "
                "server so the bundled Source Hub package can be used."
            )

    import bilinote  # noqa: F401

    return root


def channel_data_dir() -> Path:
    path = materials_archive_channel_dir("bilibili")
    path.mkdir(parents=True, exist_ok=True)
    return path


def credentials_dir() -> Path:
    path = source_hub_data_dir() / "bilibili"
    path.mkdir(parents=True, exist_ok=True)
    return path


def credentials_env_path() -> Path:
    return credentials_dir() / ".env"


def load_host_config():
    """Build bilinote AppConfig rooted at materials/archives/bilibili + host credentials."""
    ensure_bilinote_path()
    from bilinote.config import AppConfig, BilibiliCredConfig

    # Host credentials only (never require a bundled-package .env in production).
    env_path = credentials_env_path()
    if env_path.exists():
        try:
            from dotenv import load_dotenv

            load_dotenv(env_path, override=True)
        except Exception:
            pass

    data_dir = channel_data_dir()
    # Plugin defaults are deliberately created in-process.  User data and credentials
    # are owned by Source Hub, so no external package config file is consulted.
    cfg = AppConfig()

    # Force Chaco materials paths (absolute) so resolve_path never escapes to a package-local data dir.
    cfg.data_dir = str(data_dir)
    cfg.transcribe.audio_dir = str(data_dir / "audio")
    cfg.transcribe.transcript_dir = str(data_dir / "transcripts")
    cfg.notes.notes_dir = str(data_dir / "notes")
    for sub in ("audio", "transcripts", "notes", "warehouse"):
        (data_dir / sub).mkdir(parents=True, exist_ok=True)

    # Let the bundled video-transcription pipeline select its own optional ASR engine.
    if not str(cfg.transcribe.engine or "").strip():
        cfg.transcribe.engine = "auto"

    cfg.bilibili = BilibiliCredConfig(
        sessdata=os.getenv("BILI_SESSDATA", "") or cfg.bilibili.sessdata,
        bili_jct=os.getenv("BILI_JCT", "") or cfg.bilibili.bili_jct,
        buvid3=os.getenv("BILI_BUVID3", "") or cfg.bilibili.buvid3,
        dedeuserid=os.getenv("BILI_DEDEUSERID", "") or cfg.bilibili.dedeuserid,
    )
    return cfg


def profile_from_host() -> Dict[str, Any]:
    """Map Source Hub global + bilibili specialty → bilinote-like profile fields."""
    from server.app.extend_util.source_hub.interest_profile import (
        interest_profile_store,
        resolve_search_profile,
    )

    interest_profile_store.ensure_defaults()
    resolved = resolve_search_profile("bilibili")
    global_p = interest_profile_store.get_global()
    specialty = interest_profile_store.get_specialty("bilibili")

    tags: Dict[str, float] = {}
    for interest in resolved.interests:
        tags[interest] = float(resolved.interest_weights.get(interest, 0.6))
    for t in specialty.topics:
        tags.setdefault(t, 0.7)

    keywords = list(resolved.search_queries)
    negative = list(resolved.exclude_terms)
    settings = dict(specialty.settings or {})

    return {
        "tags": tags,
        "keywords": keywords,
        "negative_keywords": negative,
        "preferred_ups": [int(x) for x in (settings.get("preferred_ups") or []) if str(x).isdigit()],
        "blocked_ups": [int(x) for x in (settings.get("blocked_ups") or []) if str(x).isdigit()],
        "duration_prefer_sec": int(settings.get("duration_prefer_sec") or 900),
        "duration_tolerance_sec": int(settings.get("duration_tolerance_sec") or 1800),
        "auto_learn": bool(settings.get("auto_learn", True)),
        "goal": global_p.goal,
        "skills": list(global_p.skills),
        "resolved": resolved.to_dict(),
    }


def apply_host_profile(cfg) -> Any:
    """Inject host interest profile into bilinote config.profile."""
    from bilinote.models import UserProfile

    raw = profile_from_host()
    cfg.profile = UserProfile(
        tags=dict(raw.get("tags") or {}),
        keywords=list(raw.get("keywords") or []),
        negative_keywords=list(raw.get("negative_keywords") or []),
        preferred_ups=list(raw.get("preferred_ups") or []),
        blocked_ups=list(raw.get("blocked_ups") or []),
        duration_prefer_sec=int(raw.get("duration_prefer_sec") or 900),
        duration_tolerance_sec=int(raw.get("duration_tolerance_sec") or 1800),
        auto_learn=bool(raw.get("auto_learn", True)),
    )
    return cfg


def video_meta_to_item(meta: Any, *, match_score: float = 0.0, reasons: list | None = None) -> Dict[str, Any]:
    """Normalize bilinote VideoMeta → Source Hub / materials item dict."""
    bvid = str(getattr(meta, "bvid", None) or (meta.get("bvid") if isinstance(meta, dict) else "") or "")
    if isinstance(meta, dict):
        data = dict(meta)
    else:
        data = meta.model_dump(mode="json") if hasattr(meta, "model_dump") else dict(meta)
    title = str(data.get("title") or bvid)
    url = str(data.get("url") or (f"https://www.bilibili.com/video/{bvid}" if bvid else ""))
    tags = list(data.get("tags") or [])
    user_tags = list(data.get("user_tags") or [])
    summary = str(data.get("description") or "")[:280]
    return {
        "item_id": f"bilibili:{bvid}" if bvid else f"bilibili:{title}",
        "channel": "bilibili",
        "media_type": "video",
        "title": title,
        "url": url,
        "summary": summary,
        "source": str(data.get("source") or "bilibili"),
        "tags": tags,
        "match_score": float(match_score or data.get("score") or 0.0),
        "matched_terms": list(reasons or []),
        "extra": {
            "bvid": bvid,
            "aid": data.get("aid"),
            "owner_name": data.get("owner_name") or "",
            "owner_mid": data.get("owner_mid"),
            "duration": data.get("duration") or 0,
            "pic": data.get("pic") or "",
            "view": data.get("view") or data.get("view_count") or 0,
            "like": data.get("like") or data.get("like_count") or 0,
            "pubdate": data.get("pubdate"),
            "tname": data.get("tname") or "",
            "pipeline_status": data.get("status") or "candidate",
            "local_audio_path": data.get("local_audio_path") or "",
            "transcript_path": data.get("transcript_path") or "",
            "note_path": data.get("note_path") or "",
            "user_tags": user_tags,
            "raw": data,
        },
    }
