import hashlib
import json
from typing import Any, Dict, List, Optional

from server.app.core_tool.agent_toolkit.common.types import Tool
from server.app.core_tool.agent_toolkit.tool_profile_store import (
    get_tool_profile,
    list_tool_profile_summaries,
)
from server.app.core_tool.agent_toolkit.tools.base import ToolBase
from server.app.extend_util.search.paper_search_agent import paper_search_agent


class PaperSearchTool(ToolBase):
    SERVER = "paper_search"
    TOOL_NAME = "run"

    def __init__(
        self,
        config: Any,
        *,
        binding_config: Optional[Dict[str, Any]] = None,
        runtime_context: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(config)
        self.binding_config = dict(binding_config or {})
        self.runtime_context = dict(runtime_context or {})

    @classmethod
    def tool_key(cls) -> str:
        return f"{cls.SERVER}---{cls.TOOL_NAME}"

    async def connect(self) -> None:
        return None

    async def _get_tools_inner(self) -> Dict[str, Any]:
        profile_summaries = list_tool_profile_summaries(self.SERVER)
        profile_ids = [str(item.get("profile_id") or "").strip() for item in profile_summaries if str(item.get("profile_id") or "").strip()]
        selected_profile_id = str(self.binding_config.get("profile_id") or "").strip() or "default"
        profile_text = ", ".join(profile_ids[:8]) if profile_ids else "default"
        return {
            self.SERVER: [
                Tool(
                    tool_name=self.TOOL_NAME,
                    description=(
                        "检索论文并输出结构化候选结果。\n"
                        "优先查 Semantic Scholar，再补充 arXiv 元数据，返回 title / DOI / arXiv ID / pdf_url / download_ready。\n"
                        "优先用于：论文候选收集、下载前筛选、论文工作流中的检索环节。\n"
                        "不要用于：普通网页资讯搜索（改用 site_scoped_search---run）；真正下载 PDF（改用 downloader---download）。\n"
                        "query 必填；绑定 profile 会注入默认筛选策略、关键词偏好和输出偏好。\n"
                        f"当前绑定 profile: {selected_profile_id}\n"
                        f"可用 profiles: {profile_text}"
                    ),
                    parameters={
                        "type": "object",
                        "properties": {
                            "query": {"type": "string", "description": "论文主题、领域或检索关键词。"},
                            "profile_id": {
                                "type": "string",
                                "description": "可选。覆盖当前绑定的论文检索 profile。",
                            },
                            "max_results": {
                                "type": "integer",
                                "minimum": 1,
                                "maximum": 20,
                                "description": "返回的候选论文数量上限。",
                            },
                            "must_have_arxiv_id": {
                                "type": "boolean",
                                "description": "是否只保留带 arXiv ID 的论文。",
                            },
                            "prefer_open_access": {
                                "type": "boolean",
                                "description": "是否优先排序开放获取论文。",
                            },
                            "year_from": {
                                "type": "integer",
                                "minimum": 0,
                                "maximum": 2100,
                                "description": "仅保留该年份及之后的论文。",
                            },
                        },
                        "required": ["query"],
                        "additionalProperties": False,
                    },
                )
            ]
        }

    def _resolve_binding_config(self) -> Dict[str, Any]:
        return dict(self.binding_config)

    def _resolve_profile(self, profile_id: str) -> Optional[Dict[str, Any]]:
        resolved = get_tool_profile(self.SERVER, profile_id or "default")
        if resolved:
            return resolved
        if profile_id and profile_id != "default":
            return get_tool_profile(self.SERVER, "default")
        return None

    def _resolve_profile_bundle(self, runtime_profile_id: str = "") -> tuple[Optional[Dict[str, Any]], Dict[str, Any], str]:
        binding_config = self._resolve_binding_config()
        selected_profile_id = str(runtime_profile_id or binding_config.get("profile_id") or "").strip()
        if not selected_profile_id:
            selected_profile_id = "default"
        profile = self._resolve_profile(selected_profile_id)
        if not isinstance(profile, dict):
            return None, {}, f"tool profile not found: {selected_profile_id or 'default'}"

        effective_config = dict(profile.get("defaults") or {})
        effective_config.update(binding_config)
        effective_config["profile_id"] = str(profile.get("profile_id") or selected_profile_id or "default").strip()
        effective_config["profile_title"] = str(profile.get("title") or "").strip()
        effective_config["profile_description"] = str(profile.get("description") or "").strip()
        effective_config["profile_prompt_text"] = str(profile.get("prompt_text") or "").strip()
        return profile, effective_config, ""

    @staticmethod
    def _build_final_config(tool_args: dict, binding_config: Dict[str, Any]) -> Dict[str, Any]:
        config = dict(binding_config)
        if tool_args.get("profile_id"):
            config["profile_id"] = str(tool_args.get("profile_id") or "").strip()
        allow_runtime_override = bool(
            binding_config.get("allow_runtime_override")
            or binding_config.get("allow_runtime_config_override")
        )
        if allow_runtime_override:
            arg_config = tool_args.get("config") if isinstance(tool_args.get("config"), dict) else {}
            config.update(arg_config)
        for key in ("max_results", "must_have_arxiv_id", "prefer_open_access", "year_from", "fetch_limit", "query_hint"):
            if key in tool_args and tool_args.get(key) is not None:
                config[key] = tool_args.get(key)
        return config

    @staticmethod
    def _truncate_text(value: Any, *, limit: int = 180) -> str:
        text = str(value or "").strip()
        if len(text) <= limit:
            return text
        return text[:limit].rstrip() + "..."

    @classmethod
    def _compact_items(cls, items: Any, *, limit: int = 5) -> List[Dict[str, str]]:
        if not isinstance(items, list):
            return []
        out: List[Dict[str, str]] = []
        for item in items[:limit]:
            if not isinstance(item, dict):
                continue
            out.append(
                {
                    "title": cls._truncate_text(item.get("title"), limit=140),
                    "year": str(item.get("year") or "").strip(),
                    "doi": cls._truncate_text(item.get("doi"), limit=80),
                    "arxiv_id": cls._truncate_text(item.get("arxiv_id"), limit=40),
                    "priority": cls._truncate_text(item.get("priority"), limit=20),
                    "selection_rationale": cls._truncate_text(item.get("selection_rationale"), limit=120),
                    "pdf_url": cls._truncate_text(item.get("pdf_url"), limit=220),
                    "source": cls._truncate_text(item.get("source"), limit=60),
                }
            )
        return out

    @classmethod
    def _build_compact_text(
        cls,
        *,
        query: str,
        message: str,
        profile_id: str,
        result_count: int,
        download_ready_count: int,
        items: List[Dict[str, str]],
    ) -> str:
        lines = [
            "[paper-search-summary]",
            f"query: {query or 'unknown'}",
            f"status: {'ok' if result_count else 'no_result'}",
            f"profile_id: {profile_id or 'default'}",
            f"result_count: {result_count}",
            f"download_ready_count: {download_ready_count}",
        ]
        if message:
            lines.append(f"message: {cls._truncate_text(message, limit=220)}")
        if not items:
            lines.append("top_papers: none")
            return "\n".join(lines).strip()
        lines.append("top_papers:")
        for index, item in enumerate(items, start=1):
            lines.append(f"{index}. {item.get('title') or '(untitled)'}")
            if item.get("year"):
                lines.append(f"   - year: {item.get('year')}")
            if item.get("doi"):
                lines.append(f"   - doi: {item.get('doi')}")
            if item.get("arxiv_id"):
                lines.append(f"   - arxiv_id: {item.get('arxiv_id')}")
            if item.get("priority"):
                lines.append(f"   - priority: {item.get('priority')}")
            if item.get("selection_rationale"):
                lines.append(f"   - selection_rationale: {item.get('selection_rationale')}")
            if item.get("pdf_url"):
                lines.append(f"   - pdf_url: {item.get('pdf_url')}")
            if item.get("source"):
                lines.append(f"   - source: {item.get('source')}")
        return "\n".join(lines).strip()

    async def call_tool(self, server_name: str, *, tool_name: str, tool_args: dict) -> str:
        if tool_name != self.TOOL_NAME:
            return f"Unknown paper_search tool: {tool_name}"

        query = str(tool_args.get("query") or tool_args.get("task") or "").strip()
        if not query:
            return "query is required"

        runtime_profile_id = str(tool_args.get("profile_id") or "").strip()
        profile, binding_config, error = self._resolve_profile_bundle(runtime_profile_id)
        if error:
            return json.dumps({"success": False, "message": error}, ensure_ascii=False)
        if not isinstance(profile, dict):
            return json.dumps({"success": False, "message": "paper search profile is unavailable"}, ensure_ascii=False)

        final_config = self._build_final_config(tool_args=tool_args, binding_config=binding_config)
        profile_id = str(final_config.get("profile_id") or profile.get("profile_id") or "default").strip() or "default"
        context = dict(self.runtime_context)
        if isinstance(tool_args.get("context"), dict):
            context.update(tool_args.get("context") or {})
        context.setdefault("tool_profile_id", profile_id)
        context.setdefault("tool_profile_title", str(profile.get("title") or "").strip())

        result = paper_search_agent.run(
            task=query,
            context=context,
            config=final_config,
        )
        result_obj = result.get("result") if isinstance(result, dict) and isinstance(result.get("result"), dict) else {}
        block = result_obj.get("block") if isinstance(result_obj.get("block"), dict) else {}
        report_text = str(block.get("text") or "").strip()
        raw_items = result_obj.get("items") if isinstance(result_obj.get("items"), list) else []
        compact_items = self._compact_items(raw_items)
        message_line = str((result or {}).get("message") or "").strip()
        result_count = len(raw_items)
        download_ready_count = int(result_obj.get("download_ready_count") or 0)
        compact_text = self._build_compact_text(
            query=str(result_obj.get("query") or query).strip(),
            message=message_line,
            profile_id=profile_id,
            result_count=result_count,
            download_ready_count=download_ready_count,
            items=compact_items,
        )
        prompt_text = str(profile.get("prompt_text") or "").strip()
        prompt_hash = hashlib.sha1(prompt_text.encode("utf-8")).hexdigest()[:12] if prompt_text else ""
        return {
            "text": compact_text,
            "resources": [],
            "tool_kind": "paper_search",
            "success": bool(result.get("success")) if isinstance(result, dict) else False,
            "status": "ok" if result_count else "no_result",
            "message": message_line,
            "query": str(result_obj.get("query") or query).strip(),
            "profile_id": profile_id,
            "profile_title": str(profile.get("title") or "").strip(),
            "profile_prompt_hash": prompt_hash,
            "result_count": result_count,
            "download_ready_count": download_ready_count,
            "items": compact_items,
            "downloadable_pdf_urls": list(result_obj.get("downloadable_pdf_urls") or []),
            "full_report_text": report_text,
        }
