from __future__ import annotations

import json
import re
from typing import Any, Dict, Iterable, List, Tuple

from .models import TopicProfile
from .profile_store import normalize_profile_id
from .source_packs import DEFAULT_SOURCE_PACK_ID, SOURCE_PACKS, available_source_packs
from .text_utils import normalize_space, stable_id


PROFILE_GENERATION_GUIDANCE = """
AI profile generation guidance:
1. Build a TopicProfile draft only. Do not save it automatically.
2. Keep the topic boundary explicit: target_topics are what should be collected, excluded_terms are common page noise or ambiguous terms that should not become entities.
3. Use search keywords for collection and entities for indexing. Keywords may be broad query terms; entities should be named organizations, products, models, policies, people, or concrete technologies.
4. Add aliases for every important entity when there are common English/Chinese names, product spellings, old names, or version spellings. Prefer a single canonical entity name and map aliases to it.
5. Avoid generic entities such as AI, news, article, technology, company, market, report, posts, image, UTC, and source names unless the source itself is the monitoring target.
6. Select source packs conservatively. Add custom feeds only when the user supplied them; otherwise use enabled_source_packs and keep direct source_policy fields optional.
7. Keep knowledge-base isolation: each generated profile should be suitable for its own topic_news_<profile_id> KB scope and should not mix unrelated news directions.
8. The final daily report produced from this profile must be written in Chinese; original titles, sources, and proper nouns may remain in the source language.
Return JSON with: profile_id, name, description, target_topics, keywords, entities, alias_map, entity_type_hints, excluded_terms, languages, freshness_hours, max_items, source_policy, connector_policy, kb_export_enabled, auto_parse_kb.
""".strip()


DEFAULT_CONNECTOR_POLICY = {
    "rss": True,
    "rsshub": True,
    "google_news_rss": True,
    "gdelt": True,
    "newsapi": False,
    "brave": False,
    "searxng_fallback": True,
    "browser_fallback": False,
}

DEFAULT_SOURCE_POLICY = {
    "min_relevance": 0.05,
    "region_balance": True,
    "domestic_ratio": 0.5,
    "google_news_locales": ["zh-CN", "en"],
    "auto_parse_kb": True,
    "content_fetch_enabled": True,
    "content_fetch_max_articles": 12,
    "content_fetch_min_text_chars": 400,
    "content_fetch_excerpt_chars": 2200,
    "model_report_enabled": False,
}

GENERIC_EXCLUDED_TERMS = [
    "AI",
    "news",
    "article",
    "source",
    "image",
    "posts",
    "comments",
    "UTC",
    "PM",
    "AM",
    "report",
    "market",
]

ENTITY_TYPES = {
    "organization",
    "product",
    "model",
    "person",
    "policy",
    "technology",
    "event",
    "location",
    "topic",
    "unknown",
}


def generate_topic_profile_draft(payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
    from .intent_merge import seed_generate_request_from_global
    from .source_pack_generator import generate_source_pack

    request_payload = seed_generate_request_from_global(dict(payload or {}))
    topic = _requested_topic(request_payload)
    base_payload = _fallback_profile_payload(request_payload, topic)
    method = "fallback"
    warnings: List[str] = []
    profile_payload = base_payload
    pack_result: Dict[str, Any] = {}
    if request_payload.get("user_portrait"):
        warnings.append("seeded_from_global_interest_profile")

    # Auto-generate a topic source pack and assemble into source_policy.
    if _to_bool(request_payload.get("auto_source_pack"), default=True) and topic:
        try:
            # Pack topic must stay user intent; do not dump portrait keywords into domain detection.
            pack_keywords = _to_str_list(request_payload.get("keywords")) or _to_str_list(
                base_payload.get("keywords")
            )
            pack_result = generate_source_pack(
                {
                    "topic": topic,
                    "name": request_payload.get("name") or topic,
                    "description": request_payload.get("description") or "",
                    "keywords": pack_keywords[:16],
                    "target_topics": _to_str_list(request_payload.get("target_topics"))
                    or _to_str_list(base_payload.get("target_topics"))[:6],
                    "languages": request_payload.get("languages") or base_payload.get("languages"),
                    "use_model": _to_bool(request_payload.get("use_model"), default=True),
                    "persist": _to_bool(request_payload.get("persist_source_pack"), default=False),
                    "include_base_packs": _to_bool(request_payload.get("include_base_packs"), default=True),
                    "domestic_ratio": request_payload.get("domestic_ratio", 0.5),
                }
            )
            if pack_result.get("ok"):
                assembly = dict(pack_result.get("assembly") or {})
                source_policy = dict(base_payload.get("source_policy") or {})
                # Merge assembly; keep any user-provided custom packs.
                user_custom = dict(source_policy.get("custom_source_packs") or {})
                user_custom.update(dict(assembly.get("custom_source_packs") or {}))
                source_policy.update({k: v for k, v in assembly.items() if k != "custom_source_packs"})
                source_policy["custom_source_packs"] = user_custom
                # Prefer assembled enabled packs, append any user preselected builtins.
                enabled = list(assembly.get("enabled_source_packs") or [])
                for pack_id in _to_str_list(request_payload.get("enabled_source_packs")):
                    if pack_id not in enabled:
                        enabled.append(pack_id)
                source_policy["enabled_source_packs"] = enabled
                base_payload["source_policy"] = source_policy
                warnings.append(f"assembled_source_pack:{((pack_result.get('pack') or {}).get('pack_id') or '')}")
                warnings.extend(list(pack_result.get("warnings") or []))
            else:
                warnings.append(str(pack_result.get("error") or "source_pack_generate_failed"))
        except Exception as exc:
            warnings.append(f"source_pack_generate_failed:{exc}")

    if _to_bool(request_payload.get("use_model"), default=True):
        generated, error = _generate_with_model(request_payload, base_payload)
        if generated:
            profile_payload = _merge_profile_payloads(base_payload, generated)
            method = "model"
        else:
            profile_payload = base_payload
            if error:
                warnings.append(error)
    else:
        profile_payload = base_payload

    # Keep assembled packs if model overwrote source_policy without customs.
    if pack_result.get("ok") and isinstance(profile_payload.get("source_policy"), dict):
        assembled = dict(pack_result.get("assembly") or {})
        policy = dict(profile_payload.get("source_policy") or {})
        customs = dict(policy.get("custom_source_packs") or {})
        customs.update(dict(assembled.get("custom_source_packs") or {}))
        policy["custom_source_packs"] = customs
        if not policy.get("enabled_source_packs"):
            policy["enabled_source_packs"] = list(assembled.get("enabled_source_packs") or [])
        policy.setdefault("region_balance", assembled.get("region_balance", True))
        policy.setdefault("domestic_ratio", assembled.get("domestic_ratio", 0.5))
        policy.setdefault("google_news_locales", assembled.get("google_news_locales") or ["zh-CN", "en"])
        profile_payload["source_policy"] = policy

    profile, normalize_warnings = normalize_generated_profile(profile_payload, request_payload=request_payload)
    warnings.extend(normalize_warnings)
    return {
        "profile": profile.to_dict(),
        "method": method,
        "guidance": PROFILE_GENERATION_GUIDANCE,
        "warnings": _dedupe(warnings),
        "source_packs": available_source_packs(profile.source_policy),
        "user_portrait": request_payload.get("user_portrait") or {},
        "source_pack": pack_result.get("pack") or {},
        "source_pack_assembly": pack_result.get("assembly") or {},
        "source_pack_domain": pack_result.get("domain") or "",
    }


def normalize_generated_profile(
    profile_payload: Dict[str, Any],
    *,
    request_payload: Dict[str, Any] | None = None,
) -> Tuple[TopicProfile, List[str]]:
    request_data = dict(request_payload or {})
    data = dict(profile_payload or {})
    warnings: List[str] = []
    topic = _requested_topic({**request_data, **data})
    name = normalize_space(data.get("name") or request_data.get("name") or topic or "Topic News")
    profile_id = _profile_id(data.get("profile_id") or request_data.get("profile_id"), name=name, topic=topic)
    languages = _to_str_list(data.get("languages") or request_data.get("languages")) or ["zh-CN", "en"]
    max_items = _bounded_int(data.get("max_items") or request_data.get("max_items"), default=80, minimum=10, maximum=500)
    freshness_hours = _bounded_int(data.get("freshness_hours") or request_data.get("freshness_hours"), default=24, minimum=1, maximum=24 * 30)

    entities = _normalize_entities(data.get("entities"))
    alias_map = _normalize_alias_map(data.get("alias_map"), entities)
    entity_type_hints = _normalize_entity_type_hints(data.get("entity_type_hints"), entities)
    excluded_terms = _dedupe(_to_str_list(data.get("excluded_terms") or data.get("exclude_terms")) + GENERIC_EXCLUDED_TERMS)

    source_policy = _normalize_source_policy(
        data.get("source_policy"),
        request_payload=request_data,
        topic=topic,
    )
    connector_policy = {**DEFAULT_CONNECTOR_POLICY, **_dict_or_empty(data.get("connector_policy"))}
    profile = TopicProfile(
        profile_id=profile_id,
        name=name,
        description=normalize_space(data.get("description") or request_data.get("description") or topic),
        target_topics=_dedupe(_to_str_list(data.get("target_topics") or request_data.get("target_topics")) or [topic]),
        keywords=_dedupe(_to_str_list(data.get("keywords") or request_data.get("keywords")) or [topic]),
        entities=entities,
        alias_map=alias_map,
        entity_type_hints=entity_type_hints,
        excluded_terms=excluded_terms,
        languages=languages,
        include_sources=_dedupe(_to_str_list(data.get("include_sources") or request_data.get("include_sources"))),
        exclude_sources=_dedupe(_to_str_list(data.get("exclude_sources") or request_data.get("exclude_sources"))),
        source_policy=source_policy,
        connector_policy=connector_policy,
        freshness_hours=freshness_hours,
        max_items=max_items,
        report_time=normalize_space(data.get("report_time") or request_data.get("report_time") or "09:00") or "09:00",
        kb_export_enabled=_to_bool(data.get("kb_export_enabled"), default=True),
        auto_parse_kb=_to_bool(data.get("auto_parse_kb", source_policy.get("auto_parse_kb")), default=True),
        graph_sync_enabled=_to_bool(data.get("graph_sync_enabled"), default=False),
    )
    if not entities:
        warnings.append("no_entities_generated")
    if not source_policy.get("enabled_source_packs") and not source_policy.get("custom_source_packs"):
        warnings.append("no_source_pack_selected")
    return profile, warnings


def _generate_with_model(
    request_payload: Dict[str, Any],
    fallback_payload: Dict[str, Any],
) -> Tuple[Dict[str, Any], str]:
    try:
        from server.app.core_tool.core.chat_llm import Chat_llm_raw
    except Exception as exc:
        return {}, f"llm_unavailable:{exc}"

    prompt = (
        PROFILE_GENERATION_GUIDANCE
        + "\nUse user_portrait (global interests/goal) to ground target_topics and keywords when provided."
        + "\nOnly return strict JSON. Do not include Markdown fences or explanation."
    )
    message = json.dumps(
        {
            "request": _json_safe(request_payload),
            "user_portrait": _json_safe(request_payload.get("user_portrait") or {}),
            "fallback_profile": _json_safe(fallback_payload),
            "available_source_packs": available_source_packs(),
        },
        ensure_ascii=False,
        indent=2,
    )
    try:
        response = str(Chat_llm_raw(message=message, prompt=prompt, flag=0) or "").strip()
    except Exception as exc:
        return {}, f"llm_failed:{exc}"
    if not response:
        return {}, "llm_empty_response"
    parsed = _parse_json_response(response)
    if not parsed:
        return {}, "llm_invalid_json"
    profile = parsed.get("profile") if isinstance(parsed.get("profile"), dict) else parsed
    return (profile if isinstance(profile, dict) else {}), ""


def _fallback_profile_payload(request_payload: Dict[str, Any], topic: str) -> Dict[str, Any]:
    topic_text = " ".join(
        [
            topic,
            str(request_payload.get("description") or ""),
            " ".join(_to_str_list(request_payload.get("target_topics"))),
            " ".join(_to_str_list(request_payload.get("keywords"))),
        ]
    )
    preset = _topic_preset(topic_text)
    requested_packs = _to_str_list(request_payload.get("enabled_source_packs"))
    if not requested_packs:
        requested_packs = _to_str_list(_dict_or_empty(request_payload.get("source_policy")).get("enabled_source_packs"))
    custom_source_packs = _dict_or_empty(_dict_or_empty(request_payload.get("source_policy")).get("custom_source_packs"))
    known_pack_ids = set(SOURCE_PACKS.keys()) | set(custom_source_packs.keys())
    try:
        from .pack_store import library_packs_map

        known_pack_ids |= set(library_packs_map().keys())
    except Exception:
        pass
    enabled_source_packs = [pack for pack in requested_packs if pack in known_pack_ids] or list(preset["source_packs"])

    keywords = _dedupe(
        _to_str_list(request_payload.get("keywords"))
        + preset["keywords"]
        + _extract_candidate_terms(topic_text)[:10]
    )
    target_topics = _dedupe(_to_str_list(request_payload.get("target_topics")) + preset["target_topics"] + [topic])
    entities = _dedupe_entities(preset["entities"] + _entities_from_terms(_extract_candidate_terms(topic_text)))
    alias_map = _alias_map_from_entities(entities)
    source_policy = {
        **DEFAULT_SOURCE_POLICY,
        "enabled_source_packs": enabled_source_packs,
        "custom_source_packs": custom_source_packs,
        "google_news_queries": _google_news_queries(topic=topic, keywords=keywords, preset_queries=preset["google_news_queries"]),
    }
    name = normalize_space(request_payload.get("name") or topic) or "Topic News"
    return {
        "profile_id": _profile_id(request_payload.get("profile_id"), name=name, topic=topic),
        "name": name,
        "description": normalize_space(request_payload.get("description") or f"Monitor daily news for {topic}."),
        "target_topics": target_topics[:12],
        "keywords": keywords[:30],
        "entities": entities[:40],
        "alias_map": alias_map,
        "entity_type_hints": {entity["name"]: entity.get("type") or "unknown" for entity in entities if entity.get("name")},
        "excluded_terms": GENERIC_EXCLUDED_TERMS,
        "languages": _to_str_list(request_payload.get("languages")) or ["zh-CN", "en"],
        "freshness_hours": request_payload.get("freshness_hours") or 24,
        "max_items": request_payload.get("max_items") or 80,
        "source_policy": source_policy,
        "connector_policy": DEFAULT_CONNECTOR_POLICY,
        "kb_export_enabled": True,
        "auto_parse_kb": True,
        "graph_sync_enabled": False,
    }


def _topic_preset(topic_text: str) -> Dict[str, Any]:
    lowered = topic_text.lower()
    if any(marker in lowered for marker in ("ai", "artificial intelligence", "openai", "gpt", "llm", "大模型", "人工智能")):
        return {
            "source_packs": [DEFAULT_SOURCE_PACK_ID, "cn-ai-tech"],
            "target_topics": [
                "AI foundation models",
                "AI product launches",
                "AI regulation and safety",
                "AI infrastructure and chips",
                "AI investment and enterprise adoption",
                "国产大模型与 AI 应用",
            ],
            "keywords": [
                "OpenAI",
                "Anthropic",
                "Google DeepMind",
                "ChatGPT",
                "Claude",
                "Gemini",
                "large language model",
                "AI regulation",
                "AI funding",
                "AI product launch",
                "大模型",
                "人工智能",
                "DeepSeek",
            ],
            "google_news_queries": [
                '(OpenAI OR Anthropic OR "Google DeepMind" OR ChatGPT OR "large language model")',
                '("AI regulation" OR "artificial intelligence regulation" OR "AI Act")',
                '("AI funding" OR "AI startup" OR "AI product launch")',
            ],
            "entities": [
                {"name": "OpenAI", "type": "organization"},
                {"name": "Anthropic", "type": "organization"},
                {"name": "Google", "type": "organization", "aliases": ["Google AI"]},
                {"name": "Google DeepMind", "type": "organization", "aliases": ["DeepMind"]},
                {"name": "Meta", "type": "organization", "aliases": ["Meta AI"]},
                {"name": "Microsoft", "type": "organization", "aliases": ["Microsoft AI"]},
                {"name": "Apple", "type": "organization", "aliases": ["Apple AI"]},
                {"name": "NVIDIA", "type": "organization", "aliases": ["英伟达"]},
                {"name": "ChatGPT", "type": "product"},
                {"name": "Siri", "type": "product"},
                {"name": "GPT", "type": "model"},
                {"name": "Claude", "type": "model"},
                {"name": "Gemini", "type": "model"},
                {"name": "Llama", "type": "model"},
            ],
        }
    if any(marker in lowered for marker in ("finance", "market", "stock", "macro", "funding", "ipo", "金融", "市场", "投融资")):
        return {
            "source_packs": ["finance-markets"],
            "target_topics": ["markets", "company earnings", "macro policy", "financing and IPO"],
            "keywords": ["market", "earnings", "IPO", "funding", "central bank", "inflation"],
            "google_news_queries": ['("stock market" OR earnings OR inflation OR IPO OR "central bank")'],
            "entities": [],
        }
    if any(marker in lowered for marker in ("world", "global", "international", "geopolitic", "国际", "全球")):
        return {
            "source_packs": ["world-general"],
            "target_topics": ["world news", "international policy", "global events"],
            "keywords": ["world news", "international", "policy", "diplomacy"],
            "google_news_queries": ["world news"],
            "entities": [],
        }
    return {
        "source_packs": ["tech-general"],
        "target_topics": [topic_text.strip() or "topic news"],
        "keywords": _extract_candidate_terms(topic_text)[:8],
        "google_news_queries": [topic_text.strip()] if topic_text.strip() else [],
        "entities": [],
    }


def _merge_profile_payloads(base: Dict[str, Any], incoming: Dict[str, Any]) -> Dict[str, Any]:
    merged = dict(base or {})
    for key, value in (incoming or {}).items():
        if value in (None, "", [], {}):
            continue
        if key in {"target_topics", "keywords", "languages", "excluded_terms", "include_sources", "exclude_sources"}:
            merged[key] = _dedupe(_to_str_list(value) + _to_str_list(merged.get(key)))
        elif key == "entities":
            merged[key] = _dedupe_entities(_normalize_entities(value) + _normalize_entities(merged.get(key)))
        elif key in {"source_policy", "connector_policy", "alias_map", "entity_type_hints"}:
            current = _dict_or_empty(merged.get(key))
            merged[key] = {**current, **_dict_or_empty(value)}
        else:
            merged[key] = value
    return merged


def _normalize_source_policy(value: Any, *, request_payload: Dict[str, Any], topic: str) -> Dict[str, Any]:
    policy = {**DEFAULT_SOURCE_POLICY, **_dict_or_empty(value)}
    requested_policy = _dict_or_empty(request_payload.get("source_policy"))
    if requested_policy:
        for key in ("custom_source_packs", "feed_urls", "rsshub_feed_urls", "google_news_queries", "trusted_domains", "tier_map"):
            if key in requested_policy and key not in policy:
                policy[key] = requested_policy[key]
    enabled = _to_str_list(policy.get("enabled_source_packs") or request_payload.get("enabled_source_packs"))
    custom_packs = _dict_or_empty(policy.get("custom_source_packs"))
    # Allow builtin packs + custom/generated packs (not only SOURCE_PACKS builtins).
    known = set(SOURCE_PACKS.keys()) | set(custom_packs.keys())
    try:
        from .pack_store import library_packs_map

        known |= set(library_packs_map().keys())
    except Exception:
        pass
    enabled = [pack_id for pack_id in enabled if pack_id in known]
    if not enabled:
        enabled = _topic_preset(topic).get("source_packs") or [DEFAULT_SOURCE_PACK_ID]
    policy["enabled_source_packs"] = _dedupe(enabled)
    policy["custom_source_packs"] = custom_packs
    policy["auto_parse_kb"] = _to_bool(policy.get("auto_parse_kb"), default=True)
    policy["content_fetch_enabled"] = _to_bool(policy.get("content_fetch_enabled"), default=True)
    policy["model_report_enabled"] = _to_bool(policy.get("model_report_enabled"), default=False)
    policy.setdefault("region_balance", True)
    if policy.get("domestic_ratio") in (None, ""):
        policy["domestic_ratio"] = 0.5
    return policy


def _normalize_entities(value: Any) -> List[Dict[str, Any]]:
    items = value if isinstance(value, list) else []
    out: List[Dict[str, Any]] = []
    for item in items:
        if isinstance(item, dict):
            name = normalize_space(item.get("name") or item.get("canonical_name") or "")
            entity_type = normalize_space(item.get("type") or item.get("entity_type") or "unknown").lower()
            aliases = _to_str_list(item.get("aliases"))
        else:
            name = normalize_space(item)
            entity_type = "unknown"
            aliases = []
        if not name or _is_bad_entity_name(name):
            continue
        if entity_type not in ENTITY_TYPES:
            entity_type = "unknown"
        row = {"name": name, "type": entity_type}
        aliases = [alias for alias in aliases if alias.lower() != name.lower() and not _is_bad_entity_name(alias)]
        if aliases:
            row["aliases"] = _dedupe(aliases)[:12]
        out.append(row)
    return _dedupe_entities(out)


def _normalize_alias_map(value: Any, entities: List[Dict[str, Any]]) -> Dict[str, Any]:
    canonical_names = {str(entity.get("name") or "").lower(): str(entity.get("name") or "") for entity in entities}
    alias_map: Dict[str, str] = {}
    raw = _dict_or_empty(value)
    for left, right in raw.items():
        left_text = normalize_space(left)
        if not left_text:
            continue
        if isinstance(right, list):
            canonical = canonical_names.get(left_text.lower(), left_text)
            for alias in _to_str_list(right):
                if alias and alias.lower() != canonical.lower() and not _is_bad_entity_name(alias):
                    alias_map[alias] = canonical
        else:
            alias = left_text
            canonical = normalize_space(right)
            if alias and canonical and alias.lower() != canonical.lower() and not _is_bad_entity_name(alias):
                alias_map[alias] = canonical
    for entity in entities:
        canonical = str(entity.get("name") or "")
        for alias in _to_str_list(entity.get("aliases")):
            if alias.lower() != canonical.lower():
                alias_map[alias] = canonical
    return dict(sorted(alias_map.items(), key=lambda item: item[0].lower()))


def _normalize_entity_type_hints(value: Any, entities: List[Dict[str, Any]]) -> Dict[str, str]:
    hints: Dict[str, str] = {}
    for key, val in _dict_or_empty(value).items():
        name = normalize_space(key)
        entity_type = normalize_space(val).lower()
        if name and entity_type in ENTITY_TYPES:
            hints[name] = entity_type
    for entity in entities:
        name = str(entity.get("name") or "")
        entity_type = str(entity.get("type") or "unknown")
        if name and entity_type != "unknown":
            hints[name] = entity_type
    return dict(sorted(hints.items(), key=lambda item: item[0].lower()))


def _requested_topic(payload: Dict[str, Any]) -> str:
    topic = normalize_space(payload.get("topic") or payload.get("name") or payload.get("title") or "")
    if topic:
        return topic
    topics = _to_str_list(payload.get("target_topics"))
    if topics:
        return topics[0]
    description = normalize_space(payload.get("description") or payload.get("prompt") or "")
    return description[:80] if description else "Topic News"


def _profile_id(value: Any, *, name: str, topic: str) -> str:
    explicit = normalize_profile_id(str(value or ""))
    if explicit:
        return explicit
    topic_lower = f"{topic} {name}".lower()
    normalized = normalize_profile_id(name) or normalize_profile_id(topic)
    if normalized and len(normalized) >= 4:
        return normalized
    if any(marker in topic_lower for marker in ("ai", "artificial intelligence", "openai", "gpt", "大模型", "人工智能")):
        return stable_id("ai-topic", topic or name, length=10)
    return stable_id("topic-profile", topic or name, length=10)


def _google_news_queries(*, topic: str, keywords: List[str], preset_queries: List[str]) -> List[str]:
    queries = list(preset_queries or [])
    if topic:
        queries.append(topic)
    primary = [item for item in keywords if item][:5]
    if primary:
        queries.append(" OR ".join(f'"{item}"' if " " in item else item for item in primary[:4]))
    return _dedupe(queries)[:8]


def _extract_candidate_terms(text: str) -> List[str]:
    candidates = re.findall(r"\b[A-Z][A-Za-z0-9.+_-]{2,}(?:\s+[A-Z][A-Za-z0-9.+_-]{2,}){0,3}\b", str(text or ""))
    quoted = re.findall(r"[\"']([^\"']{2,60})[\"']", str(text or ""))
    return _dedupe([item for item in candidates + quoted if not _is_bad_entity_name(item)])


def _entities_from_terms(terms: Iterable[str]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for term in terms:
        name = normalize_space(term)
        if not name or _is_bad_entity_name(name):
            continue
        out.append({"name": name, "type": _infer_entity_type(name)})
    return _dedupe_entities(out)


def _alias_map_from_entities(entities: List[Dict[str, Any]]) -> Dict[str, str]:
    alias_map: Dict[str, str] = {}
    for entity in entities:
        canonical = str(entity.get("name") or "")
        for alias in _to_str_list(entity.get("aliases")):
            if alias.lower() != canonical.lower():
                alias_map[alias] = canonical
    return alias_map


def _dedupe_entities(entities: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    seen: Dict[str, Dict[str, Any]] = {}
    for entity in entities:
        name = normalize_space(entity.get("name") if isinstance(entity, dict) else entity)
        if not name:
            continue
        key = name.lower()
        incoming = dict(entity)
        if key not in seen:
            incoming["name"] = name
            incoming["type"] = incoming.get("type") or "unknown"
            if incoming.get("aliases"):
                incoming["aliases"] = _dedupe(_to_str_list(incoming.get("aliases")))
            seen[key] = incoming
            out.append(incoming)
            continue
        existing = seen[key]
        if existing.get("type") in ("", "unknown") and incoming.get("type"):
            existing["type"] = incoming.get("type")
        aliases = _dedupe(_to_str_list(existing.get("aliases")) + _to_str_list(incoming.get("aliases")))
        if aliases:
            existing["aliases"] = aliases
    return out


def _infer_entity_type(text: str) -> str:
    lowered = str(text or "").lower()
    if re.search(r"gpt|claude|gemini|llama|model|llm", lowered):
        return "model"
    if re.search(r"act|policy|regulation|law|监管|政策|法案", lowered):
        return "policy"
    if re.search(r"chip|gpu|semiconductor|infrastructure|芯片", lowered):
        return "technology"
    if re.search(r"openai|anthropic|google|meta|microsoft|apple|nvidia|deepmind|inc|corp|labs?", lowered):
        return "organization"
    if re.search(r"chatgpt|siri|copilot|product|platform", lowered):
        return "product"
    return "unknown"


def _is_bad_entity_name(value: Any) -> bool:
    text = normalize_space(value)
    if not text:
        return True
    lowered = text.lower()
    if lowered in {item.lower() for item in GENERIC_EXCLUDED_TERMS}:
        return True
    if len(text) > 80:
        return True
    if re.fullmatch(r"\d+", text):
        return True
    return False


def _parse_json_response(text: str) -> Dict[str, Any]:
    raw = str(text or "").strip()
    fence = re.fullmatch(r"```(?:json)?\s*([\s\S]*?)\s*```", raw, flags=re.IGNORECASE)
    if fence:
        raw = fence.group(1).strip()
    if not raw.startswith("{"):
        start = raw.find("{")
        end = raw.rfind("}")
        if start >= 0 and end > start:
            raw = raw[start : end + 1]
    try:
        loaded = json.loads(raw)
    except Exception:
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _json_safe(value: Any) -> Any:
    try:
        json.dumps(value, ensure_ascii=False)
        return value
    except Exception:
        return str(value)


def _dict_or_empty(value: Any) -> Dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


def _to_str_list(value: Any) -> List[str]:
    if value is None:
        return []
    items = value if isinstance(value, list) else [value]
    out: List[str] = []
    for item in items:
        text = normalize_space(item)
        if text:
            out.append(text)
    return out


def _dedupe(values: Iterable[str]) -> List[str]:
    out: List[str] = []
    seen: set[str] = set()
    for value in values:
        text = normalize_space(value)
        if not text:
            continue
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(text)
    return out


def _to_bool(value: Any, *, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def _bounded_int(value: Any, *, default: int, minimum: int, maximum: int) -> int:
    try:
        number = int(value)
    except Exception:
        number = default
    return max(minimum, min(maximum, number))
