from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List, Optional

from .models import TopicProfile
from .source_packs import DEFAULT_SOURCE_PACK_ID
from .text_utils import stable_id


from server.app.extend_util.source_hub.paths import project_root

ROOT_DIR = project_root()
DEFAULT_PROFILE_DIR = ROOT_DIR / "data" / "topic_news" / "profiles"


DEFAULT_AI_PROFILE = TopicProfile(
    profile_id="ai-industry-daily",
    name="大模型前沿",
    description="跟踪基础模型、产品发布、开源研发与产业监管的近期动态。",
    watch_directions=[
        {
            "direction_id": "models-products",
            "name": "模型与产品",
            "target_topics": ["AI 大模型", "基础模型", "多模态模型", "AI 产品发布"],
            "keywords": ["model release", "foundation model", "multimodal model"],
            "enabled": True,
        },
        {
            "direction_id": "research-open-source",
            "name": "研发与开源",
            "target_topics": ["大模型研发", "开源大模型", "模型推理", "Agent 工具链"],
            "keywords": ["open source LLM", "inference", "AI agent"],
            "enabled": True,
        },
        {
            "direction_id": "industry-governance",
            "name": "产业与监管",
            "target_topics": ["AI 监管", "AI 投融资", "算力产业", "人工智能政策"],
            "keywords": ["AI regulation", "AI funding", "AI policy"],
            "enabled": True,
        },
    ],
    target_topics=["AI 大模型", "基础模型", "多模态模型", "AI 产品发布", "开源大模型", "AI 监管"],
    keywords=[
        "OpenAI",
        "Anthropic",
        "Google DeepMind",
        "Google AI",
        "Meta AI",
        "Apple AI",
        "Microsoft AI",
        "NVIDIA AI",
        "large language model",
    ],
    excluded_terms=["具身智能", "机器人", "物理AI", "智能眼镜", "VR头显"],
    entities=[
        {"name": "OpenAI", "type": "organization"},
        {"name": "Anthropic", "type": "organization"},
        {"name": "Apple", "type": "organization"},
        {"name": "Google", "type": "organization"},
        {"name": "Google DeepMind", "type": "organization", "aliases": ["DeepMind"]},
        {"name": "Meta", "type": "organization", "aliases": ["Meta AI"]},
        {"name": "Microsoft", "type": "organization", "aliases": ["Microsoft AI"]},
        {"name": "NVIDIA", "type": "organization", "aliases": ["英伟达"]},
        {"name": "Siri", "type": "product"},
        {"name": "ChatGPT", "type": "product"},
        {"name": "GPT", "type": "model"},
        {"name": "Claude", "type": "model"},
        {"name": "Gemini", "type": "model"},
        {"name": "Llama", "type": "model"},
    ],
    alias_map={
        "DeepMind": "Google DeepMind",
        "英伟达": "NVIDIA",
        "Claude 4": "Claude",
        "Meta AI": "Meta",
        "Microsoft AI": "Microsoft",
        "Google AI": "Google",
    },
    languages=["zh-CN", "en"],
    source_policy={
        # First-party global AI + tested China AI feeds; region_balance aims ~50/50.
        "enabled_source_packs": [DEFAULT_SOURCE_PACK_ID, "cn-ai-tech"],
        "min_relevance": 0.10,
        "region_balance": True,
        "domestic_ratio": 0.5,
        "google_news_locales": ["zh-CN", "en"],
        "auto_parse_kb": True,
        "content_fetch_enabled": True,
        "content_fetch_max_articles": 12,
        "content_fetch_min_text_chars": 400,
        "content_fetch_excerpt_chars": 2200,
        "model_report_enabled": False,
    },
    connector_policy={
        "rss": True,
        "rsshub": True,
        "google_news_rss": True,
        "gdelt": False,
        "newsapi": False,
        "brave": False,
        "searxng_fallback": True,
        "browser_fallback": False,
    },
    freshness_hours=72,
    max_items=80,
    report_time="09:00",
    kb_export_enabled=True,
    auto_parse_kb=True,
    graph_sync_enabled=False,
)


class TopicProfileStore:
    def __init__(self, profile_dir: str | Path | None = None) -> None:
        self.profile_dir = Path(profile_dir) if profile_dir is not None else DEFAULT_PROFILE_DIR

    def ensure_defaults(self) -> TopicProfile:
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        existing = self.get_profile(DEFAULT_AI_PROFILE.profile_id)
        if existing is not None:
            merged, changed = merge_default_profile(existing, DEFAULT_AI_PROFILE)
            if changed:
                return self.save_profile(merged)
            return existing
        return self.save_profile(DEFAULT_AI_PROFILE)

    def list_profiles(self) -> List[TopicProfile]:
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        profiles: List[TopicProfile] = []
        for path in sorted(self.profile_dir.glob("*.json")):
            loaded = self._read_profile(path)
            if loaded is not None:
                profiles.append(loaded)
        return sorted(profiles, key=lambda item: item.profile_id)

    def get_profile(self, profile_id: str) -> Optional[TopicProfile]:
        safe_id = normalize_profile_id(profile_id)
        if not safe_id:
            return None
        return self._read_profile(self._path_for(safe_id))

    def save_profile(self, profile: TopicProfile | Dict) -> TopicProfile:
        item = profile if isinstance(profile, TopicProfile) else TopicProfile.from_dict(profile)
        profile_id = normalize_profile_id(item.profile_id) or normalize_profile_id(item.name)
        if not profile_id:
            profile_id = stable_id("profile", item.name or "topic-news")
        item.profile_id = profile_id
        if not item.name:
            item.name = profile_id

        self.profile_dir.mkdir(parents=True, exist_ok=True)
        path = self._path_for(item.profile_id)
        tmp_path = path.with_suffix(".json.tmp")
        tmp_path.write_text(json.dumps(item.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        tmp_path.replace(path)
        return item

    def delete_profile(self, profile_id: str) -> bool:
        safe_id = normalize_profile_id(profile_id)
        if not safe_id:
            return False
        path = self._path_for(safe_id)
        if not path.exists():
            return False
        path.unlink()
        return True

    def _path_for(self, profile_id: str) -> Path:
        return self.profile_dir / f"{normalize_profile_id(profile_id)}.json"

    @staticmethod
    def _read_profile(path: Path) -> Optional[TopicProfile]:
        if not path.exists() or not path.is_file():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            return TopicProfile.from_dict(payload)
        except Exception:
            return None


def normalize_profile_id(value: str) -> str:
    raw = str(value or "").strip().lower()
    if not raw:
        return ""
    raw = re.sub(r"\s+", "-", raw)
    raw = re.sub(r"[^a-z0-9_.-]+", "-", raw)
    raw = re.sub(r"-{2,}", "-", raw).strip("-._")
    return raw[:80]


def merge_default_profile(profile: TopicProfile, default: TopicProfile = DEFAULT_AI_PROFILE) -> tuple[TopicProfile, bool]:
    if profile.profile_id != default.profile_id:
        return profile, False

    changed = False
    merged = TopicProfile.from_dict(profile.to_dict())
    for attr in ("description", "report_time"):
        if not getattr(merged, attr):
            setattr(merged, attr, getattr(default, attr))
            changed = True
    for attr in ("auto_parse_kb",):
        if attr not in profile.to_dict():
            setattr(merged, attr, getattr(default, attr))
            changed = True
    for attr in ("target_topics", "keywords", "languages"):
        if not getattr(merged, attr):
            setattr(merged, attr, list(getattr(default, attr)))
            changed = True
        else:
            next_values, list_changed = _merge_missing_list_items(list(getattr(merged, attr) or []), list(getattr(default, attr) or []))
            if list_changed:
                setattr(merged, attr, next_values)
                changed = True
    if not merged.entities:
        merged.entities = list(default.entities)
        changed = True
    else:
        next_entities, entities_changed = _merge_missing_entities(list(merged.entities or []), list(default.entities or []))
        if entities_changed:
            merged.entities = next_entities
            changed = True
    for attr in ("alias_map", "source_policy", "connector_policy"):
        current = dict(getattr(merged, attr) or {})
        defaults = dict(getattr(default, attr) or {})
        if attr == "source_policy":
            next_value, attr_changed = _merge_source_policy(current, defaults)
        else:
            next_value, attr_changed = _merge_missing_dict_keys(current, defaults)
        if attr_changed:
            setattr(merged, attr, next_value)
            changed = True
    return merged, changed


def _merge_source_policy(current: Dict, defaults: Dict) -> tuple[Dict, bool]:
    merged = dict(current or {})
    changed = False
    if _looks_like_legacy_ai_source_policy(merged):
        try:
            current_min_relevance = float(merged.get("min_relevance"))
        except Exception:
            current_min_relevance = None
        try:
            default_min_relevance = float(defaults.get("min_relevance"))
        except Exception:
            default_min_relevance = None
        if current_min_relevance == 0.08 and default_min_relevance is not None and default_min_relevance != current_min_relevance:
            merged["min_relevance"] = default_min_relevance
            changed = True
    if (
        not merged.get("enabled_source_packs")
        and _looks_like_legacy_ai_source_policy(merged)
        and defaults.get("enabled_source_packs")
    ):
        merged["enabled_source_packs"] = list(defaults.get("enabled_source_packs") or [])
        changed = True
    # Ensure default packs like cn-ai-tech are appended for AI industry profiles.
    default_packs = [str(x).strip() for x in (defaults.get("enabled_source_packs") or []) if str(x).strip()]
    current_packs = [str(x).strip() for x in (merged.get("enabled_source_packs") or []) if str(x).strip()]
    if default_packs and current_packs:
        pack_seen = {p.lower() for p in current_packs}
        for pack in default_packs:
            if pack.lower() not in pack_seen:
                current_packs.append(pack)
                pack_seen.add(pack.lower())
                changed = True
        if changed:
            merged["enabled_source_packs"] = current_packs
    for key, value in defaults.items():
        if key not in merged or merged.get(key) in ({}, [], "", None):
            merged[key] = value
            changed = True
            continue
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            nested, nested_changed = _merge_missing_dict_keys(dict(merged[key]), value)
            if nested_changed:
                merged[key] = nested
                changed = True
    return merged, changed


def _looks_like_legacy_ai_source_policy(source_policy: Dict) -> bool:
    feed_urls = source_policy.get("feed_urls")
    google_news_queries = source_policy.get("google_news_queries")
    trusted_domains = source_policy.get("trusted_domains")
    if not any(isinstance(value, list) and value for value in (feed_urls, google_news_queries, trusted_domains)):
        return True
    text = "\n".join(str(item) for item in (feed_urls or []) + (google_news_queries or []) + (trusted_domains or []))
    lowered = text.lower()
    return any(marker in lowered for marker in ("openai", "anthropic", "deepmind", "large language model", "venturebeat.com"))


def _merge_missing_dict_keys(current: Dict, defaults: Dict) -> tuple[Dict, bool]:
    merged = dict(current or {})
    changed = False
    for key, value in defaults.items():
        if key not in merged or merged.get(key) in ({}, [], "", None):
            merged[key] = value
            changed = True
    return merged, changed


def _merge_missing_list_items(current: List, defaults: List) -> tuple[List, bool]:
    merged = list(current or [])
    seen = {str(item or "").strip().lower() for item in merged if str(item or "").strip()}
    changed = False
    for item in defaults or []:
        text = str(item or "").strip()
        if not text:
            continue
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        merged.append(item)
        changed = True
    return merged, changed


def _merge_missing_entities(current: List, defaults: List) -> tuple[List, bool]:
    merged = list(current or [])
    seen = set()
    for item in merged:
        if isinstance(item, dict):
            name = str(item.get("name") or item.get("canonical_name") or "").strip()
        else:
            name = str(item or "").strip()
        if name:
            seen.add(name.lower())

    changed = False
    for item in defaults or []:
        if isinstance(item, dict):
            name = str(item.get("name") or item.get("canonical_name") or "").strip()
        else:
            name = str(item or "").strip()
        if not name:
            continue
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        merged.append(item)
        changed = True
    return merged, changed


topic_profile_store = TopicProfileStore()
