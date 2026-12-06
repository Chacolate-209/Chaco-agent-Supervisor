from __future__ import annotations

import base64
import html
import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict
from urllib.parse import parse_qs, quote, unquote, urlparse

import requests

from .storage import TopicNewsStorage, write_json
from .text_utils import host_from_url, isoformat_utc


DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; ChacoTopicNews/1.0; +https://localhost)",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}
BATCH_EXECUTE_ENDPOINT = "https://news.google.com/_/DotsSplashUi/data/batchexecute"
BATCH_EXECUTE_RPC_ID = "Fbv4je"


@dataclass
class URLResolution:
    original_url: str
    resolved_url: str = ""
    status: str = "unresolved"
    method: str = ""
    resolved_at: str = ""
    error: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class GoogleNewsURLResolver:
    def __init__(
        self,
        *,
        cache_path: str | Path | None = None,
        session: requests.Session | None = None,
        timeout_sec: int = 8,
    ) -> None:
        storage = TopicNewsStorage()
        self.cache_path = Path(cache_path) if cache_path is not None else storage.indexes_dir / "google_news_url_cache.json"
        self.session = session or requests.Session()
        self.timeout_sec = timeout_sec
        self._cache = self._load_cache()

    def resolve(self, url: str) -> URLResolution:
        original_url = str(url or "").strip()
        if not original_url:
            return URLResolution(original_url=original_url, status="missing_url")
        if not is_google_news_url(original_url):
            return URLResolution(
                original_url=original_url,
                resolved_url=original_url,
                status="not_google_news",
                method="passthrough",
                resolved_at=_now(),
            )

        cached = self._cache.get(original_url)
        if isinstance(cached, dict) and str(cached.get("status") or "") == "resolved":
            return URLResolution(
                original_url=str(cached.get("original_url") or original_url),
                resolved_url=str(cached.get("resolved_url") or ""),
                status=str(cached.get("status") or "unresolved"),
                method=str(cached.get("method") or "cache"),
                resolved_at=str(cached.get("resolved_at") or ""),
                error=str(cached.get("error") or ""),
            )

        resolution = self._resolve_uncached(original_url)
        self._cache[original_url] = resolution.to_dict()
        self._save_cache()
        return resolution

    def _resolve_uncached(self, original_url: str) -> URLResolution:
        extracted = _extract_query_target(original_url) or _decode_google_news_url(original_url)
        if extracted and not is_google_news_url(extracted):
            return URLResolution(
                original_url=original_url,
                resolved_url=extracted,
                status="resolved",
                method="decode",
                resolved_at=_now(),
            )

        batch_resolved = self._resolve_via_signed_batchexecute(original_url)
        if batch_resolved.resolved_url:
            return batch_resolved

        batch_resolved = self._resolve_via_batchexecute(original_url)
        if batch_resolved.resolved_url:
            return batch_resolved

        try:
            response = self.session.get(
                original_url,
                headers=DEFAULT_HEADERS,
                timeout=self.timeout_sec,
                allow_redirects=True,
            )
            final_url = str(getattr(response, "url", "") or "").strip()
            if final_url and not is_google_news_url(final_url):
                return URLResolution(
                    original_url=original_url,
                    resolved_url=final_url,
                    status="resolved",
                    method="redirect",
                    resolved_at=_now(),
                )
            return URLResolution(
                original_url=original_url,
                resolved_url="",
                status="unresolved",
                method="redirect",
                resolved_at=_now(),
            )
        except Exception as exc:
            return URLResolution(
                original_url=original_url,
                resolved_url="",
                status="failed",
                method="redirect",
                resolved_at=_now(),
                error=str(exc),
            )

    def _resolve_via_signed_batchexecute(self, original_url: str) -> URLResolution:
        token = _extract_google_news_token(original_url)
        if not token:
            return URLResolution(original_url=original_url, status="unresolved", method="signed_batchexecute", resolved_at=_now())
        try:
            params = self._get_decoding_params(token)
            signature = str(params.get("signature") or "")
            timestamp = str(params.get("timestamp") or "")
            if not signature or not timestamp:
                return URLResolution(original_url=original_url, status="unresolved", method="signed_batchexecute", resolved_at=_now())
            payload = [
                "Fbv4je",
                (
                    '["garturlreq",[["X","X",["X","X"],null,null,1,1,"US:en",null,1,'
                    'null,null,null,null,null,0,1],"X","X",1,[1,1,1],1,1,null,0,0,null,0],'
                    f'"{token}",{timestamp},"{signature}"]'
                ),
            ]
            response = self.session.post(
                BATCH_EXECUTE_ENDPOINT,
                headers={
                    **DEFAULT_HEADERS,
                    "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
                    "Referer": "https://news.google.com/",
                },
                data=f"f.req={quote(json.dumps([[payload]], separators=(',', ':')))}",
                timeout=self.timeout_sec,
            )
            response.raise_for_status()
            resolved_url = _extract_signed_batchexecute_url(response.text) or _extract_batchexecute_url(response.text)
            if resolved_url and not is_google_news_url(resolved_url):
                return URLResolution(
                    original_url=original_url,
                    resolved_url=resolved_url,
                    status="resolved",
                    method="signed_batchexecute",
                    resolved_at=_now(),
                )
            return URLResolution(original_url=original_url, status="unresolved", method="signed_batchexecute", resolved_at=_now())
        except Exception as exc:
            return URLResolution(
                original_url=original_url,
                status="failed",
                method="signed_batchexecute",
                resolved_at=_now(),
                error=str(exc),
            )

    def _get_decoding_params(self, token: str) -> Dict[str, str]:
        for path in ("articles", "rss/articles"):
            response = self.session.get(
                f"https://news.google.com/{path}/{token}",
                headers=DEFAULT_HEADERS,
                timeout=self.timeout_sec,
            )
            response.raise_for_status()
            params = _extract_decoding_params(response.text)
            if params.get("signature") and params.get("timestamp"):
                return params
        return {}

    def _resolve_via_batchexecute(self, original_url: str) -> URLResolution:
        token = _extract_google_news_token(original_url)
        if not token:
            return URLResolution(original_url=original_url, status="unresolved", method="batchexecute", resolved_at=_now())
        payload = [[["Fbv4je", f'["garturlreq",[[["en-US","US",["FINANCE_TOP_INDICES","WEB_TEST_1_0_0"],null,null,1,1,"US:en",null,180,null,null,null,null,null,0,null,null,[1608992183,723341000]],"en-US","US",1,[2,3,4,8],1,0,"655000234",0,0,null,0],"{token}"]', None, "generic"]]]
        try:
            response = self.session.post(
                BATCH_EXECUTE_ENDPOINT,
                params={"rpcids": BATCH_EXECUTE_RPC_ID},
                data={"f.req": json.dumps(payload, separators=(",", ":"))},
                headers={
                    **DEFAULT_HEADERS,
                    "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
                    "Referer": "https://news.google.com/",
                },
                timeout=self.timeout_sec,
            )
            response.raise_for_status()
            resolved_url = _extract_batchexecute_url(response.text)
            if resolved_url and not is_google_news_url(resolved_url):
                return URLResolution(
                    original_url=original_url,
                    resolved_url=resolved_url,
                    status="resolved",
                    method="batchexecute",
                    resolved_at=_now(),
                )
            return URLResolution(original_url=original_url, status="unresolved", method="batchexecute", resolved_at=_now())
        except Exception as exc:
            return URLResolution(
                original_url=original_url,
                status="failed",
                method="batchexecute",
                resolved_at=_now(),
                error=str(exc),
            )

    def _load_cache(self) -> Dict[str, Dict[str, Any]]:
        try:
            payload = json.loads(self.cache_path.read_text(encoding="utf-8"))
        except Exception:
            return {}
        entries = payload.get("entries") if isinstance(payload, dict) else {}
        return dict(entries or {})

    def _save_cache(self) -> None:
        write_json(self.cache_path, {"entries": self._cache})


def is_google_news_url(url: str) -> bool:
    host = host_from_url(str(url or ""))
    return host == "news.google.com" or host.endswith(".news.google.com")


def _extract_query_target(url: str) -> str:
    parsed = urlparse(str(url or ""))
    params = parse_qs(parsed.query)
    for key in ("url", "u", "q"):
        values = params.get(key) or []
        for value in values:
            text = unquote(str(value or "")).strip()
            if text.startswith("http"):
                return text
    return ""


def _decode_google_news_url(url: str) -> str:
    parsed = urlparse(str(url or ""))
    parts = [part for part in parsed.path.split("/") if part]
    encoded = ""
    for marker in ("articles", "read"):
        if marker in parts:
            idx = parts.index(marker)
            if idx + 1 < len(parts):
                encoded = parts[idx + 1]
                break
    if not encoded:
        return ""
    decoded = _urlsafe_b64decode(encoded)
    if not decoded:
        return ""
    text = decoded.decode("utf-8", errors="ignore")
    matches = re.findall(r"https?://[^\x00-\x20\"'<>\\]+", text)
    for match in matches:
        cleaned = match.strip().rstrip(").,;]")
        if cleaned and not is_google_news_url(cleaned):
            return cleaned
    return ""


def _extract_google_news_token(url: str) -> str:
    parsed = urlparse(str(url or ""))
    parts = [part for part in parsed.path.split("/") if part]
    for marker in ("articles", "read"):
        if marker in parts:
            idx = parts.index(marker)
            if idx + 1 < len(parts):
                return parts[idx + 1]
    return ""


def _extract_batchexecute_url(text: str) -> str:
    raw = str(text or "")
    marker = '\\"garturlres\\",\\"'
    idx = raw.find(marker)
    if idx >= 0:
        start = idx + len(marker)
        end = raw.find('\\"', start)
        if end > start:
            return _json_unescape(raw[start:end])
    matches = re.findall(r'https?://(?:\\.|[^"\\])+', raw)
    for match in matches:
        decoded = _json_unescape(match)
        if decoded and not is_google_news_url(decoded):
            return decoded.rstrip(").,;]")
    return ""


def _extract_decoding_params(text: str) -> Dict[str, str]:
    raw = str(text or "")
    signature = _extract_attr(raw, "data-n-a-sg")
    timestamp = _extract_attr(raw, "data-n-a-ts")
    return {"signature": signature, "timestamp": timestamp}


def _extract_attr(text: str, attr: str) -> str:
    match = re.search(rf'{re.escape(attr)}=["\']([^"\']+)["\']', text)
    if not match:
        return ""
    return html.unescape(match.group(1))


def _extract_signed_batchexecute_url(text: str) -> str:
    try:
        payload = json.loads(str(text or "").split("\n\n", 1)[1])
        rows = payload[:-2] if isinstance(payload, list) else []
        if rows and isinstance(rows[0], list) and len(rows[0]) >= 3:
            inner = json.loads(rows[0][2])
            if isinstance(inner, list) and len(inner) > 1:
                return str(inner[1] or "")
    except Exception:
        return ""
    return ""


def _json_unescape(value: str) -> str:
    text = str(value or "")
    try:
        return json.loads(f'"{text}"')
    except Exception:
        return text.replace("\\/", "/").replace('\\"', '"')


def _urlsafe_b64decode(value: str) -> bytes:
    raw = str(value or "").strip()
    if not raw:
        return b""
    padding = "=" * (-len(raw) % 4)
    try:
        return base64.urlsafe_b64decode((raw + padding).encode("ascii"))
    except Exception:
        return b""


def _now() -> str:
    return isoformat_utc(datetime.now(timezone.utc))
