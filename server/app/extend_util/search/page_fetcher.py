import requests
from typing import Dict, Optional

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    )
}


def fetch_html(url: str, *, timeout: int = 10, headers: Optional[Dict[str, str]] = None) -> str:
    if not url:
        return ""
    try:
        response = requests.get(
            url,
            headers=headers or DEFAULT_HEADERS,
            timeout=timeout,
        )
        if response.status_code != 200:
            return ""
        return response.text or ""
    except Exception:
        return ""
