from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta, timezone
from typing import Iterable, List, Optional, Set
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse


TRACKING_QUERY_KEYS = {
    "fbclid",
    "gclid",
    "igshid",
    "mc_cid",
    "mc_eid",
    "ref",
    "ref_src",
    "spm",
}

EN_STOPWORDS = {
    "a",
    "about",
    "after",
    "and",
    "announces",
    "as",
    "at",
    "by",
    "for",
    "from",
    "in",
    "is",
    "new",
    "of",
    "on",
    "over",
    "says",
    "the",
    "to",
    "with",
}


def stable_id(prefix: str, *parts: object, length: int = 16) -> str:
    raw = "\n".join(str(part or "") for part in parts)
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:length]
    return f"{prefix}-{digest}" if prefix else digest


def normalize_space(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def host_from_url(url: str) -> str:
    try:
        parsed = urlparse(_with_scheme(url))
        host = parsed.netloc.lower()
    except Exception:
        return ""
    if host.startswith("www."):
        host = host[4:]
    return host


def canonicalize_url(url: str) -> str:
    raw = str(url or "").strip()
    if not raw:
        return ""
    try:
        parsed = urlparse(_with_scheme(raw))
    except Exception:
        return raw

    scheme = (parsed.scheme or "https").lower()
    netloc = parsed.netloc.lower()
    if netloc.startswith("www."):
        netloc = netloc[4:]
    path = parsed.path or "/"
    if path != "/" and path.endswith("/"):
        path = path[:-1]

    query_pairs = []
    for key, value in parse_qsl(parsed.query, keep_blank_values=True):
        lowered = key.lower()
        if lowered.startswith("utm_") or lowered in TRACKING_QUERY_KEYS:
            continue
        query_pairs.append((key, value))
    query = urlencode(sorted(query_pairs), doseq=True)
    return urlunparse((scheme, netloc, path, "", query, ""))


def normalize_title(text: str) -> str:
    raw = normalize_space(text).lower()
    raw = re.sub(r"[\(\[【（].{0,20}?[\)\]】）]", " ", raw)
    raw = re.sub(r"\s*[-_|｜－]\s*(?:[^-|｜－]{1,30})$", " ", raw)
    raw = re.sub(r"[^\w\u4e00-\u9fff]+", " ", raw, flags=re.UNICODE)
    return normalize_space(raw)


def text_fingerprint(text: str, *, max_len: int = 160) -> str:
    raw = normalize_title(text)
    raw = re.sub(r"\s+", "", raw)
    return raw[:max_len]


def mixed_tokens(text: str) -> List[str]:
    raw = normalize_title(text)
    tokens: List[str] = []
    for token in re.findall(r"[a-zA-Z][a-zA-Z0-9.+_-]*|\d+(?:\.\d+)?", raw):
        lowered = token.lower()
        if len(lowered) < 2 or lowered in EN_STOPWORDS:
            continue
        tokens.append(lowered)

    cjk_chars = re.findall(r"[\u4e00-\u9fff]", raw)
    if len(cjk_chars) == 1:
        tokens.extend(cjk_chars)
    elif len(cjk_chars) > 1:
        tokens.extend("".join(cjk_chars[i : i + 2]) for i in range(0, len(cjk_chars) - 1))
    return tokens


def jaccard(left: Iterable[str], right: Iterable[str]) -> float:
    a = {x for x in left if x}
    b = {x for x in right if x}
    if not a or not b:
        return 0.0
    return len(a & b) / max(1, len(a | b))


def overlap_ratio(left: Iterable[str], right: Iterable[str]) -> float:
    a = {x for x in left if x}
    b = {x for x in right if x}
    if not a or not b:
        return 0.0
    return len(a & b) / max(1, min(len(a), len(b)))


def char_ngrams(text: str, *, n: int = 3) -> Set[str]:
    raw = text_fingerprint(text)
    if not raw:
        return set()
    if len(raw) <= n:
        return {raw}
    return {raw[i : i + n] for i in range(0, len(raw) - n + 1)}


def text_similarity(left: str, right: str) -> float:
    if not left or not right:
        return 0.0
    fp_left = text_fingerprint(left)
    fp_right = text_fingerprint(right)
    if not fp_left or not fp_right:
        return 0.0
    if fp_left == fp_right:
        return 1.0
    if fp_left in fp_right or fp_right in fp_left:
        shorter = min(len(fp_left), len(fp_right))
        longer = max(len(fp_left), len(fp_right))
        if shorter >= 8:
            return max(0.88, shorter / max(1, longer))

    token_score = jaccard(mixed_tokens(left), mixed_tokens(right))
    gram_score = jaccard(char_ngrams(left, n=3), char_ngrams(right, n=3))
    return max(token_score, gram_score)


def parse_datetime_to_utc(text: str) -> Optional[datetime]:
    raw = str(text or "").strip()
    if not raw:
        return None
    now = datetime.now(timezone.utc)
    rel_patterns = [
        (r"(\d+)\s*分钟前", "minutes"),
        (r"(\d+)\s*小时前", "hours"),
        (r"(\d+)\s*天前", "days"),
        (r"(\d+)\s*minutes?\s+ago", "minutes"),
        (r"(\d+)\s*hours?\s+ago", "hours"),
        (r"(\d+)\s*days?\s+ago", "days"),
    ]
    for pattern, unit in rel_patterns:
        match = re.search(pattern, raw, flags=re.IGNORECASE)
        if not match:
            continue
        value = max(0, int(match.group(1)))
        if unit == "minutes":
            return now - timedelta(minutes=value)
        if unit == "hours":
            return now - timedelta(hours=value)
        return now - timedelta(days=value)

    if raw.isdigit():
        try:
            ts = int(raw)
            if len(raw) == 14 and raw.startswith(("19", "20")):
                dt = datetime.strptime(raw, "%Y%m%d%H%M%S")
                return dt.replace(tzinfo=timezone.utc)
            if ts > 10**12:
                ts = ts // 1000
            return datetime.fromtimestamp(ts, tz=timezone.utc)
        except Exception:
            return None

    normalized = raw.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(normalized)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        pass

    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y/%m/%d %H:%M:%S",
        "%Y/%m/%d %H:%M",
        "%Y年%m月%d日 %H:%M:%S",
        "%Y年%m月%d日 %H:%M",
        "%Y-%m-%d",
        "%Y/%m/%d",
        "%Y年%m月%d日",
        "%a, %d %b %Y %H:%M:%S %z",
    ):
        try:
            dt = datetime.strptime(raw, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except Exception:
            continue
    return None


def isoformat_utc(dt: Optional[datetime]) -> str:
    if dt is None:
        return ""
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def date_key(value: str) -> str:
    dt = parse_datetime_to_utc(value)
    if dt is None:
        return ""
    return dt.date().isoformat()


def hours_between(left: str, right: str) -> Optional[float]:
    a = parse_datetime_to_utc(left)
    b = parse_datetime_to_utc(right)
    if a is None or b is None:
        return None
    return abs((a - b).total_seconds()) / 3600.0


def _with_scheme(url: str) -> str:
    raw = str(url or "").strip()
    if raw and "://" not in raw:
        return "https://" + raw
    return raw
