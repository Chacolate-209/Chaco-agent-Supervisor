from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from .site_memory import SiteMemory, site_memory as _default_memory

logger = logging.getLogger(__name__)

# 意图关键词映射
_LOGIN_MARKERS = ("登录", "login", "sign in", "signin", "登陆")
_SEARCH_MARKERS = ("搜索", "search", "查找", "find", "查询")
_PRODUCT_MARKERS = ("价格", "商品", "product", "price", "购买", "比价")
_FORM_MARKERS = ("填写", "表单", "form", "fill", "提交", "submit")

# URL 正则
_URL_RE = re.compile(r"https?://[^\s,，。）)]+|(?:www\.)[^\s,，。）)]+", re.IGNORECASE)

_KNOWN_SITE_HINTS: Dict[str, Dict[str, str]] = {
    "taobao.com": {
        "general": (
            "淘宝页面经常出现可关闭的登录弹窗或登录 iframe。"
            "先尝试关闭遮挡层，不要因为看到登录弹窗就立即结束任务。"
        ),
        "extract_product": (
            "淘宝搜索/商品页出现登录弹窗时，优先在弹窗右上角、左上角或 iframe 内寻找“关闭”或“X”。"
            "如果有多个遮挡层，逐个关闭；必要时先切到弹窗 iframe 再点关闭。"
            "关闭后再读取真实商品卡片中的标题和价格。"
            "只有连续多次尝试仍无法关闭时，才报告失败。"
        ),
        "search": (
            "如果淘宝搜索页出现登录遮罩，先关闭遮罩，再继续查看搜索结果和商品卡片。"
        ),
    },
}

_KNOWN_SITE_ALIASES: Dict[str, tuple[str, ...]] = {
    "taobao.com": ("淘宝", "taobao"),
}


class BrowserTaskRouter:
    """将高级意图转化为具体的浏览器任务，注入站点记忆。"""

    def __init__(self, memory: Optional[SiteMemory] = None) -> None:
        self.memory = memory or _default_memory

    def route(self, instruction: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        解析意图 → 查站点记忆 → 构建增强的任务参数。

        返回:
            {
                "instruction": 增强后的指令,
                "task_type": search/login/extract_product/fill_form/custom,
                "start_url": 起始URL（如果能确定）,
                "site": 匹配到的站点记忆 dict（可能为 None）,
                "memory_hit": bool,
            }
        """
        ctx = context or {}
        instruction = str(instruction or "").strip()
        if not instruction:
            return {"instruction": "", "task_type": "custom", "start_url": None, "site": None, "memory_hit": False}

        # 1. 提取 URL
        urls = _URL_RE.findall(instruction)
        explicit_url = urls[0] if urls else str(ctx.get("start_url") or "").strip() or None

        # 2. 推断意图
        task_type = self._infer_task_type(instruction)

        # 3. 查站点记忆
        site = None
        memory_hit = False

        if explicit_url:
            site = self.memory.find_by_url(explicit_url)
            if site:
                memory_hit = True
        if not site:
            site = self._fuzzy_match_site(instruction)
            if site:
                memory_hit = True
        if not site and explicit_url:
            site = self._build_builtin_site(explicit_url)
        if not site:
            site = self._match_builtin_site(instruction)

        if site:
            if not explicit_url:
                explicit_url = site.get("url")

        # 4. 增强指令
        enhanced = self._enhance_instruction(instruction, site, task_type)

        return {
            "instruction": enhanced,
            "task_type": task_type,
            "start_url": explicit_url,
            "site": site,
            "memory_hit": memory_hit,
        }

    @staticmethod
    def _infer_task_type(instruction: str) -> str:
        text = instruction.lower()
        if any(m in text for m in _LOGIN_MARKERS):
            return "login"
        if any(m in text for m in _PRODUCT_MARKERS):
            return "extract_product"
        if any(m in text for m in _FORM_MARKERS):
            return "fill_form"
        if any(m in text for m in _SEARCH_MARKERS):
            return "search"
        return "custom"

    def _fuzzy_match_site(self, instruction: str) -> Optional[Dict[str, Any]]:
        """从指令中尝试匹配已知站点名称"""
        text = instruction.lower()
        best: Optional[Dict[str, Any]] = None
        best_score = 0

        for site in self.memory.list_all():
            name = str(site.get("name") or "").lower()
            domain = str(site.get("domain") or "").lower()

            if name and len(name) >= 2 and name in text:
                score = len(name)
                if score > best_score:
                    best = site
                    best_score = score
            elif domain and domain.split(".")[0] in text:
                score = len(domain.split(".")[0])
                if score > best_score:
                    best = site
                    best_score = score

        return best

    @staticmethod
    def _domain_from_url(url: str) -> str:
        parsed = urlparse(url if "://" in url else f"https://{url}")
        domain = parsed.netloc or parsed.path.split("/")[0]
        if domain.startswith("www."):
            domain = domain[4:]
        return domain.lower()

    def _build_builtin_site(self, url: str) -> Optional[Dict[str, Any]]:
        domain = self._domain_from_url(url)
        if not domain:
            return None

        for known_domain, hints in _KNOWN_SITE_HINTS.items():
            if domain == known_domain or domain.endswith(f".{known_domain}"):
                normalized_url = url if "://" in url else f"https://{url}"
                return {
                    "name": domain,
                    "url": normalized_url,
                    "domain": domain,
                    "navigation_hints": dict(hints),
                    "_builtin": True,
                }
        return None

    def _match_builtin_site(self, instruction: str) -> Optional[Dict[str, Any]]:
        text = instruction.lower()
        for known_domain, aliases in _KNOWN_SITE_ALIASES.items():
            if any(alias.lower() in text for alias in aliases):
                url = f"https://{known_domain}"
                return {
                    "name": known_domain,
                    "url": url,
                    "domain": known_domain,
                    "navigation_hints": dict(_KNOWN_SITE_HINTS.get(known_domain) or {}),
                    "_builtin": True,
                }
        return None

    @staticmethod
    def _builtin_hints_for_site(site: Dict[str, Any]) -> Dict[str, str]:
        domain = str(site.get("domain") or "").lower()
        for known_domain, hints in _KNOWN_SITE_HINTS.items():
            if domain == known_domain or domain.endswith(f".{known_domain}"):
                return dict(hints)
        return {}

    @staticmethod
    def _enhance_instruction(
        instruction: str,
        site: Optional[Dict[str, Any]],
        task_type: str,
    ) -> str:
        """注入站点记忆中的导航经验到指令"""
        if not site:
            return instruction

        hints = dict(BrowserTaskRouter._builtin_hints_for_site(site))
        hints.update(site.get("navigation_hints") or {})
        relevant_hint = hints.get(task_type) or hints.get("general")

        parts = [instruction]

        if relevant_hint:
            parts.append(f"\n导航提示: {relevant_hint}")

        # 如果有历史成功任务，提供参考
        history = site.get("task_history") or []
        recent_success = [
            h for h in history[-5:]
            if h.get("result") == "success" and h.get("key_finding")
        ]
        if recent_success:
            parts.append("\n历史参考:")
            for h in recent_success[-2:]:
                parts.append(f"  - {h.get('task', '')}: {h.get('key_finding', '')}")

        return "\n".join(parts)


# 单例
task_router = BrowserTaskRouter()
