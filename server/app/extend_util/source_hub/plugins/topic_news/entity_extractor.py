from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Tuple

from .models import EntityMention, NewsArticle, TopicProfile
from .text_utils import normalize_space


_ENTITY_SUFFIX_RE = re.compile(
    r"[\u4e00-\u9fffA-Za-z0-9.+_-]{2,30}"
    r"(?:公司|集团|模型|平台|芯片|法案|政策|监管|研究院|实验室|大学|委员会|部门|基金|产品|应用)"
)
_EN_BRAND_RE = re.compile(
    r"\b(?:"
    r"GPT-?\d+(?:\.\d+)?|Claude(?:\s+\d+(?:\.\d+)?)?|Gemini(?:\s+\d+(?:\.\d+)?)?|"
    r"Llama(?:\s+\d+(?:\.\d+)?)?|[A-Z]{2,}[A-Za-z0-9.+_-]*|"
    r"[A-Z][A-Za-z0-9.+_-]*(?:AI|ML|DB)|[A-Z][A-Za-z0-9.+_-]*-\d+(?:\.\d+)?"
    r")\b"
)
_CAPITALIZED_PHRASE_RE = re.compile(
    r"\b[A-Z][A-Za-z0-9&.+_-]{2,}(?:\s+[A-Z][A-Za-z0-9&.+_-]{2,}){0,3}\b"
)

_BAD_CANDIDATES = {
    "Act",
    "Agent",
    "Agents",
    "Agentic",
    "AI",
    "AI-driven",
    "AI-forward",
    "AI-generated",
    "AI-native",
    "AI-powered",
    "AI-wise",
    "API",
    "Article URL",
    "Are",
    "CEO",
    "CFO",
    "Comments",
    "CTO",
    "David",
    "Does",
    "Factories",
    "GPT",
    "HN",
    "Infrastructure",
    "Intelligence",
    "MSN",
    "Points",
    "Regulation",
    "Safety",
    "Show",
    "Source",
    "URL",
    "UOL",
    "WION",
    "WSJ",
    "China",
    "All",
    "AM",
    "At",
    "But",
    "ET",
    "Getting",
    "Here",
    "How",
    "Image",
    "Images",
    "It",
    "Jun",
    "London-based",
    "Lawmakers",
    "Let",
    "Nilay",
    "Now",
    "Our",
    "PM",
    "Posts",
    "Previously",
    "Senior Policy Reporter Posts",
    "She",
    "Social",
    "The",
    "UTC",
    "Friday",
    "Monday",
    "News",
    "Reuters",
    "Sunday",
    "Thursday",
    "Tuesday",
    "Wednesday",
}
_BAD_START_WORDS = {"A", "An", "And", "At", "But", "For", "He", "Here", "How", "In", "It", "Now", "On", "Our", "She", "The", "This", "With"}
_BAD_CANDIDATES_LOWER = {item.lower() for item in _BAD_CANDIDATES}
_SOURCE_LABEL_SUFFIXES = (" Blog", " Developer", " Developers", " News", " Technical Blog")
_BAD_TRAILING_WORDS = {"again", "all", "image", "images", "opt", "posts", "previously", "she", "the"}
_BAD_PHRASE_WORDS = {"digest", "homepage", "newsletter", "posts", "reporter"}
_SAFE_DOTTED_TOKEN_RE = re.compile(r"^(?:[A-Z][A-Za-z]+|\d+)(?:\.\d+)+$")
_TITLE_ACTION_WORDS = {
    "Adds",
    "Announces",
    "Builds",
    "Faces",
    "Gets",
    "Hits",
    "Introduces",
    "Launches",
    "Needs",
    "Overtakes",
    "Passes",
    "Plans",
    "Raises",
    "Releases",
    "Nears",
    "Says",
    "Unveils",
    "Warns",
}


@dataclass
class _EntitySeed:
    canonical_name: str
    entity_type: str = "unknown"
    aliases: List[str] = field(default_factory=list)


class EntityExtractor:
    """Profile-focused entity extraction for topic news.

    The extractor is intentionally deterministic. LLM extraction can be added
    later as an optional source that feeds the same canonicalization path.
    """

    def __init__(self, profile: TopicProfile | Dict[str, Any]) -> None:
        self.profile = profile if isinstance(profile, TopicProfile) else TopicProfile.from_dict(profile)
        self.excluded_terms = {x.lower() for x in self.profile.excluded_terms}
        self._seeds = self._build_seeds()
        self._alias_to_canonical = self._build_alias_index(self._seeds)

    def extract(self, article: NewsArticle | Dict[str, Any]) -> List[EntityMention]:
        news_article = article if isinstance(article, NewsArticle) else NewsArticle.from_dict(article)
        fields = [
            ("title", news_article.title),
            ("snippet", news_article.snippet),
            ("content_excerpt", news_article.content_excerpt),
        ]
        aggregate: Dict[str, EntityMention] = {}
        for field_name, text in fields:
            cleaned = normalize_space(text)
            if not cleaned:
                continue
            self._collect_seed_matches(cleaned, field_name, aggregate)
            self._collect_candidate_matches(cleaned, field_name, aggregate)
        return sorted(
            aggregate.values(),
            key=lambda item: (-item.confidence, item.canonical_name.lower()),
        )

    def _collect_seed_matches(
        self,
        text: str,
        field_name: str,
        aggregate: Dict[str, EntityMention],
    ) -> None:
        for seed in self._seeds:
            values = _dedupe([seed.canonical_name] + list(seed.aliases) + _plural_variants(seed.canonical_name))
            for value in values:
                evidence = self._find_evidence(text, value)
                if not evidence:
                    continue
                score = 0.95 if field_name == "title" else 0.88
                self._add_mention(
                    aggregate,
                    canonical_name=seed.canonical_name,
                    entity_name=value,
                    entity_type=seed.entity_type or self._infer_entity_type(seed.canonical_name),
                    confidence=score,
                    evidence_text=evidence,
                    field_name=field_name,
                    aliases=seed.aliases,
                )

    def _collect_candidate_matches(
        self,
        text: str,
        field_name: str,
        aggregate: Dict[str, EntityMention],
    ) -> None:
        candidates: List[str] = []
        candidates.extend(match.group(0) for match in _EN_BRAND_RE.finditer(text))
        candidates.extend(match.group(0) for match in _ENTITY_SUFFIX_RE.finditer(text))
        candidates.extend(match.group(0) for match in _CAPITALIZED_PHRASE_RE.finditer(text))

        for candidate in candidates:
            canonical, aliases = self._canonicalize_candidate(candidate)
            if not canonical or not self._looks_like_entity(canonical):
                continue
            if canonical.lower() in self.excluded_terms:
                continue
            evidence = self._find_evidence(text, candidate) or candidate
            confidence = 0.76 if field_name == "title" else 0.66
            if canonical in self._alias_to_canonical.values():
                confidence += 0.08
            self._add_mention(
                aggregate,
                canonical_name=canonical,
                entity_name=candidate,
                entity_type=self._entity_type_for(canonical),
                confidence=min(0.98, confidence),
                evidence_text=evidence,
                field_name=field_name,
                aliases=aliases,
            )

    def _add_mention(
        self,
        aggregate: Dict[str, EntityMention],
        *,
        canonical_name: str,
        entity_name: str,
        entity_type: str,
        confidence: float,
        evidence_text: str,
        field_name: str,
        aliases: List[str],
    ) -> None:
        canonical = normalize_space(canonical_name)
        if not canonical:
            return
        key = canonical.lower()
        existing = aggregate.get(key)
        if existing is None:
            aggregate[key] = EntityMention(
                canonical_name=canonical,
                entity_name=normalize_space(entity_name) or canonical,
                entity_type=entity_type or "unknown",
                confidence=round(float(confidence), 3),
                evidence_text=evidence_text[:300],
                field=field_name,
                aliases=_dedupe([x for x in aliases if x and x != canonical]),
                mention_count=1,
            )
            return
        existing.mention_count += 1
        existing.confidence = round(max(existing.confidence, float(confidence)), 3)
        if field_name == "title" and existing.field != "title":
            existing.field = field_name
            existing.evidence_text = evidence_text[:300]
            existing.entity_name = normalize_space(entity_name) or canonical
        existing.aliases = _dedupe(existing.aliases + [x for x in aliases if x and x != canonical])
        if existing.entity_type == "unknown" and entity_type:
            existing.entity_type = entity_type

    def _build_seeds(self) -> List[_EntitySeed]:
        seeds: Dict[str, _EntitySeed] = {}

        def add_seed(name: str, entity_type: str = "unknown", aliases: Iterable[str] = ()) -> None:
            canonical = normalize_space(name)
            if not canonical:
                return
            key = canonical.lower()
            existing = seeds.get(key)
            if existing is None:
                seeds[key] = _EntitySeed(
                    canonical_name=canonical,
                    entity_type=entity_type or self.profile.entity_type_hints.get(canonical, "unknown"),
                    aliases=_dedupe([normalize_space(x) for x in aliases if normalize_space(x)]),
                )
                return
            if entity_type and existing.entity_type == "unknown":
                existing.entity_type = entity_type
            existing.aliases = _dedupe(existing.aliases + [normalize_space(x) for x in aliases])

        for item in self.profile.entities:
            if isinstance(item, dict):
                add_seed(
                    str(item.get("name") or item.get("canonical_name") or ""),
                    str(item.get("type") or item.get("entity_type") or "unknown"),
                    item.get("aliases") or [],
                )
            else:
                add_seed(str(item or ""), self.profile.entity_type_hints.get(str(item or ""), "unknown"))

        for keyword in self.profile.keywords + self.profile.target_topics:
            if self._looks_like_profile_entity_term(keyword):
                add_seed(keyword, self.profile.entity_type_hints.get(keyword, self._infer_entity_type(keyword)))

        for left, right in self.profile.alias_map.items():
            if isinstance(right, list):
                add_seed(str(left), self.profile.entity_type_hints.get(str(left), "unknown"), right)
            else:
                canonical = str(right or "").strip()
                alias = str(left or "").strip()
                if canonical and alias:
                    add_seed(canonical, self.profile.entity_type_hints.get(canonical, "unknown"), [alias])

        return list(seeds.values())

    @staticmethod
    def _build_alias_index(seeds: List[_EntitySeed]) -> Dict[str, str]:
        out: Dict[str, str] = {}
        for seed in seeds:
            out[seed.canonical_name.lower()] = seed.canonical_name
            for alias in seed.aliases:
                out[alias.lower()] = seed.canonical_name
        return out

    def _canonicalize_candidate(self, candidate: str) -> Tuple[str, List[str]]:
        cleaned = normalize_space(candidate).strip(".,;:!?，。；：！？")
        if not cleaned:
            return "", []
        cleaned = _strip_leading_role(cleaned)
        mapped = self._alias_to_canonical.get(cleaned.lower())
        if not mapped:
            mapped = self._alias_to_canonical.get(_singular_key(cleaned))
        if mapped:
            seed = self._seed_for(mapped)
            aliases = seed.aliases if seed else []
            return mapped, _dedupe(list(aliases) + [cleaned])
        return cleaned, []

    def _entity_type_for(self, canonical: str) -> str:
        hint = self.profile.entity_type_hints.get(canonical)
        if hint:
            return hint
        seed = self._seed_for(canonical)
        if seed and seed.entity_type != "unknown":
            return seed.entity_type
        return self._infer_entity_type(canonical)

    def _seed_for(self, canonical: str) -> _EntitySeed | None:
        key = normalize_space(canonical).lower()
        for seed in self._seeds:
            if seed.canonical_name.lower() == key:
                return seed
        return None

    @staticmethod
    def _find_evidence(text: str, needle: str) -> str:
        value = normalize_space(needle)
        if not value:
            return ""
        if re.search(r"[\u4e00-\u9fff]", value):
            idx = text.lower().find(value.lower())
            if idx < 0:
                return ""
            return text[max(0, idx - 40) : idx + len(value) + 80].strip()
        pattern = re.compile(rf"(?<![A-Za-z0-9]){re.escape(value)}(?![A-Za-z0-9])", re.IGNORECASE)
        match = pattern.search(text)
        if not match:
            return ""
        return text[max(0, match.start() - 40) : match.end() + 80].strip()

    def _looks_like_entity(self, text: str) -> bool:
        raw = normalize_space(text).strip(".,;:!?，。；：！？")
        if not raw:
            return False
        lowered = raw.lower()
        if raw in _BAD_CANDIDATES or lowered in _BAD_CANDIDATES_LOWER or lowered in self.excluded_terms:
            return False
        alias_index = getattr(self, "_alias_to_canonical", {})
        if lowered in alias_index or _singular_key(raw) in alias_index:
            return True
        if _contains_sentence_fragment(raw):
            return False
        if _looks_like_page_noise(raw):
            return False
        if _looks_like_source_label(raw):
            return False
        first_token = raw.split(" ", 1)[0]
        if first_token in _BAD_START_WORDS or first_token.lower() in _BAD_CANDIDATES_LOWER:
            return False
        tokens = raw.split()
        if tokens and tokens[-1].lower().strip(".,;:!?") in _BAD_TRAILING_WORDS:
            return False
        if any(token.lower().strip(".,;:!?") in _BAD_PHRASE_WORDS for token in tokens):
            return False
        if len(tokens) >= 2 and any(token in _TITLE_ACTION_WORDS for token in tokens[1:]):
            return False
        if len(raw) < 2 or len(raw) > 80:
            return False
        if len(tokens) == 1 and lowered.endswith("-based"):
            return False
        if len(tokens) == 1 and raw.isupper() and len(raw) <= 3 and lowered not in alias_index:
            return False
        if re.search(r"[\u4e00-\u9fff]", raw):
            if "称" in raw and lowered not in alias_index:
                return False
            return 2 <= len(raw) <= 30
        if re.search(r"[A-Z]", raw) and lowered not in _BAD_CANDIDATES_LOWER:
            if len(tokens) == 1:
                if raw.isupper() and len(raw) >= 4:
                    return True
                if re.search(r"\d", raw):
                    return True
                if re.search(r"(?:AI|ML|DB)$", raw):
                    return True
                return False
            return True
        if re.search(r"\d", raw) and re.search(r"[A-Za-z]", raw):
            return True
        return lowered in alias_index

    @staticmethod
    def _infer_entity_type(text: str) -> str:
        raw = normalize_space(text)
        lowered = raw.lower()
        if re.search(r"gpt|claude|gemini|llama|model|模型", lowered):
            return "model"
        if re.search(r"chip|gpu|semiconductor|芯片", lowered):
            return "technology"
        if re.search(r"act|policy|regulation|监管|政策|法案", lowered):
            return "policy"
        if re.search(r"公司|集团|inc\.?|corp\.?|labs?|研究院|实验室|大学", lowered):
            return "organization"
        if re.search(r"ai|llm|大模型|机器学习|深度学习", lowered):
            return "technology"
        return "unknown"

    def _looks_like_profile_entity_term(self, text: str) -> bool:
        raw = normalize_space(text).strip()
        if not raw:
            return False
        if self._looks_like_entity(raw):
            return True
        lowered = raw.lower()
        if lowered in _BAD_CANDIDATES_LOWER or lowered in self.excluded_terms:
            return False
        if " " in raw:
            return False
        return bool(re.match(r"^[A-Z][A-Za-z0-9.+_-]{2,}$", raw))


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


def _singular_key(text: str) -> str:
    raw = normalize_space(text).lower()
    if raw.endswith("ies") and len(raw) > 4:
        return raw[:-3] + "y"
    if raw.endswith("s") and not raw.endswith("ss") and len(raw) > 3:
        return raw[:-1]
    return raw


def _plural_variants(text: str) -> List[str]:
    raw = normalize_space(text)
    if not raw or raw.endswith("s"):
        return []
    if re.search(r"[A-Za-z]$", raw):
        return [raw + "s"]
    return []


def _looks_like_source_label(text: str) -> bool:
    raw = normalize_space(text)
    return any(raw.endswith(suffix) for suffix in _SOURCE_LABEL_SUFFIXES)


def _contains_sentence_fragment(text: str) -> bool:
    raw = normalize_space(text)
    if "." not in raw:
        return False
    if _SAFE_DOTTED_TOKEN_RE.match(raw):
        return False
    return bool(re.search(r"[.!?]\s+[A-Z]", raw))


def _looks_like_page_noise(text: str) -> bool:
    raw = normalize_space(text)
    lowered = raw.lower()
    if "daily email digest" in lowered or "homepage feed" in lowered:
        return True
    if "getting the conversation ready" in lowered:
        return True
    if re.search(r"\b(?:am|pm|utc|et)\b", lowered) and re.search(r"\b(?:image|posts?|jun)\b", lowered):
        return True
    return False


def _strip_leading_role(text: str) -> str:
    raw = normalize_space(text)
    match = re.match(
        r"^(?:Democratic|Republican)?\s*(?:Governor|President|Senator|Representative|CEO|CTO|CFO)\s+(.+)$",
        raw,
    )
    if match:
        return normalize_space(match.group(1))
    return raw
