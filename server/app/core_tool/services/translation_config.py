from __future__ import annotations

import os
from pathlib import Path

from dotenv import dotenv_values
from server.app.runtime import get_env_path

ENV_PATH = get_env_path()
DEFAULT_BAIDU_TRANSLATE_BASE_URL = "https://api.fanyi.baidu.com/api/trans/vip/translate"


def _load_env_file_values() -> dict[str, str]:
    try:
        payload = dotenv_values(ENV_PATH)
    except Exception:
        payload = {}
    return {
        str(key): str(value).strip()
        for key, value in (payload or {}).items()
        if key and value is not None and str(value).strip()
    }


def get_baidu_translate_credentials() -> tuple[str, str, str]:
    env_file_values = _load_env_file_values()

    app_id = str(
        env_file_values.get("BAIDU_TRANSLATE_APP_ID")
        or env_file_values.get("BAIDU_APP_ID")
        or os.getenv("BAIDU_TRANSLATE_APP_ID")
        or os.getenv("BAIDU_APP_ID")
        or ""
    ).strip()
    secret_key = str(
        env_file_values.get("BAIDU_TRANSLATE_SECRET_KEY")
        or env_file_values.get("BAIDU_SECRET_KEY")
        or os.getenv("BAIDU_TRANSLATE_SECRET_KEY")
        or os.getenv("BAIDU_SECRET_KEY")
        or ""
    ).strip()
    endpoint = str(
        env_file_values.get("BAIDU_TRANSLATE_BASE_URL")
        or os.getenv("BAIDU_TRANSLATE_BASE_URL")
        or DEFAULT_BAIDU_TRANSLATE_BASE_URL
    ).strip()
    return app_id, secret_key, endpoint or DEFAULT_BAIDU_TRANSLATE_BASE_URL


def get_translation_service_status() -> dict:
    app_id, secret_key, endpoint = get_baidu_translate_credentials()
    missing_keys: list[str] = []
    if not app_id:
        missing_keys.append("BAIDU_TRANSLATE_APP_ID")
    if not secret_key:
        missing_keys.append("BAIDU_TRANSLATE_SECRET_KEY")

    return {
        "provider": "baidu",
        "configured": not missing_keys,
        "missing_keys": missing_keys,
        "endpoint": endpoint,
    }
