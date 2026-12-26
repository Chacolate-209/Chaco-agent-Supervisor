"""LLM vendor presets for the 系统模型 / 工具 LLM / 视觉 LLM settings.

Each preset knows the OpenAI-compatible Base URL to fill into the settings form
and where its model list can be discovered.  OpenCode exposes two gateways:

* ``opencode-go``  — the Go subscription plan (``zen/go`` catalogue);
* ``opencode-zen`` — the pay-as-you-go direct API (``zen`` catalogue).

Both return per-model API metadata, so only models that actually expose a
``chat-completions`` endpoint are offered to the OpenAI-SDK based clients.
"""

from __future__ import annotations

from typing import Any, Dict, List

import requests

# Tailscale / LAN endpoints and public vendor APIs must not pass through a
# Windows system proxy (Clash etc.).
_HTTP = requests.Session()
_HTTP.trust_env = False
_HTTP.proxies = {"http": None, "https": None}
_HTTP.headers["Connection"] = "close"


VENDORS: List[Dict[str, Any]] = [
    {
        "id": "opencode-go",
        "label": "OpenCode Go",
        "kind": "plan",
        "baseUrl": "https://opencode.ai/inference/go/openai/v1",
        "catalogUrl": "https://opencode.ai/zen/go/v1/models",
        "keyUrl": "https://opencode.ai/auth",
        "hint": "Go 订阅套餐：API Key 在 opencode.ai/auth 复制，按订阅额度调用。",
        "fallbackModels": [
            "deepseek-v4.1-flash",
            "deepseek-v4-pro",
            "glm-5.3",
            "glm-5.3-flash",
            "kimi-k3",
            "kimi-k3.1-pro",
            "minimax-m3.1-flash",
            "mimo-v2.6-flash",
        ],
    },
    {
        "id": "opencode-zen",
        "label": "OpenCode Zen",
        "kind": "direct",
        "baseUrl": "https://opencode.ai/inference/openai/v1",
        "catalogUrl": "https://opencode.ai/zen/v1/models",
        "keyUrl": "https://opencode.ai/auth",
        "hint": "直接 API（按量计费）：同一个 API Key，不走 Go 套餐额度。",
        "fallbackModels": [
            "deepseek-v4.1-flash",
            "deepseek-v4-pro",
            "glm-5.3",
            "kimi-k3",
            "qwen3.8-max",
            "minimax-m3",
        ],
    },
    {
        "id": "deepseek",
        "label": "DeepSeek",
        "kind": "direct",
        "baseUrl": "https://api.deepseek.com/v1",
        "keyUrl": "https://platform.deepseek.com/api_keys",
        "hint": "DeepSeek 官方 API。",
        "fallbackModels": ["deepseek-chat", "deepseek-reasoner"],
    },
    {
        "id": "openai",
        "label": "OpenAI",
        "kind": "direct",
        "baseUrl": "https://api.openai.com/v1",
        "keyUrl": "https://platform.openai.com/api-keys",
        "hint": "OpenAI 官方 API。",
        "fallbackModels": [],
    },
    {
        "id": "openrouter",
        "label": "OpenRouter",
        "kind": "direct",
        "baseUrl": "https://openrouter.ai/api/v1",
        "keyUrl": "https://openrouter.ai/keys",
        "hint": "一个 Key 调多家模型；模型 ID 形如 anthropic/claude-sonnet-4。",
        "fallbackModels": [],
    },
    {
        "id": "moonshot",
        "label": "Kimi（Moonshot）",
        "kind": "direct",
        "baseUrl": "https://api.moonshot.cn/v1",
        "keyUrl": "https://platform.moonshot.cn/console/api-keys",
        "hint": "月之暗面 Kimi 开放平台。",
        "fallbackModels": [],
    },
    {
        "id": "zhipu",
        "label": "智谱 GLM",
        "kind": "direct",
        "baseUrl": "https://open.bigmodel.cn/api/paas/v4",
        "keyUrl": "https://bigmodel.cn/usercenter/apikeys",
        "hint": "智谱开放平台（OpenAI 兼容接口）。",
        "fallbackModels": [],
    },
    {
        "id": "qwen",
        "label": "通义千问",
        "kind": "direct",
        "baseUrl": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "keyUrl": "https://bailian.console.aliyun.com/",
        "hint": "阿里云百炼 DashScope 兼容模式。",
        "fallbackModels": [],
    },
    {
        "id": "siliconflow",
        "label": "SiliconFlow",
        "kind": "direct",
        "baseUrl": "https://api.siliconflow.cn/v1",
        "keyUrl": "https://cloud.siliconflow.cn/account/ak",
        "hint": "硅基流动，聚合多家开源模型。",
        "fallbackModels": [],
    },
    {
        "id": "gemini",
        "label": "Gemini",
        "kind": "direct",
        "baseUrl": "https://generativelanguage.googleapis.com/v1beta/openai",
        "keyUrl": "https://aistudio.google.com/apikey",
        "hint": "Gemini 的 OpenAI 兼容端点。",
        "fallbackModels": [],
    },
    {
        "id": "xai",
        "label": "xAI Grok",
        "kind": "direct",
        "baseUrl": "https://api.x.ai/v1",
        "keyUrl": "https://console.x.ai/",
        "hint": "xAI 官方 API。",
        "fallbackModels": [],
    },
    {
        "id": "custom",
        "label": "自定义",
        "kind": "direct",
        "baseUrl": "",
        "keyUrl": "",
        "hint": "任意 OpenAI 兼容网关：自己填 Base URL 和模型名。",
        "fallbackModels": [],
    },
]

_BY_ID = {item["id"]: item for item in VENDORS}


def _public_vendor(item: Dict[str, Any]) -> Dict[str, Any]:
    return {key: item.get(key) for key in ("id", "label", "kind", "baseUrl", "keyUrl", "hint", "fallbackModels")}


def list_llm_vendors() -> List[Dict[str, Any]]:
    return [_public_vendor(item) for item in VENDORS]


def _model_rows_from_payload(payload: Any) -> List[Dict[str, str]]:
    rows: List[Dict[str, str]] = []
    if isinstance(payload, dict):
        data = payload.get("data")
        if data is None:
            data = payload.get("models")
        payload = data if isinstance(data, list) else []
    if not isinstance(payload, list):
        return rows
    for item in payload:
        if not isinstance(item, dict):
            continue
        raw_id = str(item.get("id") or item.get("name") or "").strip()
        if raw_id.startswith("models/"):
            raw_id = raw_id[len("models/"):]
        if not raw_id:
            continue
        rows.append({"id": raw_id, "name": str(item.get("name") or item.get("displayName") or raw_id)})
    return rows


def _opencode_models(vendor: Dict[str, Any]) -> List[Dict[str, str]]:
    """Models that expose an OpenAI-compatible chat-completions endpoint."""
    response = _HTTP.get(vendor["catalogUrl"], timeout=15)
    response.raise_for_status()
    payload = response.json()
    rows: List[Dict[str, str]] = []
    for item in payload.get("data") or []:
        if not isinstance(item, dict):
            continue
        api = item.get("api") if isinstance(item.get("api"), dict) else {}
        if "chat-completions" not in api:
            continue
        if str(item.get("type") or "chat") != "chat":
            continue
        model_id = str(item.get("id") or "").strip()
        if not model_id:
            continue
        rows.append({"id": model_id, "name": str(item.get("name") or model_id)})
    return rows


def fetch_vendor_models(vendor_id: str, *, api_key: str = "", base_url: str = "") -> Dict[str, Any]:
    """Return candidate models for one vendor, falling back to static hints."""
    vendor = _BY_ID.get(str(vendor_id or "").strip())
    if not vendor:
        return {"success": False, "error": "unknown_vendor"}
    fallback = [{"id": mid, "name": mid} for mid in (vendor.get("fallbackModels") or [])]
    resolved_base = str(base_url or vendor.get("baseUrl") or "").strip().rstrip("/")
    try:
        if vendor["id"] in {"opencode-go", "opencode-zen"}:
            rows = _opencode_models(vendor)
        else:
            url = str(vendor.get("catalogUrl") or "").strip() or (f"{resolved_base}/models" if resolved_base else "")
            if not url:
                return {"success": True, "vendor": vendor["id"], "baseUrl": resolved_base, "models": [], "source": "none"}
            headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
            response = _HTTP.get(url, headers=headers, timeout=15)
            response.raise_for_status()
            rows = _model_rows_from_payload(response.json())
        if not rows:
            return {"success": True, "vendor": vendor["id"], "baseUrl": resolved_base, "models": fallback, "source": "fallback"}
        return {"success": True, "vendor": vendor["id"], "baseUrl": resolved_base, "models": rows, "source": "live"}
    except Exception as exc:  # noqa: BLE001 - surfaced to the settings UI
        return {
            "success": bool(fallback),
            "vendor": vendor["id"],
            "baseUrl": resolved_base,
            "models": fallback,
            "source": "fallback",
            "warning": str(exc)[:200],
        }
