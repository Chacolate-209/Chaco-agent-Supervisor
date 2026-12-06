from __future__ import annotations

"""
Domestic (China) vs international region tagging and quota balancing.

Default target: ~50/50; configurable via source_policy.domestic_ratio (0.4–0.6 typical).
"""

from typing import Any, Dict, List, Tuple

from .text_utils import host_from_url, parse_datetime_to_utc


# Hosts that should count as 国内 even without .cn TLD.
DOMESTIC_HOSTS = {
    "solidot.org",
    "sspai.com",
    "ithome.com",
    "cnbeta.com.tw",
    "cnbeta.com",
    "geekpark.net",
    "infoq.cn",
    "qbitai.com",
    "leiphone.com",
    "36kr.com",
    "jiqizhixin.com",
    "thepaper.cn",
    "cls.cn",
    "wallstreetcn.com",
    "yicai.com",
    "caixin.com",
    "ftchinese.com",
    "zaobao.com",
    "zaobao.com.sg",
    "hk01.com",
    "scmp.com",
    "qq.com",
    "sina.com.cn",
    "163.com",
    "sohu.com",
    "baidu.com",
    "zhihu.com",
    "csdn.net",
    "oschina.net",
    "chinadaily.com.cn",
    "people.com.cn",
    "xinhuanet.com",
    "cctv.com",
    "gmw.cn",
    "stdaily.com",
    "stcn.com",
    "eastmoney.com",
    "huxiu.com",
    "ifanr.com",
    "pingwest.com",
    "tmtpost.com",
    "donews.com",
    "aijishu.com",
    "modb.pro",
}

DOMESTIC_HOST_SUFFIXES = (
    ".cn",
    ".com.cn",
    ".net.cn",
    ".org.cn",
    ".gov.cn",
    ".edu.cn",
    ".tw",
    ".hk",
    ".mo",
)

# Explicit international tech/news hosts (avoid mis-tagging).
INTERNATIONAL_HOSTS = {
    "techcrunch.com",
    "theverge.com",
    "venturebeat.com",
    "technologyreview.com",
    "arxiv.org",
    "openai.com",
    "anthropic.com",
    "deepmind.google",
    "reuters.com",
    "apnews.com",
    "bbc.co.uk",
    "bbc.com",
    "theguardian.com",
    "nytimes.com",
    "wsj.com",
    "bloomberg.com",
    "cnbc.com",
    "forbes.com",
    "wired.com",
    "arstechnica.com",
    "hnrss.org",
    "github.com",
    "google.com",
    "news.google.com",
    "npr.org",
    "sec.gov",
    "finance.yahoo.com",
}


def classify_region(item: Dict[str, Any]) -> str:
    """
    Return 'domestic' | 'international'.

    Priority: explicit region/locale tags → host lists → TLD → language heuristics → default international.
    """
    raw = str(item.get("region") or item.get("source_region") or "").strip().lower()
    if raw in {"domestic", "cn", "china", "zh", "zh-cn", "zh_cn"}:
        return "domestic"
    if raw in {"international", "global", "en", "us", "world"}:
        return "international"

    locale = str(item.get("locale") or item.get("google_locale") or item.get("language") or "").strip().lower()
    if locale.startswith("zh") or locale in {"cn", "zh-cn", "zh-hans"}:
        # Language alone is soft; still check host if clearly international.
        host = _item_host(item)
        if host and _is_international_host(host):
            return "international"
        if host and _is_domestic_host(host):
            return "domestic"
        if locale.startswith("zh"):
            return "domestic"

    host = _item_host(item)
    if host:
        if _is_domestic_host(host):
            return "domestic"
        if _is_international_host(host):
            return "international"
        # Unknown host: Chinese characters in title/source → lean domestic
        title = str(item.get("title") or "")
        source = str(item.get("source") or "")
        if _has_cjk(title) or _has_cjk(source):
            return "domestic"

    return "international"


def tag_item_region(item: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(item or {})
    region = classify_region(out)
    out["region"] = region
    return out


def balance_region_items(
    items: List[Dict[str, Any]],
    *,
    domestic_ratio: float = 0.5,
    limit: int | None = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    Soft quota: aim for domestic_ratio of the final cap, fill remainder from the other side.
    Preserves relative recency within each bucket.
    """
    tagged = [tag_item_region(item) for item in (items or [])]
    if not tagged:
        return [], {"domestic": 0, "international": 0, "total": 0, "target_ratio": domestic_ratio}

    ratio = _clamp_ratio(domestic_ratio)
    max_n = int(limit) if limit and int(limit) > 0 else len(tagged)
    max_n = max(1, min(max_n, len(tagged)))

    domestic = _sort_bucket([x for x in tagged if x.get("region") == "domestic"])
    international = _sort_bucket([x for x in tagged if x.get("region") != "domestic"])

    d_target = int(round(max_n * ratio))
    # Keep at least 1 slot for each side when both have content and limit >= 2.
    if max_n >= 2 and domestic and international:
        d_target = max(1, min(max_n - 1, d_target))
    i_target = max_n - d_target

    d_take = list(domestic[:d_target])
    i_take = list(international[:i_target])

    # If one side is short, fill from the other to still reach max_n.
    if len(d_take) + len(i_take) < max_n:
        used = {_item_key(x) for x in d_take + i_take}
        for item in domestic[d_target:] + international[i_target:]:
            if len(d_take) + len(i_take) >= max_n:
                break
            key = _item_key(item)
            if key in used:
                continue
            used.add(key)
            if item.get("region") == "domestic":
                d_take.append(item)
            else:
                i_take.append(item)

    # Interleave buckets so the feed mixes regions without destroying quotas.
    selected = _interleave_buckets(d_take, i_take)[:max_n]

    stats = {
        "domestic": sum(1 for x in selected if x.get("region") == "domestic"),
        "international": sum(1 for x in selected if x.get("region") != "domestic"),
        "total": len(selected),
        "target_ratio": ratio,
        "available_domestic": len(domestic),
        "available_international": len(international),
        "raw_total": len(tagged),
    }
    return selected, stats


def _interleave_buckets(left: List[Dict[str, Any]], right: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    i = j = 0
    while i < len(left) or j < len(right):
        if i < len(left):
            out.append(left[i])
            i += 1
        if j < len(right):
            out.append(right[j])
            j += 1
    return out


def region_policy_from_source_policy(source_policy: Dict[str, Any] | None) -> Dict[str, Any]:
    policy = dict(source_policy or {})
    enabled = policy.get("region_balance")
    if enabled is None:
        enabled = True
    if isinstance(enabled, str):
        enabled = enabled.strip().lower() in {"1", "true", "yes", "on"}
    ratio = policy.get("domestic_ratio")
    if ratio is None:
        # Accept 40/60 style keys.
        ratio = policy.get("cn_ratio", 0.5)
    try:
        ratio_f = float(ratio)
    except Exception:
        ratio_f = 0.5
    return {
        "enabled": bool(enabled),
        "domestic_ratio": _clamp_ratio(ratio_f),
    }


def _item_host(item: Dict[str, Any]) -> str:
    for key in ("url", "resolved_url", "original_url", "link", "source_url"):
        host = host_from_url(str(item.get(key) or ""))
        if host:
            return host.lower()
    source = str(item.get("source") or "").strip().lower()
    if source and "." in source and " " not in source:
        return source.lstrip("www.")
    return ""


def _is_domestic_host(host: str) -> bool:
    h = (host or "").lower().lstrip("www.")
    if not h:
        return False
    if h in DOMESTIC_HOSTS:
        return True
    for known in DOMESTIC_HOSTS:
        if h == known or h.endswith("." + known):
            return True
    return any(h.endswith(suffix) for suffix in DOMESTIC_HOST_SUFFIXES)


def _is_international_host(host: str) -> bool:
    h = (host or "").lower().lstrip("www.")
    if not h:
        return False
    if h in INTERNATIONAL_HOSTS:
        return True
    for known in INTERNATIONAL_HOSTS:
        if h == known or h.endswith("." + known):
            return True
    return False


def _has_cjk(text: str) -> bool:
    for ch in str(text or ""):
        if "\u4e00" <= ch <= "\u9fff":
            return True
    return False


def _clamp_ratio(value: float) -> float:
    try:
        num = float(value)
    except Exception:
        num = 0.5
    # Keep within 30%–70% so one side never fully starves when both exist.
    return max(0.3, min(0.7, num))


def _sort_bucket(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    def key(item: Dict[str, Any]):
        dt = parse_datetime_to_utc(str(item.get("published_at") or item.get("published") or ""))
        ts = dt.timestamp() if dt is not None else 0.0
        return (-ts, str(item.get("title") or ""))

    return sorted(items, key=key)


def _item_key(item: Dict[str, Any]) -> str:
    url = str(item.get("url") or item.get("link") or "").strip().lower()
    if url:
        return url
    return str(item.get("title") or "").strip().lower()
