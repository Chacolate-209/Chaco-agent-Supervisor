from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse
from server.app.core_tool.core.global_params import DATA_PATH

logger = logging.getLogger(__name__)

_DATA_DIR = Path(DATA_PATH).resolve() / "browser"
_MEMORY_FILE = _DATA_DIR / "site_memory.json"
_MAX_TASK_HISTORY = 20


class SiteMemory:
    """站点记忆管理 — 记录已知网站信息，支持导航经验积累。"""

    def __init__(self, memory_file: Optional[Path] = None) -> None:
        self._file = memory_file or _MEMORY_FILE
        self._lock = threading.Lock()
        self._sites: List[Dict[str, Any]] = []
        self._loaded = False

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return
            if self._file.exists():
                try:
                    self._sites = json.loads(self._file.read_text(encoding="utf-8"))
                except Exception:
                    logger.warning("site_memory.json 读取失败，使用空列表")
                    self._sites = []
            self._loaded = True

    def _save(self) -> None:
        self._file.parent.mkdir(parents=True, exist_ok=True)
        self._file.write_text(
            json.dumps(self._sites, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    @staticmethod
    def _extract_domain(url: str) -> str:
        parsed = urlparse(url if "://" in url else f"https://{url}")
        domain = parsed.netloc or parsed.path.split("/")[0]
        if domain.startswith("www."):
            domain = domain[4:]
        return domain.lower()

    # ---- 查询 ----

    def list_all(self) -> List[Dict[str, Any]]:
        self._ensure_loaded()
        return list(self._sites)

    def find_by_url(self, url: str) -> Optional[Dict[str, Any]]:
        """根据 URL 或域名查找已知站点"""
        self._ensure_loaded()
        domain = self._extract_domain(url)
        if not domain:
            return None
        for site in self._sites:
            if self._extract_domain(site.get("url", "")) == domain:
                return site
        return None

    def find_by_name(self, name: str) -> Optional[Dict[str, Any]]:
        """根据名称模糊匹配站点"""
        self._ensure_loaded()
        name_lower = name.lower().strip()
        if not name_lower:
            return None
        for site in self._sites:
            site_name = str(site.get("name") or "").lower()
            if name_lower in site_name or site_name in name_lower:
                return site
        return None

    def find_by_tags(self, tags: List[str]) -> List[Dict[str, Any]]:
        """根据标签查找站点"""
        self._ensure_loaded()
        tag_set = {t.lower().strip() for t in tags if t.strip()}
        results = []
        for site in self._sites:
            site_tags = {str(t).lower() for t in (site.get("tags") or [])}
            if tag_set & site_tags:
                results.append(site)
        return results

    # ---- 写入 ----

    def add_site(
        self,
        *,
        url: str,
        name: str = "",
        tags: Optional[List[str]] = None,
        discovered_via: str = "manual",
        navigation_hints: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """添加新站点到记忆"""
        self._ensure_loaded()
        existing = self.find_by_url(url)
        if existing:
            return existing

        domain = self._extract_domain(url)
        site: Dict[str, Any] = {
            "site_id": f"{domain.replace('.', '-')}-{uuid.uuid4().hex[:6]}",
            "name": name or domain,
            "url": url if "://" in url else f"https://{url}",
            "domain": domain,
            "discovered_via": discovered_via,
            "discovered_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "last_visited": None,
            "visit_count": 0,
            "tags": list(tags or []),
            "login_required": False,
            "has_saved_session": False,
            "navigation_hints": dict(navigation_hints or {}),
            "task_history": [],
        }

        with self._lock:
            self._sites.append(site)
            self._save()
        return site

    def update(self, site_id: str, updates: Dict[str, Any]) -> bool:
        """更新站点信息"""
        self._ensure_loaded()
        with self._lock:
            for site in self._sites:
                if site.get("site_id") == site_id:
                    safe_keys = {
                        "name", "url", "tags", "login_required",
                        "navigation_hints", "has_saved_session",
                    }
                    for key in safe_keys:
                        if key in updates:
                            site[key] = updates[key]
                    self._save()
                    return True
        return False

    def delete(self, site_id: str) -> bool:
        """删除站点记忆"""
        self._ensure_loaded()
        with self._lock:
            before = len(self._sites)
            self._sites = [s for s in self._sites if s.get("site_id") != site_id]
            if len(self._sites) < before:
                self._save()
                return True
        return False

    def record_visit(
        self,
        url: str,
        *,
        task: str = "",
        result: str = "success",
        key_finding: str = "",
        navigation_hints: Optional[Dict[str, str]] = None,
    ) -> Optional[Dict[str, Any]]:
        """记录一次访问 — 更新 visit_count、last_visited、task_history、navigation_hints"""
        self._ensure_loaded()
        site = self.find_by_url(url)
        if not site:
            site = self.add_site(url=url, discovered_via="task_result")

        with self._lock:
            site["visit_count"] = (site.get("visit_count") or 0) + 1
            site["last_visited"] = time.strftime("%Y-%m-%dT%H:%M:%S")

            if task:
                history = site.get("task_history") or []
                history.append({
                    "task": task[:200],
                    "result": result,
                    "date": time.strftime("%Y-%m-%d"),
                    "key_finding": key_finding[:500],
                })
                site["task_history"] = history[-_MAX_TASK_HISTORY:]

            if navigation_hints:
                existing = site.get("navigation_hints") or {}
                existing.update(navigation_hints)
                site["navigation_hints"] = existing

            self._save()
        return site


# 单例
site_memory = SiteMemory()
