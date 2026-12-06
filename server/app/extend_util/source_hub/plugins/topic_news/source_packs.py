from __future__ import annotations

from typing import Any, Dict, List


DEFAULT_SOURCE_PACK_ID = "ai-primary"


SOURCE_PACKS: Dict[str, Dict[str, Any]] = {
    "ai-primary": {
        "name": "AI 一手发布",
        "description": "模型、研究和开发者生态的一手发布；作为大模型专题的高可信主源。",
        "region": "international",
        "feed_urls": [
            "https://openai.com/news/rss.xml",
            "https://deepmind.google/blog/feed/basic/",
            "https://huggingface.co/blog/feed.xml",
            "https://developer.nvidia.com/blog/feed/",
        ],
        "google_news_queries": [
            '(OpenAI OR Anthropic OR "Google DeepMind" OR "Hugging Face" OR NVIDIA)',
        ],
        "google_news_max_queries": 2,
        "google_news_language": "en",
        "trusted_domains": [
            "openai.com", "anthropic.com", "deepmind.google", "huggingface.co", "nvidia.com",
        ],
        "tier_map": {
            "openai.com": 1,
            "anthropic.com": 1,
            "deepmind.google": 1,
            "huggingface.co": 1,
            "nvidia.com": 1,
        },
    },
    "ai-industry": {
        "name": "AI Industry (Global)",
        "description": "Global AI industry, models, products, policy, funding, and research signals.",
        "region": "international",
        "feed_urls": [
            "https://venturebeat.com/category/ai/feed/",
            "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml",
            "https://www.technologyreview.com/topic/artificial-intelligence/feed",
            "https://export.arxiv.org/rss/cs.AI",
            "https://techcrunch.com/tag/artificial-intelligence/feed/",
            "https://openai.com/news/rss.xml",
        ],
        "google_news_queries": [
            '(OpenAI OR Anthropic OR "Google DeepMind" OR ChatGPT OR "large language model")',
            '("AI regulation" OR "artificial intelligence regulation" OR "AI Act")',
            '("AI funding" OR "AI startup" OR "AI product launch")',
        ],
        "google_news_max_queries": 6,
        "google_news_language": "en",
        "trusted_domains": [
            "techcrunch.com",
            "theverge.com",
            "venturebeat.com",
            "technologyreview.com",
            "reuters.com",
        ],
        "tier_map": {
            "openai.com": 1,
            "anthropic.com": 1,
            "deepmind.google": 1,
            "technologyreview.com": 1,
            "reuters.com": 1,
            "theverge.com": 2,
            "techcrunch.com": 2,
            "venturebeat.com": 2,
            "arxiv.org": 2,
        },
    },
    "cn-ai-tech": {
        "name": "中国 AI / 科技",
        "description": "国内 AI 与科技媒体 RSS + 中文 Google News，与全球 AI 包对半补充。",
        "region": "domestic",
        "feed_urls": [
            # Prefer AI/tech-depth outlets; general tech lives in cn-general.
            "https://www.qbitai.com/feed",
            "https://www.leiphone.com/feed",
            "https://www.infoq.cn/feed",
        ],
        "google_news_queries": [
            '(人工智能 OR 大模型 OR ChatGPT OR 通义 OR 文心 OR 豆包 OR 智谱 OR 月之暗面 OR 深度求索 OR DeepSeek)',
            '(AI 监管 OR 生成式人工智能 OR 人工智能法 OR 算法备案)',
            '(AI 融资 OR AI 创业 OR 大模型 发布 OR 国产大模型)',
            '(OpenAI OR Anthropic OR 英伟达 OR 华为 AI OR 百度 AI OR 阿里 AI OR 腾讯 AI)',
        ],
        "google_news_max_queries": 6,
        "google_news_language": "zh-CN",
        "trusted_domains": [
            "qbitai.com",
            "leiphone.com",
            "infoq.cn",
            "ithome.com",
        ],
        "tier_map": {
            "qbitai.com": 2,
            "leiphone.com": 2,
            "infoq.cn": 2,
            "ithome.com": 2,
            "sspai.com": 3,
            "cnbeta.com.tw": 3,
            "36kr.com": 2,
            "thepaper.cn": 2,
            "people.com.cn": 1,
            "xinhuanet.com": 1,
        },
    },
    "cn-general": {
        "name": "中国综合资讯",
        "description": "国内综合/科技资讯补充源（偏中文阅读面）。",
        "region": "domestic",
        "feed_urls": [
            "https://www.ithome.com/rss/",
            "https://www.solidot.org/index.rss",
            "https://www.cnbeta.com.tw/backend.php",
            "https://sspai.com/feed",
        ],
        "google_news_queries": [
            '(科技 OR 互联网 OR 半导体 OR 新能源)',
            'site:thepaper.cn OR site:cls.cn OR site:yicai.com',
        ],
        "google_news_max_queries": 4,
        "google_news_language": "zh-CN",
        "trusted_domains": ["ithome.com", "solidot.org", "thepaper.cn", "cls.cn", "yicai.com"],
        "tier_map": {
            "ithome.com": 2,
            "solidot.org": 2,
            "thepaper.cn": 2,
            "cls.cn": 2,
            "yicai.com": 2,
        },
    },
    "tech-general": {
        "name": "General Technology",
        "description": "General technology, startups, software, platforms, and developer ecosystem.",
        "feed_urls": [
            "https://techcrunch.com/feed/",
            "https://www.theverge.com/rss/index.xml",
            "https://feeds.arstechnica.com/arstechnica/technology-lab",
            "https://hnrss.org/frontpage",
        ],
        "google_news_queries": [
            '(technology OR startup OR software OR cloud OR cybersecurity)',
        ],
        "google_news_language": "en",
        "trusted_domains": ["techcrunch.com", "theverge.com", "arstechnica.com"],
        "tier_map": {
            "techcrunch.com": 2,
            "theverge.com": 2,
            "arstechnica.com": 2,
            "hnrss.org": 3,
        },
    },
    "robotics-primary": {
        "name": "机器人 / 具身智能",
        "description": "机器人部署、自动化、硬件与具身技术的垂直专业来源。",
        "region": "international",
        "feed_urls": [
            "https://www.therobotreport.com/feed/",
            "https://spectrum.ieee.org/feeds/topic/robotics.rss",
            "https://roboticsandautomationnews.com/feed/",
        ],
        "google_news_queries": [
            '(humanoid robot OR embodied AI OR "vision language action" OR robotics)',
        ],
        "google_news_max_queries": 2,
        "google_news_language": "en",
        "trusted_domains": ["therobotreport.com", "spectrum.ieee.org", "roboticsandautomationnews.com"],
        "tier_map": {
            "spectrum.ieee.org": 1,
            "therobotreport.com": 2,
            "roboticsandautomationnews.com": 2,
        },
    },
    "world-general": {
        "name": "World General",
        "description": "Broad international news from mainstream global sources.",
        "feed_urls": [
            "https://feeds.bbci.co.uk/news/world/rss.xml",
            "https://www.theguardian.com/world/rss",
            "https://feeds.npr.org/1001/rss.xml",
        ],
        "google_news_queries": [
            'site:reuters.com world news',
            'site:apnews.com world news',
        ],
        "google_news_language": "en",
        "trusted_domains": ["reuters.com", "apnews.com", "bbc.co.uk", "theguardian.com"],
        "tier_map": {
            "reuters.com": 1,
            "apnews.com": 1,
            "bbc.co.uk": 1,
            "theguardian.com": 2,
            "npr.org": 2,
        },
    },
    "world-institutions": {
        "name": "国际机构与公共事务",
        "description": "联合国等机构的一手公共事务信号，用于补强全球局势的可核验性。",
        "region": "international",
        "feed_urls": [
            "https://news.un.org/feed/subscribe/en/news/all/rss.xml",
        ],
        "trusted_domains": ["un.org", "imf.org", "iea.org", "wto.org"],
        "tier_map": {"un.org": 1, "imf.org": 1, "iea.org": 1, "wto.org": 1},
    },
    "finance-markets": {
        "name": "Finance Markets",
        "description": "Markets, finance, companies, macro data, and public filings.",
        "feed_urls": [
            "https://www.cnbc.com/id/100003114/device/rss/rss.html",
            "https://finance.yahoo.com/news/rssindex",
            "https://www.sec.gov/news/pressreleases.rss",
        ],
        "google_news_queries": [
            '("stock market" OR earnings OR inflation OR IPO OR "central bank")',
            'site:reuters.com business markets',
        ],
        "google_news_language": "en",
        "trusted_domains": ["reuters.com", "cnbc.com", "sec.gov", "finance.yahoo.com"],
        "tier_map": {
            "reuters.com": 1,
            "sec.gov": 1,
            "cnbc.com": 2,
            "finance.yahoo.com": 3,
        },
    },
}


LIST_FIELDS = {
    "feed_urls",
    "rsshub_feed_urls",
    "google_news_queries",
    "google_news_queries_en",
    "google_news_queries_zh",
    "keywords_en",
    "keywords_zh",
    "trusted_domains",
}
DICT_FIELDS = {"tier_map"}
SCALAR_FIELDS = {
    "google_news_language",
    "google_news_max_queries",
    "min_relevance",
    "region",
    "region_balance",
    "domestic_ratio",
    "cn_ratio",
    "topic_zh",
    "topic_en",
}
STRUCTURAL_FIELDS = {"enabled_source_packs", "source_packs", "custom_source_packs", "source_pack_definitions"}


def all_known_packs(source_policy: Dict[str, Any] | None = None) -> Dict[str, Dict[str, Any]]:
    """Builtin + library + request custom packs (custom overrides library overrides builtin)."""
    from .pack_store import library_packs_map

    packs: Dict[str, Dict[str, Any]] = {key: dict(value) for key, value in SOURCE_PACKS.items()}
    for key, value in library_packs_map().items():
        packs[key] = dict(value)
    custom = _custom_packs(dict(source_policy or {}))
    for key, value in custom.items():
        packs[key] = dict(value)
    return packs


def resolve_source_policy(source_policy: Dict[str, Any] | None) -> Dict[str, Any]:
    raw = dict(source_policy or {})
    custom_packs = _custom_packs(raw)
    known = all_known_packs(raw)
    enabled_pack_ids = _enabled_pack_ids(raw)
    resolved: Dict[str, Any] = {"resolved_source_packs": []}

    for pack_id in enabled_pack_ids:
        pack = custom_packs.get(pack_id) or known.get(pack_id)
        if not isinstance(pack, dict):
            continue
        _merge_pack(resolved, pack, override=False)
        resolved["resolved_source_packs"].append(pack_id)

    # Collect bilingual query lanes from packs (used by Google News per-locale).
    queries_en: List[str] = list(_to_str_list(resolved.get("google_news_queries_en")))
    queries_zh: List[str] = list(_to_str_list(resolved.get("google_news_queries_zh")))
    topics_zh: List[str] = []
    topics_en: List[str] = []
    for pack_id in enabled_pack_ids:
        pack = custom_packs.get(pack_id) or known.get(pack_id) or {}
        queries_en.extend(_to_str_list(pack.get("google_news_queries_en")))
        queries_zh.extend(_to_str_list(pack.get("google_news_queries_zh")))
        if pack.get("topic_zh"):
            topics_zh.append(str(pack.get("topic_zh")))
        if pack.get("topic_en"):
            topics_en.append(str(pack.get("topic_en")))
        # Legacy single list: split by script when dedicated lanes empty later.
        if not queries_en and not queries_zh:
            for q in _to_str_list(pack.get("google_news_queries")):
                if any("\u4e00" <= ch <= "\u9fff" for ch in q):
                    queries_zh.append(q)
                else:
                    queries_en.append(q)

    if queries_en:
        resolved["google_news_queries_en"] = _dedupe(queries_en)
    if queries_zh:
        resolved["google_news_queries_zh"] = _dedupe(queries_zh)
    if topics_zh:
        resolved["topic_zh"] = topics_zh[0]
    if topics_en:
        resolved["topic_en"] = topics_en[0]
    combined = _dedupe(
        list(resolved.get("google_news_queries_en") or [])
        + list(resolved.get("google_news_queries_zh") or [])
        + _to_str_list(resolved.get("google_news_queries"))
    )
    if combined:
        resolved["google_news_queries"] = combined

    direct_values = {key: value for key, value in raw.items() if key not in STRUCTURAL_FIELDS}
    _merge_pack(resolved, direct_values, override=True)
    # Keep bilingual lanes after direct override merge.
    if direct_values.get("google_news_queries_en"):
        resolved["google_news_queries_en"] = _dedupe(_to_str_list(direct_values.get("google_news_queries_en")))
    if direct_values.get("google_news_queries_zh"):
        resolved["google_news_queries_zh"] = _dedupe(_to_str_list(direct_values.get("google_news_queries_zh")))
    if not resolved.get("google_news_queries"):
        resolved["google_news_queries"] = _dedupe(
            _to_str_list(resolved.get("google_news_queries_en"))
            + _to_str_list(resolved.get("google_news_queries_zh"))
        )
    resolved["enabled_source_packs"] = enabled_pack_ids
    if custom_packs:
        resolved["custom_source_packs"] = custom_packs
    return resolved


def available_source_packs(source_policy: Dict[str, Any] | None = None) -> List[Dict[str, Any]]:
    custom_packs = _custom_packs(dict(source_policy or {}))
    packs = all_known_packs(source_policy)
    out: List[Dict[str, Any]] = []
    for pack_id, pack in sorted(packs.items()):
        resolved = resolve_source_policy(
            {"enabled_source_packs": [pack_id], "custom_source_packs": {pack_id: pack, **custom_packs}}
        )
        out.append(
            {
                "pack_id": pack_id,
                "name": str(pack.get("name") or pack_id),
                "description": str(pack.get("description") or ""),
                "region": str(pack.get("region") or ""),
                "domain": str(pack.get("domain") or ""),
                "builtin": pack_id in SOURCE_PACKS and not pack.get("generated"),
                "generated": bool(pack.get("generated")),
                "source": str(pack.get("source") or ("builtin" if pack_id in SOURCE_PACKS else "custom")),
                "feed_count": len(resolved.get("feed_urls") or []),
                "rsshub_feed_count": len(resolved.get("rsshub_feed_urls") or []),
                "google_query_count": len(resolved.get("google_news_queries") or []),
                "trusted_domain_count": len(resolved.get("trusted_domains") or []),
            }
        )
    return out


def _merge_pack(target: Dict[str, Any], pack: Dict[str, Any], *, override: bool) -> None:
    for key, value in pack.items():
        if key in LIST_FIELDS:
            merged = list(target.get(key) or [])
            merged.extend(_to_str_list(value))
            target[key] = _dedupe(merged)
        elif key in DICT_FIELDS:
            current = dict(target.get(key) or {})
            incoming = dict(value or {}) if isinstance(value, dict) else {}
            target[key] = {**current, **incoming} if override else {**incoming, **current}
        elif key in SCALAR_FIELDS:
            if override or key not in target or target.get(key) in ("", None):
                target[key] = value
        elif key not in {"name", "description"}:
            if override or key not in target:
                target[key] = value


def _enabled_pack_ids(source_policy: Dict[str, Any]) -> List[str]:
    raw = source_policy.get("enabled_source_packs")
    if raw is None:
        raw = source_policy.get("source_packs")
    return _dedupe(_to_str_list(raw))


def _custom_packs(source_policy: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    raw = source_policy.get("custom_source_packs")
    if raw is None:
        raw = source_policy.get("source_pack_definitions")
    if not isinstance(raw, dict):
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    for pack_id, pack in raw.items():
        if isinstance(pack, dict):
            key = str(pack_id or "").strip()
            if key:
                out[key] = dict(pack)
    return out


def _to_str_list(value: Any) -> List[str]:
    if value is None:
        return []
    values = value if isinstance(value, list) else [value]
    out: List[str] = []
    for item in values:
        text = str(item or "").strip()
        if text:
            out.append(text)
    return out


def _dedupe(values: List[str]) -> List[str]:
    out: List[str] = []
    seen: set[str] = set()
    for value in values:
        key = value.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(value)
    return out
