from __future__ import annotations

"""
Generate topic-specific source packs and assemble them onto a profile.

Pipeline:
  topic text → domain scaffold → topic pack (queries + seed feeds)
  → optional LLM enrich → assembly (enabled packs + custom pack + region balance)
"""

import json
import re
from typing import Any, Dict, List, Optional, Tuple

from .pack_store import normalize_pack_id, save_library_pack
from .source_packs import SOURCE_PACKS, available_source_packs, resolve_source_policy
from .text_utils import normalize_space, stable_id


# Domain scaffolds: stable RSS bases (already validated in project) + dual-locale defaults.
DOMAIN_SCAFFOLDS: Dict[str, Dict[str, Any]] = {
    "ai": {
        "label": "人工智能",
        "base_packs": ["ai-industry", "cn-ai-tech"],
        "intl_feeds": [
            "https://venturebeat.com/category/ai/feed/",
            "https://techcrunch.com/tag/artificial-intelligence/feed/",
            "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml",
        ],
        "cn_feeds": [
            "https://www.qbitai.com/feed",
            "https://www.leiphone.com/feed",
            "https://www.infoq.cn/feed",
        ],
        "intl_domains": ["techcrunch.com", "theverge.com", "venturebeat.com", "reuters.com"],
        "cn_domains": ["qbitai.com", "leiphone.com", "infoq.cn", "jiqizhixin.com"],
        "en_query_seeds": [
            '(OpenAI OR Anthropic OR ChatGPT OR "large language model" OR "AI agent")',
            '("AI regulation" OR "AI funding" OR "AI product")',
        ],
        "zh_query_seeds": [
            "(人工智能 OR 大模型 OR ChatGPT OR 智能体)",
            "(AI 监管 OR 国产大模型 OR AI 融资)",
        ],
    },
    "tech": {
        "label": "科技互联网",
        "base_packs": ["tech-general", "cn-general"],
        "intl_feeds": [
            "https://techcrunch.com/feed/",
            "https://www.theverge.com/rss/index.xml",
            "https://feeds.arstechnica.com/arstechnica/technology-lab",
        ],
        "cn_feeds": [
            "https://www.ithome.com/rss/",
            "https://www.solidot.org/index.rss",
            "https://www.geekpark.net/rss",
        ],
        "intl_domains": ["techcrunch.com", "theverge.com", "arstechnica.com"],
        "cn_domains": ["ithome.com", "solidot.org", "geekpark.net", "36kr.com"],
        "en_query_seeds": ['(technology OR startup OR software OR semiconductor)'],
        "zh_query_seeds": ["(科技 OR 互联网 OR 半导体 OR 芯片)"],
    },
    "finance": {
        "label": "财经市场",
        "base_packs": ["finance-markets"],
        "intl_feeds": [
            "https://www.cnbc.com/id/100003114/device/rss/rss.html",
            "https://finance.yahoo.com/news/rssindex",
        ],
        "cn_feeds": [],
        "intl_domains": ["reuters.com", "cnbc.com", "bloomberg.com", "sec.gov"],
        "cn_domains": ["cls.cn", "yicai.com", "caixin.com", "eastmoney.com", "stcn.com"],
        "en_query_seeds": ['("stock market" OR earnings OR inflation OR IPO OR "central bank")'],
        "zh_query_seeds": ["(股市 OR 财报 OR 通胀 OR IPO OR 央行 OR 债券)"],
    },
    "world": {
        "label": "国际时政",
        "base_packs": ["world-general"],
        "intl_feeds": [
            "https://feeds.bbci.co.uk/news/world/rss.xml",
            "https://www.theguardian.com/world/rss",
            "https://feeds.npr.org/1001/rss.xml",
        ],
        "cn_feeds": [],
        "intl_domains": ["reuters.com", "apnews.com", "bbc.co.uk", "theguardian.com"],
        "cn_domains": ["thepaper.cn", "people.com.cn", "xinhuanet.com", "chinadaily.com.cn"],
        "en_query_seeds": ["(world news OR geopolitics OR diplomacy OR conflict)"],
        "zh_query_seeds": ["(国际 OR 外交 OR 地缘 OR 局势)"],
    },
    "science": {
        "label": "科学健康",
        "base_packs": ["world-general"],
        "intl_feeds": [
            "https://export.arxiv.org/rss/cs.AI",
        ],
        "cn_feeds": [
            "https://www.solidot.org/index.rss",
        ],
        "intl_domains": ["nature.com", "science.org", "nih.gov", "who.int", "arxiv.org"],
        "cn_domains": ["stdaily.com", "solidot.org", "thepaper.cn"],
        "en_query_seeds": ['(science OR research OR health OR climate OR "public health")'],
        "zh_query_seeds": ["(科学 OR 研究 OR 健康 OR 气候 OR 公共卫生)"],
    },
    "energy": {
        "label": "能源气候",
        "base_packs": ["world-general", "finance-markets"],
        "intl_feeds": [],
        "cn_feeds": [],
        "intl_domains": ["reuters.com", "bloomberg.com", "iea.org"],
        "cn_domains": ["thepaper.cn", "cls.cn", "people.com.cn"],
        "en_query_seeds": ['("renewable energy" OR climate OR oil OR "clean energy" OR EV)'],
        "zh_query_seeds": ["(新能源 OR 气候 OR 石油 OR 电动车 OR 碳中和)"],
    },
    "sports": {
        "label": "体育",
        "base_packs": ["world-general"],
        "intl_feeds": [],
        "cn_feeds": [],
        "intl_domains": ["espn.com", "bbc.co.uk", "reuters.com"],
        "cn_domains": ["qq.com", "sina.com.cn", "163.com"],
        "en_query_seeds": ["(sports OR football OR basketball OR olympics OR tournament)"],
        "zh_query_seeds": ["(体育 OR 足球 OR 篮球 OR 奥运 OR 联赛)"],
    },
    "policy": {
        "label": "政策监管",
        "base_packs": ["world-general"],
        "intl_feeds": [],
        "cn_feeds": [],
        "intl_domains": ["reuters.com", "apnews.com", "sec.gov"],
        "cn_domains": ["people.com.cn", "xinhuanet.com", "gov.cn", "thepaper.cn"],
        "en_query_seeds": ['(regulation OR policy OR legislation OR "government agency")'],
        "zh_query_seeds": ["(政策 OR 监管 OR 立法 OR 部委 OR 国务院)"],
    },
    "general": {
        "label": "综合",
        "base_packs": ["world-general", "cn-general"],
        "intl_feeds": [
            "https://feeds.bbci.co.uk/news/world/rss.xml",
            "https://www.theguardian.com/world/rss",
        ],
        "cn_feeds": [
            "https://www.ithome.com/rss/",
            "https://www.solidot.org/index.rss",
        ],
        "intl_domains": ["reuters.com", "apnews.com", "bbc.co.uk"],
        "cn_domains": ["thepaper.cn", "ithome.com", "people.com.cn"],
        "en_query_seeds": [],
        "zh_query_seeds": [],
    },
}


PACK_GENERATION_GUIDANCE = """
Generate a news source pack for topic monitoring.
Return strict JSON only with keys:
pack_id, name, description, region, topic_zh, topic_en, keywords, keywords_zh, keywords_en, entities,
google_news_queries_en, google_news_queries_zh, trusted_domains, excluded_terms.
Rules:
1. topic_zh and topic_en must be bilingual forms of the SAME monitoring intent.
2. google_news_queries_zh are for Chinese sources / Google News zh-CN only.
3. google_news_queries_en are for international sources / Google News en-US only.
4. trusted_domains are publisher hosts only (no paths). Prefer well-known outlets.
5. Do NOT invent RSS feed URLs (feeds are filled by the host scaffold).
6. Keep topic boundary clear; avoid generic terms alone like news/update/latest.
7. entities are named orgs/products/people/policies when relevant.
""".strip()


BILINGUAL_TOPIC_GUIDANCE = """
You normalize a news monitoring topic into Chinese and English search forms.
Return strict JSON only:
{
  "topic_zh": "short Chinese monitoring title",
  "topic_en": "short English monitoring title",
  "keywords_zh": ["2-8 Chinese keywords"],
  "keywords_en": ["2-8 English keywords"],
  "queries_zh": ["2-5 Chinese Google News queries"],
  "queries_en": ["2-5 English Google News queries"]
}
Rules:
1. topic_zh and topic_en MUST express the same intent.
2. queries_zh are for Chinese sources / Google News zh-CN.
3. queries_en are for international sources / Google News en-US.
4. Prefer search-ready phrases, not long sentences.
5. Keep entities/orgs in original form when useful (Fed, OpenAI, CBAM...).
""".strip()


DOMAIN_CLASSIFY_GUIDANCE = """
You classify a news monitoring topic into exactly ONE domain bucket.
Valid domains (pick one id only):
- ai: AI models, agents, ML products, AI companies/regulation
- tech: software, internet, chips/semiconductors, startups (non-AI-primary)
- finance: markets, rates, inflation, banking, IPO, macro, earnings
- energy: energy, oil/gas, renewables, climate/carbon markets, EV supply when energy-led
- science: science, health/medical research, biology, pure research
- sports: sports leagues, games, athletes, tournaments
- policy: government policy, legislation, regulation, sanctions (when not purely AI/finance)
- world: geopolitics, diplomacy, conflicts, international affairs
- general: lifestyle, local community, hobbies, or unclear/mixed topics

Return strict JSON only:
{"domain":"<id>","confidence":0.0-1.0,"reason":"one short sentence","secondary":["optional other ids"]}
Rules:
1. Choose by semantic intent of the topic, NOT by a single keyword coincidence.
2. If AI is only incidental, do not pick ai.
3. If rates/inflation/central bank/banking is central, pick finance even without the word finance.
4. If multiple fit, pick the primary monitoring intent; put others in secondary.
5. confidence < 0.45 only when truly ambiguous → prefer general.
""".strip()


VALID_DOMAINS = set(DOMAIN_SCAFFOLDS.keys())


def generate_source_pack(
    payload: Dict[str, Any] | None = None,
    *,
    persist: bool = False,
) -> Dict[str, Any]:
    """
    Build a topic source pack + assembly recipe for a profile.

    payload:
      topic / name / description / keywords / languages
      domain (optional hard override)
      use_model (default True) — LLM domain classify + pack enrich
      include_base_packs (default True)
      domestic_ratio (default 0.5)
      persist (or arg) save into library
    """
    request = dict(payload or {})
    # Primary topic for domain/id: do not fold portrait keywords into the title text.
    topic = _primary_topic(request)
    if not topic:
        return {
            "ok": False,
            "error": "topic is required",
            "pack": {},
            "assembly": {},
            "warnings": ["missing_topic"],
        }

    warnings: List[str] = []
    use_model = _to_bool(request.get("use_model"), default=True)

    # --- Stage A: while specifying the search topic, LLM classifies domain ---
    # (not during collect/run; only in generate pack / generate profile draft)
    domain_info = resolve_domain(
        topic=topic,
        description=str(request.get("description") or ""),
        keywords=_to_str_list(request.get("keywords")),
        target_topics=_to_str_list(request.get("target_topics")),
        explicit_domain=str(request.get("domain") or "").strip(),
        use_model=use_model,
    )
    domain = str(domain_info.get("domain") or "general")
    scaffold = DOMAIN_SCAFFOLDS.get(domain) or DOMAIN_SCAFFOLDS["general"]
    if domain_info.get("warning"):
        warnings.append(str(domain_info["warning"]))

    # --- Stage B: bilingual topic forms for different source locales ---
    bilingual = resolve_bilingual_topic(
        topic=topic,
        description=str(request.get("description") or ""),
        keywords=_to_str_list(request.get("keywords")),
        target_topics=_to_str_list(request.get("target_topics")),
        domain=domain,
        use_model=use_model,
        explicit_zh=str(request.get("topic_zh") or "").strip(),
        explicit_en=str(request.get("topic_en") or "").strip(),
    )
    if bilingual.get("warning"):
        warnings.append(str(bilingual["warning"]))

    keywords = _dedupe(
        _to_str_list(request.get("keywords"))
        + _to_str_list(bilingual.get("keywords_zh"))
        + _to_str_list(bilingual.get("keywords_en"))
        + _extract_terms(topic)
        + _to_str_list(request.get("target_topics"))
    )
    method = "scaffold"

    pack = _build_pack_from_scaffold(
        topic=topic,
        domain=domain,
        scaffold=scaffold,
        keywords=keywords,
        name=str(request.get("name") or "").strip(),
        description=str(request.get("description") or "").strip(),
        topic_zh=str(bilingual.get("topic_zh") or ""),
        topic_en=str(bilingual.get("topic_en") or ""),
        keywords_zh=_to_str_list(bilingual.get("keywords_zh")),
        keywords_en=_to_str_list(bilingual.get("keywords_en")),
        queries_zh=_to_str_list(bilingual.get("queries_zh")),
        queries_en=_to_str_list(bilingual.get("queries_en")),
    )

    if use_model:
        enriched, error = _enrich_with_model(request, pack, scaffold)
        if enriched:
            pack = _merge_pack(pack, enriched)
            method = "model+scaffold"
        elif error:
            warnings.append(error)

    pack = _normalize_pack(pack, topic=topic, domain=domain, scaffold=scaffold)
    pack["domain_method"] = domain_info.get("method") or ""
    pack["domain_confidence"] = domain_info.get("confidence")
    pack["domain_reason"] = domain_info.get("reason") or ""
    pack["topic_bilingual_method"] = bilingual.get("method") or ""

    assembly = assemble_source_policy(
        pack,
        domain=domain,
        include_base_packs=_to_bool(request.get("include_base_packs"), default=True),
        domestic_ratio=_bounded_float(request.get("domestic_ratio"), default=0.5, low=0.3, high=0.7),
        languages=_to_str_list(request.get("languages")) or ["zh-CN", "en"],
    )
    assembly["generated_domain_method"] = domain_info.get("method") or ""
    assembly["generated_domain_reason"] = domain_info.get("reason") or ""
    # Surface bilingual topic on profile source_policy for connectors.
    if pack.get("topic_zh"):
        assembly["topic_zh"] = pack.get("topic_zh")
    if pack.get("topic_en"):
        assembly["topic_en"] = pack.get("topic_en")
    if pack.get("google_news_queries_zh"):
        assembly["google_news_queries_zh"] = list(pack.get("google_news_queries_zh") or [])
    if pack.get("google_news_queries_en"):
        assembly["google_news_queries_en"] = list(pack.get("google_news_queries_en") or [])

    should_persist = persist or _to_bool(request.get("persist"), default=False)
    if should_persist:
        saved = save_library_pack(pack)
        pack = saved
        warnings.append("persisted_to_library")

    return {
        "ok": True,
        "method": method,
        "domain": domain,
        "domain_label": scaffold.get("label") or domain,
        "domain_method": domain_info.get("method") or "",
        "domain_confidence": domain_info.get("confidence"),
        "domain_reason": domain_info.get("reason") or "",
        "domain_secondary": list(domain_info.get("secondary") or []),
        "rule_domain_fallback": domain_info.get("rule_fallback") or "",
        "topic_zh": pack.get("topic_zh") or "",
        "topic_en": pack.get("topic_en") or "",
        "topic_bilingual_method": bilingual.get("method") or "",
        "pack": pack,
        "assembly": assembly,
        "resolved_preview": _preview_resolved(assembly),
        "available_base_packs": available_source_packs(),
        "warnings": _dedupe(warnings),
        "guidance": PACK_GENERATION_GUIDANCE,
        # Timing note for callers/UI: LLM domain+bilingual run at topic-spec time only.
        "llm_stage": "topic_specification",
    }


def assemble_source_policy(
    pack: Dict[str, Any],
    *,
    domain: str = "general",
    include_base_packs: bool = True,
    domestic_ratio: float = 0.5,
    languages: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Turn a generated pack into profile.source_policy fields."""
    scaffold = DOMAIN_SCAFFOLDS.get(domain) or DOMAIN_SCAFFOLDS["general"]
    pack_id = normalize_pack_id(str(pack.get("pack_id") or "")) or "topic-pack"
    enabled: List[str] = []
    if include_base_packs:
        for base in scaffold.get("base_packs") or []:
            if base in SOURCE_PACKS and base not in enabled:
                enabled.append(base)
    if pack_id not in enabled:
        enabled.append(pack_id)

    custom = {pack_id: {k: v for k, v in pack.items() if k not in {"builtin", "source", "feed_count"}}}
    langs = languages or ["zh-CN", "en"]
    return {
        "enabled_source_packs": enabled,
        "custom_source_packs": custom,
        "region_balance": True,
        "domestic_ratio": domestic_ratio,
        "google_news_locales": ["zh-CN", "en"] if any(str(x).lower().startswith("zh") for x in langs) else ["en"],
        "min_relevance": 0.04,
        "generated_topic_pack_id": pack_id,
        "generated_domain": domain,
    }


def resolve_domain(
    *,
    topic: str,
    description: str = "",
    keywords: Optional[List[str]] = None,
    target_topics: Optional[List[str]] = None,
    explicit_domain: str = "",
    use_model: bool = True,
) -> Dict[str, Any]:
    """
    Choose scaffold domain.

    Priority:
      1) explicit domain override
      2) LLM semantic classify (default)
      3) keyword rule fallback
    """
    explicit = str(explicit_domain or "").strip().lower()
    if explicit in VALID_DOMAINS:
        return {
            "domain": explicit,
            "method": "explicit",
            "confidence": 1.0,
            "reason": "caller forced domain",
            "secondary": [],
            "rule_fallback": detect_domain_rules(topic),
        }

    rule_domain = detect_domain_rules(
        " ".join(
            [
                topic,
                description or "",
                " ".join(keywords or []),
                " ".join(target_topics or []),
            ]
        )
    )

    if use_model:
        classified, error = _classify_domain_with_model(
            topic=topic,
            description=description,
            keywords=list(keywords or []),
            target_topics=list(target_topics or []),
            rule_hint=rule_domain,
        )
        if classified and classified.get("domain") in VALID_DOMAINS:
            return {
                "domain": classified["domain"],
                "method": "llm",
                "confidence": float(classified.get("confidence") or 0.0),
                "reason": str(classified.get("reason") or ""),
                "secondary": [
                    d for d in _to_str_list(classified.get("secondary")) if d in VALID_DOMAINS and d != classified["domain"]
                ][:3],
                "rule_fallback": rule_domain,
            }
        return {
            "domain": rule_domain,
            "method": "rules_fallback",
            "confidence": 0.35,
            "reason": "llm domain classify unavailable; used keyword rules",
            "secondary": [],
            "rule_fallback": rule_domain,
            "warning": error or "llm_domain_unavailable",
        }

    return {
        "domain": rule_domain,
        "method": "rules",
        "confidence": 0.4,
        "reason": "use_model=false; keyword rules only",
        "secondary": [],
        "rule_fallback": rule_domain,
    }


def detect_domain(topic_text: str) -> str:
    """Backward-compatible alias → rule fallback only."""
    return detect_domain_rules(topic_text)


def detect_domain_rules(topic_text: str) -> str:
    """
    Lightweight keyword fallback. Unreliable for edge cases — prefer resolve_domain(use_model=True).
    """
    text = str(topic_text or "").lower()
    rules = [
        ("ai", ("ai", "artificial intelligence", "llm", "gpt", "openai", "大模型", "人工智能", "智能体", "agent")),
        ("finance", (
            "finance", "market", "stock", "ipo", "macro", "inflation", "interest rate",
            "central bank", "earnings", "bond", "金融", "股市", "财报", "投融资", "债券", "通胀", "利率", "央行",
        )),
        ("energy", (
            "energy", "climate", "oil", "renewable", "carbon", "cbam", "ev",
            "能源", "气候", "碳中和", "新能源", "石油", "碳边境", "电动车",
        )),
        ("science", ("science", "health", "medical", "research", "科学", "健康", "医疗", "研究", "生物")),
        ("sports", ("sport", "football", "soccer", "nba", "olympic", "basketball", "体育", "足球", "篮球", "奥运")),
        ("policy", (
            "policy", "regulation", "legislation", "government", "sanctions",
            "政策", "监管", "立法", "部委", "制裁", "法案",
        )),
        ("world", ("world", "global", "geopolitic", "diplomacy", "war", "国际", "外交", "地缘", "冲突")),
        ("tech", (
            "tech", "software", "startup", "semiconductor", "chip", "foundry", "packaging",
            "互联网", "科技", "芯片", "半导体", "先进封装", "供应链",
        )),
    ]
    for domain, markers in rules:
        if any(marker in text for marker in markers):
            return domain
    return "general"


def _classify_domain_with_model(
    *,
    topic: str,
    description: str = "",
    keywords: Optional[List[str]] = None,
    target_topics: Optional[List[str]] = None,
    rule_hint: str = "",
) -> Tuple[Dict[str, Any], str]:
    try:
        from server.app.core_tool.core.chat_llm import Chat_llm_raw
    except Exception as exc:
        return {}, f"llm_unavailable:{exc}"

    message = json.dumps(
        {
            "topic": topic,
            "description": description,
            "keywords": list(keywords or [])[:20],
            "target_topics": list(target_topics or [])[:12],
            "rule_hint": rule_hint or None,
            "valid_domains": sorted(VALID_DOMAINS),
            "domain_labels": {key: str(val.get("label") or key) for key, val in DOMAIN_SCAFFOLDS.items()},
        },
        ensure_ascii=False,
        indent=2,
    )
    prompt = DOMAIN_CLASSIFY_GUIDANCE + "\nOnly return the JSON object. No markdown fences."
    try:
        response = str(Chat_llm_raw(message=message, prompt=prompt, flag=0) or "").strip()
    except Exception as exc:
        return {}, f"llm_failed:{exc}"
    if not response:
        return {}, "llm_empty_response"
    parsed = _parse_json(response)
    if not parsed:
        return {}, "llm_invalid_json"

    domain = str(parsed.get("domain") or parsed.get("domain_id") or "").strip().lower()
    if domain not in VALID_DOMAINS:
        # tolerate labels like "Finance" / "财经市场"
        for key, scaffold in DOMAIN_SCAFFOLDS.items():
            label = str(scaffold.get("label") or "").lower()
            if domain == label or domain in label or label in domain:
                domain = key
                break
    if domain not in VALID_DOMAINS:
        return {}, f"llm_invalid_domain:{domain}"

    try:
        confidence = float(parsed.get("confidence"))
    except Exception:
        confidence = 0.6
    confidence = max(0.0, min(1.0, confidence))
    # Very low confidence → treat as general unless rule_hint agrees strongly-ish
    if confidence < 0.45 and domain != "general" and rule_hint == "general":
        domain = "general"

    return {
        "domain": domain,
        "confidence": confidence,
        "reason": str(parsed.get("reason") or parsed.get("explanation") or "").strip(),
        "secondary": _to_str_list(parsed.get("secondary") or parsed.get("alternatives")),
    }, ""


def resolve_bilingual_topic(
    *,
    topic: str,
    description: str = "",
    keywords: Optional[List[str]] = None,
    target_topics: Optional[List[str]] = None,
    domain: str = "general",
    use_model: bool = True,
    explicit_zh: str = "",
    explicit_en: str = "",
) -> Dict[str, Any]:
    """
    Produce topic_zh / topic_en (+ query lanes) during topic specification.
    Used later by domestic vs international sources.
    """
    if explicit_zh or explicit_en:
        zh = explicit_zh or topic
        en = explicit_en or topic
        return {
            "topic_zh": zh,
            "topic_en": en,
            "keywords_zh": _extract_terms(zh)[:8],
            "keywords_en": _extract_terms(en)[:8],
            "queries_zh": _topic_queries(zh, _extract_terms(zh), [], lang="zh")[:5],
            "queries_en": _topic_queries(en, _extract_terms(en), [], lang="en")[:5],
            "method": "explicit",
        }

    rule = _bilingual_topic_rules(topic, keywords=list(keywords or []), domain=domain)
    if not use_model:
        rule["method"] = "rules"
        return rule

    llm, error = _bilingual_topic_with_model(
        topic=topic,
        description=description,
        keywords=list(keywords or []),
        target_topics=list(target_topics or []),
        domain=domain,
        rule_hint=rule,
    )
    if llm and (llm.get("topic_zh") or llm.get("topic_en")):
        # Fill missing side from rules.
        if not llm.get("topic_zh"):
            llm["topic_zh"] = rule.get("topic_zh")
        if not llm.get("topic_en"):
            llm["topic_en"] = rule.get("topic_en")
        if not llm.get("queries_zh"):
            llm["queries_zh"] = rule.get("queries_zh")
        if not llm.get("queries_en"):
            llm["queries_en"] = rule.get("queries_en")
        # Repair: if topic_en still Chinese but EN queries exist, derive short EN title.
        en_title = str(llm.get("topic_en") or "")
        if en_title and any("\u4e00" <= ch <= "\u9fff" for ch in en_title):
            for q in _to_str_list(llm.get("queries_en")):
                if q and not any("\u4e00" <= ch <= "\u9fff" for ch in q):
                    llm["topic_en"] = q.split(" when:")[0].strip()[:80]
                    break
            if any("\u4e00" <= ch <= "\u9fff" for ch in str(llm.get("topic_en") or "")):
                llm["topic_en"] = rule.get("topic_en") or llm.get("topic_en")
        zh_title = str(llm.get("topic_zh") or "")
        if zh_title and not any("\u4e00" <= ch <= "\u9fff" for ch in zh_title):
            for q in _to_str_list(llm.get("queries_zh")):
                if q and any("\u4e00" <= ch <= "\u9fff" for ch in q):
                    llm["topic_zh"] = q.split(" when:")[0].strip()[:80]
                    break
        llm["method"] = "llm"
        return llm

    rule["method"] = "rules_fallback"
    rule["warning"] = error or "llm_bilingual_unavailable"
    return rule


def _bilingual_topic_rules(
    topic: str,
    *,
    keywords: Optional[List[str]] = None,
    domain: str = "general",
) -> Dict[str, Any]:
    text = normalize_space(topic)
    has_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in text)
    has_latin = any("a" <= ch.lower() <= "z" for ch in text)
    terms = _dedupe(list(keywords or []) + _extract_terms(text))
    en_terms = [t for t in terms if not any("\u4e00" <= c <= "\u9fff" for c in t)]
    zh_terms = [t for t in terms if any("\u4e00" <= c <= "\u9fff" for c in t)]

    if has_cjk and not has_latin:
        topic_zh = text
        # Keep domain English label + any latin keywords as weak EN form.
        label = str((DOMAIN_SCAFFOLDS.get(domain) or {}).get("label") or domain)
        topic_en = " ".join(en_terms[:6]) or f"{domain} news" if domain != "general" else text
        # Prefer a readable english-ish phrase if we only have domain id.
        if topic_en == domain or topic_en.endswith(" news") and not en_terms:
            topic_en = {
                "ai": "artificial intelligence",
                "tech": "technology industry",
                "finance": "financial markets and monetary policy",
                "energy": "energy and climate",
                "science": "science and health research",
                "sports": "sports",
                "policy": "public policy and regulation",
                "world": "international affairs",
                "general": text,
            }.get(domain, text)
    elif has_latin and not has_cjk:
        topic_en = text
        topic_zh = " ".join(zh_terms[:6]) or text  # may stay English until LLM fills
    else:
        # Mixed: keep full as both seeds; split terms by script.
        topic_zh = " ".join(zh_terms) if zh_terms else text
        topic_en = " ".join(en_terms) if en_terms else text

    scaffold = DOMAIN_SCAFFOLDS.get(domain) or DOMAIN_SCAFFOLDS["general"]
    queries_zh = _topic_queries(topic_zh, zh_terms or terms, scaffold.get("zh_query_seeds") or [], lang="zh")
    queries_en = _topic_queries(topic_en, en_terms or terms, scaffold.get("en_query_seeds") or [], lang="en")
    return {
        "topic_zh": topic_zh,
        "topic_en": topic_en,
        "keywords_zh": (zh_terms or terms)[:8],
        "keywords_en": (en_terms or terms)[:8],
        "queries_zh": queries_zh[:5],
        "queries_en": queries_en[:5],
    }


def _bilingual_topic_with_model(
    *,
    topic: str,
    description: str = "",
    keywords: Optional[List[str]] = None,
    target_topics: Optional[List[str]] = None,
    domain: str = "general",
    rule_hint: Optional[Dict[str, Any]] = None,
) -> Tuple[Dict[str, Any], str]:
    try:
        from server.app.core_tool.core.chat_llm import Chat_llm_raw
    except Exception as exc:
        return {}, f"llm_unavailable:{exc}"

    message = json.dumps(
        {
            "topic": topic,
            "description": description,
            "keywords": list(keywords or [])[:16],
            "target_topics": list(target_topics or [])[:8],
            "domain": domain,
            "rule_hint": rule_hint or {},
        },
        ensure_ascii=False,
        indent=2,
    )
    prompt = BILINGUAL_TOPIC_GUIDANCE + "\nOnly return JSON. No markdown."
    try:
        response = str(Chat_llm_raw(message=message, prompt=prompt, flag=0) or "").strip()
    except Exception as exc:
        return {}, f"llm_failed:{exc}"
    if not response:
        return {}, "llm_empty_response"
    parsed = _parse_json(response)
    if not parsed:
        return {}, "llm_invalid_json"
    return {
        "topic_zh": normalize_space(parsed.get("topic_zh") or parsed.get("zh") or ""),
        "topic_en": normalize_space(parsed.get("topic_en") or parsed.get("en") or ""),
        "keywords_zh": _to_str_list(parsed.get("keywords_zh"))[:10],
        "keywords_en": _to_str_list(parsed.get("keywords_en"))[:10],
        "queries_zh": _to_str_list(parsed.get("queries_zh") or parsed.get("google_news_queries_zh"))[:6],
        "queries_en": _to_str_list(parsed.get("queries_en") or parsed.get("google_news_queries_en"))[:6],
    }, ""


def _build_pack_from_scaffold(
    *,
    topic: str,
    domain: str,
    scaffold: Dict[str, Any],
    keywords: List[str],
    name: str = "",
    description: str = "",
    topic_zh: str = "",
    topic_en: str = "",
    keywords_zh: Optional[List[str]] = None,
    keywords_en: Optional[List[str]] = None,
    queries_zh: Optional[List[str]] = None,
    queries_en: Optional[List[str]] = None,
) -> Dict[str, Any]:
    pack_id = _topic_pack_id(topic, domain)
    title = name or f"{topic} 信源包"
    terms = keywords[:12] or _extract_terms(topic)
    zh_title = normalize_space(topic_zh) or topic
    en_title = normalize_space(topic_en) or topic
    zh_kw = _dedupe(list(keywords_zh or []) + [t for t in terms if any("\u4e00" <= c <= "\u9fff" for c in t)])[:10]
    en_kw = _dedupe(list(keywords_en or []) + [t for t in terms if not any("\u4e00" <= c <= "\u9fff" for c in t)])[:10]
    en_queries = _dedupe(
        list(queries_en or [])
        + _topic_queries(en_title, en_kw or terms, scaffold.get("en_query_seeds") or [], lang="en")
    )[:6]
    zh_queries = _dedupe(
        list(queries_zh or [])
        + _topic_queries(zh_title, zh_kw or terms, scaffold.get("zh_query_seeds") or [], lang="zh")
    )[:6]
    feed_urls = _dedupe(list(scaffold.get("intl_feeds") or []) + list(scaffold.get("cn_feeds") or []))
    trusted = _dedupe(list(scaffold.get("intl_domains") or []) + list(scaffold.get("cn_domains") or []))
    tier_map = {host: 2 for host in trusted}
    for host in scaffold.get("intl_domains") or []:
        tier_map[host] = 2
    for host in scaffold.get("cn_domains") or []:
        tier_map[host] = 2

    return {
        "pack_id": pack_id,
        "name": title,
        "description": description or f"Auto-generated source pack for topic: {topic} ({scaffold.get('label') or domain})",
        "region": "mixed",
        "domain": domain,
        "topic_zh": zh_title,
        "topic_en": en_title,
        "keywords": terms,
        "keywords_zh": zh_kw,
        "keywords_en": en_kw,
        "feed_urls": feed_urls,
        "google_news_queries": _dedupe(en_queries + zh_queries)[:12],
        "google_news_queries_en": en_queries[:6],
        "google_news_queries_zh": zh_queries[:6],
        "google_news_max_queries": 8,
        "google_news_language": "en",
        "trusted_domains": trusted[:20],
        "tier_map": tier_map,
        "generated": True,
    }


def _topic_queries(topic: str, terms: List[str], seeds: List[str], *, lang: str) -> List[str]:
    out: List[str] = []
    topic_clean = normalize_space(topic)
    if topic_clean:
        if lang == "zh":
            out.append(topic_clean)
        else:
            out.append(f'("{topic_clean}")' if " " in topic_clean else topic_clean)

    # Combine top terms into OR groups.
    usable = [t for t in terms if t and t.lower() not in {"news", "update", "latest"}][:8]
    if usable:
        if lang == "zh":
            out.append("(" + " OR ".join(usable[:5]) + ")")
        else:
            quoted = [f'"{t}"' if " " in t else t for t in usable[:5]]
            out.append("(" + " OR ".join(quoted) + ")")
        if len(usable) >= 3:
            head = usable[0]
            out.append(f"{head} ({' OR '.join(usable[1:4])})")

    for seed in seeds:
        text = str(seed or "").strip()
        if text:
            # Bind seed to topic when seed is broad.
            if topic_clean and topic_clean.lower() not in text.lower():
                out.append(f"({topic_clean}) AND {text}" if lang == "en" else f"{topic_clean} {text}")
            else:
                out.append(text)
    return _dedupe(out)[:6]


def _enrich_with_model(
    request: Dict[str, Any],
    pack: Dict[str, Any],
    scaffold: Dict[str, Any],
) -> Tuple[Dict[str, Any], str]:
    try:
        from server.app.core_tool.core.chat_llm import Chat_llm_raw
    except Exception as exc:
        return {}, f"llm_unavailable:{exc}"

    message = json.dumps(
        {
            "request": {
                "topic": _primary_topic(request),
                "keywords": request.get("keywords"),
                "description": request.get("description"),
            },
            "draft_pack": pack,
            "domain_scaffold": {
                "label": scaffold.get("label"),
                "base_packs": scaffold.get("base_packs"),
                "intl_domains": scaffold.get("intl_domains"),
                "cn_domains": scaffold.get("cn_domains"),
            },
        },
        ensure_ascii=False,
        indent=2,
    )
    prompt = PACK_GENERATION_GUIDANCE + "\nOnly return JSON object. No markdown."
    try:
        response = str(Chat_llm_raw(message=message, prompt=prompt, flag=0) or "").strip()
    except Exception as exc:
        return {}, f"llm_failed:{exc}"
    if not response:
        return {}, "llm_empty_response"
    parsed = _parse_json(response)
    if not parsed:
        return {}, "llm_invalid_json"
    body = parsed.get("pack") if isinstance(parsed.get("pack"), dict) else parsed
    return (body if isinstance(body, dict) else {}), ""


def _merge_pack(base: Dict[str, Any], incoming: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(base)
    for key, value in (incoming or {}).items():
        if value in (None, "", [], {}):
            continue
        if key in {
            "keywords",
            "keywords_zh",
            "keywords_en",
            "feed_urls",
            "google_news_queries",
            "google_news_queries_en",
            "google_news_queries_zh",
            "trusted_domains",
            "excluded_terms",
        }:
            out[key] = _dedupe(_to_str_list(value) + _to_str_list(out.get(key)))
        elif key == "tier_map" and isinstance(value, dict):
            current = dict(out.get("tier_map") or {})
            current.update({str(k): int(v) if str(v).isdigit() else 2 for k, v in value.items()})
            out[key] = current
        elif key in {"name", "description", "pack_id", "region", "domain", "topic_zh", "topic_en"}:
            out[key] = value
        elif key == "entities" and isinstance(value, list):
            out[key] = value
    # Prefer explicit en/zh query lists if model provided them.
    en = _to_str_list(incoming.get("google_news_queries_en"))
    zh = _to_str_list(incoming.get("google_news_queries_zh"))
    if en or zh:
        out["google_news_queries_en"] = en or _to_str_list(out.get("google_news_queries_en"))
        out["google_news_queries_zh"] = zh or _to_str_list(out.get("google_news_queries_zh"))
        out["google_news_queries"] = _dedupe(out["google_news_queries_en"] + out["google_news_queries_zh"])
    return out


def _topic_pack_id(topic: str, domain: str = "general") -> str:
    """Stable pack id; Chinese-only topics fall back to domain+hash (slug strips CJK)."""
    raw = normalize_pack_id(f"topic-{topic}")
    if raw and raw not in {"topic", "topic-"} and len(raw) > 6:
        return raw
    digest = stable_id("", topic or domain)[:10]
    return normalize_pack_id(f"topic-{domain}-{digest}") or f"topic-{domain}-{digest}"


def _normalize_pack(pack: Dict[str, Any], *, topic: str, domain: str, scaffold: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(pack or {})
    pack_id = normalize_pack_id(str(data.get("pack_id") or "")) or _topic_pack_id(topic, domain)
    if pack_id in {"topic", "topic-"}:
        pack_id = _topic_pack_id(topic, domain)
    en = _to_str_list(data.get("google_news_queries_en"))
    zh = _to_str_list(data.get("google_news_queries_zh"))
    combined = _to_str_list(data.get("google_news_queries"))
    if not en and not zh and combined:
        # Split heuristically by CJK.
        for q in combined:
            if any("\u4e00" <= ch <= "\u9fff" for ch in q):
                zh.append(q)
            else:
                en.append(q)
    if not en:
        en = _topic_queries(topic, _to_str_list(data.get("keywords")), scaffold.get("en_query_seeds") or [], lang="en")
    if not zh:
        zh = _topic_queries(topic, _to_str_list(data.get("keywords")), scaffold.get("zh_query_seeds") or [], lang="zh")

    feed_urls = _dedupe(_to_str_list(data.get("feed_urls")) + list(scaffold.get("intl_feeds") or []) + list(scaffold.get("cn_feeds") or []))
    trusted = _dedupe(_to_str_list(data.get("trusted_domains")) + list(scaffold.get("intl_domains") or []) + list(scaffold.get("cn_domains") or []))
    tier_map = dict(data.get("tier_map") or {})
    for host in trusted:
        tier_map.setdefault(host, 2)

    topic_zh = normalize_space(data.get("topic_zh") or "") or topic
    topic_en = normalize_space(data.get("topic_en") or "") or topic
    return {
        "pack_id": pack_id,
        "name": normalize_space(data.get("name") or f"{topic} 信源包") or pack_id,
        "description": normalize_space(data.get("description") or f"Topic pack for {topic}"),
        "region": str(data.get("region") or "mixed"),
        "domain": domain,
        "topic_zh": topic_zh,
        "topic_en": topic_en,
        "keywords": _dedupe(_to_str_list(data.get("keywords")) + _extract_terms(topic))[:24],
        "keywords_zh": _to_str_list(data.get("keywords_zh"))[:12],
        "keywords_en": _to_str_list(data.get("keywords_en"))[:12],
        "entities": list(data.get("entities") or [])[:30] if isinstance(data.get("entities"), list) else [],
        "feed_urls": feed_urls[:16],
        "google_news_queries": _dedupe(en + zh)[:12],
        "google_news_queries_en": en[:6],
        "google_news_queries_zh": zh[:6],
        "google_news_max_queries": min(10, max(4, len(_dedupe(en + zh)))),
        "google_news_language": "en",
        "trusted_domains": trusted[:24],
        "tier_map": tier_map,
        "generated": True,
        "excluded_terms": _to_str_list(data.get("excluded_terms"))[:30],
    }


def _preview_resolved(assembly: Dict[str, Any]) -> Dict[str, Any]:
    resolved = resolve_source_policy(assembly)
    return {
        "enabled_source_packs": list(resolved.get("enabled_source_packs") or []),
        "feed_count": len(resolved.get("feed_urls") or []),
        "google_query_count": len(resolved.get("google_news_queries") or []),
        "google_query_count_en": len(resolved.get("google_news_queries_en") or []),
        "google_query_count_zh": len(resolved.get("google_news_queries_zh") or []),
        "topic_zh": resolved.get("topic_zh") or assembly.get("topic_zh") or "",
        "topic_en": resolved.get("topic_en") or assembly.get("topic_en") or "",
        "trusted_domain_count": len(resolved.get("trusted_domains") or []),
        "region_balance": resolved.get("region_balance"),
        "domestic_ratio": resolved.get("domestic_ratio"),
        "sample_queries_en": list(resolved.get("google_news_queries_en") or [])[:4],
        "sample_queries_zh": list(resolved.get("google_news_queries_zh") or [])[:4],
        "sample_queries": list(resolved.get("google_news_queries") or [])[:6],
        "sample_feeds": list(resolved.get("feed_urls") or [])[:6],
    }


def _primary_topic(request: Dict[str, Any]) -> str:
    """User-facing topic string used for domain detection and pack naming."""
    for key in ("topic", "name", "title"):
        text = normalize_space(request.get(key) or "")
        if text:
            return text
    topics = _to_str_list(request.get("target_topics"))
    if topics:
        return topics[0]
    return normalize_space(request.get("description") or "")[:80]


def _topic_text(request: Dict[str, Any]) -> str:
    # Kept for LLM context; may include keywords, but not used for domain routing.
    parts = [
        _primary_topic(request),
        str(request.get("description") or "").strip(),
        " ".join(_to_str_list(request.get("target_topics"))),
        " ".join(_to_str_list(request.get("keywords"))),
    ]
    return normalize_space(" ".join([p for p in parts if p]))


def _extract_terms(text: str) -> List[str]:
    raw = str(text or "")
    # English tokens
    en = re.findall(r"[A-Za-z][A-Za-z0-9+.#-]{1,}", raw)
    # Chinese chunks of 2+ chars
    zh = re.findall(r"[\u4e00-\u9fff]{2,8}", raw)
    stop = {
        "the",
        "and",
        "for",
        "with",
        "from",
        "news",
        "daily",
        "update",
        "latest",
        "about",
        "topic",
        "相关",
        "新闻",
        "动态",
        "日报",
        "关注",
    }
    out: List[str] = []
    for token in en + zh:
        t = token.strip()
        if len(t) < 2 or t.lower() in stop:
            continue
        out.append(t)
    return _dedupe(out)[:16]


def _parse_json(text: str) -> Dict[str, Any]:
    raw = str(text or "").strip()
    if not raw:
        return {}
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except Exception:
        match = re.search(r"\{.*\}", raw, flags=re.S)
        if not match:
            return {}
        try:
            data = json.loads(match.group(0))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}


def _to_str_list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        parts = re.split(r"[,，\n]", value)
        return [p.strip() for p in parts if p.strip()]
    if isinstance(value, list):
        return [str(x).strip() for x in value if str(x).strip()]
    return [str(value).strip()] if str(value).strip() else []


def _dedupe(values: List[str]) -> List[str]:
    out: List[str] = []
    seen: set[str] = set()
    for item in values:
        text = str(item or "").strip()
        if not text:
            continue
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(text)
    return out


def _to_bool(value: Any, *, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def _bounded_float(value: Any, *, default: float, low: float, high: float) -> float:
    try:
        num = float(value)
    except Exception:
        num = default
    return max(low, min(high, num))
