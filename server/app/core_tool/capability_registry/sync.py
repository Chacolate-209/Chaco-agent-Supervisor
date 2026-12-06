"""Generate / refresh work-profile drafts from *local* sources only.

Excluded by design (do not add here without product decision):
- remote Worker inventory
- distributed-dev host inventory
- agent-workbench role entries in agents.json

Does not own tool enable switches (agent_toolkit enabled_tools).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Set

from .store import get_entry, normalize_capability_item, save_entry, utc_now

# Provider template drafts — user must confirm before auto-selection.
_CLI_TEMPLATES: Dict[str, Dict[str, Any]] = {
    "codex": {
        "title": "Codex CLI",
        "suitable_for": "本机代码修改、仓库内实现与调试、补丁落地、编程任务与脚本修复（草稿，请用户修改确认）",
        "not_suitable_for": "纯闲聊；无代码上下文的生活建议；纯文档/日报/通知类工作区整理（非编程）",
        "tags": ["coding", "shell", "repo"],
        "selection_group": "coding_agents",
        "preference_rank": 10,
        "risk_level": "workspace_write",
    },
    "claude": {
        "title": "Claude CLI",
        "suitable_for": "本机编程与代码审查、带 skills 的专项流程、需要会话续跑的开发任务（草稿，请用户修改确认）",
        "not_suitable_for": "未授权的系统级破坏操作",
        "tags": ["coding", "review", "skills"],
        "selection_group": "coding_agents",
        "preference_rank": 20,
        "risk_level": "workspace_write",
    },
    "opencode": {
        "title": "OpenCode CLI",
        "suitable_for": "本机 opencode 会话型编码任务（草稿，请用户修改确认）",
        "not_suitable_for": "未启用时不应自动选型",
        "tags": ["coding"],
        "selection_group": "coding_agents",
        "preference_rank": 30,
        "risk_level": "workspace_write",
    },
    "antigravity": {
        "title": "Antigravity CLI",
        "suitable_for": "本机沙箱内的编码、审查与命令行自动化任务（草稿，请用户修改确认）",
        "not_suitable_for": "未启用或未安装时不应自动选型",
        "tags": ["coding", "shell"],
        "selection_group": "coding_agents",
        "preference_rank": 40,
        "risk_level": "workspace_write",
    },
    "deepseek_harness": {
        "title": "DeepSeek Harness",
        "suitable_for": "使用 DeepSeek Harness headless profile 完成本机代码修改、Shell 与会话续跑任务（草稿，请用户修改确认）",
        "not_suitable_for": "需要人工批准越过工作区边界的操作；未配置 headless 凭据时不可用",
        "tags": ["coding", "shell", "headless"],
        "selection_group": "coding_agents",
        "preference_rank": 50,
        "risk_level": "workspace_write",
    },
    "qwen": {
        "title": "Qwen Code",
        "suitable_for": "本机代码实现、中文技术任务、仓库修改与可恢复的长任务（草稿，请用户按实际模型修改确认）",
        "not_suitable_for": "未安装、未登录或未启用时不应自动选型",
        "tags": ["coding", "chinese", "long_task"],
        "selection_group": "coding_agents",
        "preference_rank": 60,
        "risk_level": "workspace_write",
    },
    "github_copilot": {
        "title": "GitHub Copilot CLI",
        "suitable_for": "GitHub 仓库开发、代码说明、实现与审查任务（草稿，请用户按实际模型修改确认）",
        "not_suitable_for": "未登录 GitHub Copilot 或权限不足时不可用",
        "tags": ["coding", "github", "review"],
        "selection_group": "coding_agents",
        "preference_rank": 70,
        "risk_level": "workspace_write",
    },
    "cursor_agent": {
        "title": "Cursor Agent",
        "suitable_for": "仓库内代码实现、重构、调试与可恢复的 Cursor 会话任务（草稿，请用户按实际模型修改确认）",
        "not_suitable_for": "未安装、未登录或未启用时不应自动选型",
        "tags": ["coding", "refactor", "repo"],
        "selection_group": "coding_agents",
        "preference_rank": 80,
        "risk_level": "workspace_write",
    },
    "kiro": {
        "title": "Kiro CLI",
        "suitable_for": "规格驱动开发、代码实现、测试与长流程自动化（草稿，请用户按实际模型修改确认）",
        "not_suitable_for": "未配置 KIRO_API_KEY 或本机沙箱不可用时不可调度",
        "tags": ["coding", "spec", "automation"],
        "selection_group": "coding_agents",
        "preference_rank": 90,
        "risk_level": "workspace_write",
    },
}


def _merge_preserving_user_edits(existing: Optional[Dict[str, Any]], draft: Dict[str, Any]) -> Dict[str, Any]:
    if not existing:
        draft = dict(draft)
        draft.setdefault("draft_status", "draft")
        draft.setdefault("user_edited_fields", [])
        draft["last_scanned_at"] = utc_now()
        return draft

    edited: Set[str] = set(str(x) for x in (existing.get("user_edited_fields") or []))
    merged = dict(existing)

    # Always refresh scan timestamp and ref (invoke pointer only).
    merged["ref"] = draft.get("ref") or existing.get("ref") or {}
    merged["kind"] = draft.get("kind") or existing.get("kind")
    merged["last_scanned_at"] = utc_now()

    for field in (
        "title",
        "suitable_for",
        "not_suitable_for",
        "strengths",
        "limits",
        "tags",
        "selection_group",
        "preference_rank",
        "risk_level",
        "requires_confirmation",
    ):
        if field in edited:
            continue
        if field in draft:
            merged[field] = draft[field]

    # Merge capabilities: keep user description/enabled when edited via capabilities list handling.
    # Strategy: index existing by id; new ids appended; existing descriptions kept if non-empty user had them.
    existing_caps = {
        str(item.get("id") or "").lower(): dict(item)
        for item in (existing.get("capabilities") or [])
        if isinstance(item, dict) and str(item.get("id") or "").strip()
    }
    new_caps: List[Dict[str, Any]] = []
    seen: Set[str] = set()
    for item in draft.get("capabilities") or []:
        if not isinstance(item, dict):
            continue
        cap_id = str(item.get("id") or "").strip()
        if not cap_id:
            continue
        key = cap_id.lower()
        if key in seen:
            continue
        seen.add(key)
        prev = existing_caps.get(key)
        if prev:
            # Preserve user toggles / rewritten descriptions when present.
            if str(prev.get("description") or "").strip() and "capabilities" in edited:
                item = {**item, "description": prev.get("description"), "enabled": prev.get("enabled", True)}
            elif str(prev.get("description") or "").strip() and not str(item.get("description") or "").strip():
                item = {**item, "description": prev.get("description")}
            if "enabled" in prev and "capabilities" in edited:
                item["enabled"] = prev.get("enabled")
        new_caps.append(item)
    # Keep user-only manual caps not in draft scan when capabilities were user-edited.
    if "capabilities" in edited:
        for key, prev in existing_caps.items():
            if key in seen:
                continue
            if str(prev.get("source") or "") == "manual":
                new_caps.append(prev)
                seen.add(key)
    merged["capabilities"] = new_caps
    # Never auto-promote to confirmed.
    if merged.get("draft_status") not in {"confirmed", "rejected", "draft"}:
        merged["draft_status"] = "draft"
    return merged


def _cli_skill_capabilities(provider_name: str, provider_cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    try:
        from server.app.core_tool.delegate_agent.provider_skills import build_provider_skill_profiles
    except Exception:
        return []
    briefs = build_provider_skill_profiles(provider_name, provider_cfg) or []
    out: List[Dict[str, Any]] = []
    for item in briefs:
        if not isinstance(item, dict):
            continue
        cap = normalize_capability_item(
            {
                "id": item.get("id"),
                "name": item.get("name"),
                "description": item.get("summary") or item.get("description"),
                "source": f"cli_skill_{item.get('source') or 'fs'}",
                "enabled": True,
                "source_ref": f"provider:{provider_name}/skill:{item.get('id')}",
            }
        )
        if cap:
            out.append(cap)
    return out


def sync_cli_providers() -> List[str]:
    """Sync configured local CLI agents."""
    from server.app.core_tool.delegate_agent.config import DelegateAgentConfigStore

    cfg = DelegateAgentConfigStore().load()
    providers = cfg.get("providers") if isinstance(cfg.get("providers"), dict) else {}
    touched: List[str] = []
    rank_base = 10
    for name, provider_cfg in providers.items():
        if not isinstance(provider_cfg, dict):
            continue
        provider_name = str(name or "").strip()
        if not provider_name:
            continue
        template = dict(_CLI_TEMPLATES.get(provider_name) or {
            "title": provider_name,
            "suitable_for": f"本机外部智能体 {provider_name}（草稿，请填写适合的工作类型）",
            "not_suitable_for": "",
            "tags": ["coding"],
            "selection_group": "coding_agents",
            "preference_rank": rank_base,
            "risk_level": "workspace_write",
        })
        rank_base += 10
        caps = _cli_skill_capabilities(provider_name, provider_cfg)
        strengths = ""
        if caps:
            names = [str(c.get("name") or c.get("id")) for c in caps[:8]]
            strengths = "已挂 skills：" + "、".join(names)

        entry_id = f"cli.{provider_name}.local"
        draft = {
            "id": entry_id,
            "kind": "cli_agent",
            "title": template.get("title") or provider_name,
            "enabled": provider_cfg.get("enabled") is not False,
            "ref": {
                "backend": "delegate_agent",
                "target": provider_name,
                "resource_id": provider_name,
            },
            "suitable_for": template.get("suitable_for") or "",
            "not_suitable_for": template.get("not_suitable_for") or "",
            "strengths": strengths,
            "limits": "",
            "tags": list(template.get("tags") or []),
            "selection_group": template.get("selection_group") or "coding_agents",
            "preference_rank": int(template.get("preference_rank") or rank_base),
            "risk_level": template.get("risk_level") or "workspace_write",
            "requires_confirmation": False,
            "capabilities": caps,
            "draft_status": "draft",
            "notes": "Synced from local external_agents providers only.",
        }
        existing = get_entry(entry_id)
        merged = _merge_preserving_user_edits(existing, draft)
        # Reflect underlying enabled flag unless user locked enabled field.
        if "enabled" not in set(str(x) for x in (merged.get("user_edited_fields") or [])):
            merged["enabled"] = provider_cfg.get("enabled") is not False
        save_entry(merged)
        touched.append(entry_id)
    return touched


def sync_mcp_servers() -> List[str]:
    """MCP sync disabled; registry no longer feeds work profiles."""
    return []


def sync_toolkit_local_profile() -> List[str]:
    """Ensure the bounded Toolkit file profile exists."""
    entry_id = "toolkit.local"
    draft = {
        "id": entry_id,
        "kind": "toolkit_runtime",
        "title": "Toolkit 文件工具",
        "enabled": True,
        "ref": {
            "backend": "agent_toolkit",
            "target": "toolkit",
            "resource_id": "toolkit.local",
        },
        "suitable_for": (
            "在 Chaco 文件仓库内定位候选文件；在明确目录范围内定位电脑文件，"
            "并将选定文件复制或移动到工作区；完成工作区内简单写入、追加、局部替换和明确删除"
        ),
        "not_suitable_for": "代码、复杂文档、PPT、表格、设计、分析、研究或任何专业内容生产",
        "strengths": "仓库文件定位；受限范围的主机文件查找与搬运；简单工作区文件操作",
        "limits": "不是默认执行器；不扫描无边界目录；不把全仓库作为知识库",
        "tags": ["files", "warehouse", "transport", "toolkit"],
        "selection_group": "file_utility",
        "preference_rank": 100,
        "risk_level": "workspace_write",
        "requires_confirmation": False,
        "capabilities": [],
        "draft_status": "draft",
        "notes": "Bounded file utility; scheduler may select it for simple file work, never as the default executor.",
    }
    existing = get_entry(entry_id)
    merged = _merge_preserving_user_edits(existing, draft)
    if "enabled" not in set(str(x) for x in (merged.get("user_edited_fields") or [])):
        merged["enabled"] = True
    save_entry(merged)
    return [entry_id]


def sync_all(*, include_cli: bool = True, include_mcp: bool = False) -> Dict[str, Any]:
    """Refresh drafts from local sources. MCP sync is disabled."""
    _ = include_mcp
    result = {
        "cli_agent": [],
        "mcp_server": [],
        "toolkit_runtime": [],
        "excluded": ["remote_workers", "agents.json roles"],
        "scanned_at": utc_now(),
    }
    if include_cli:
        result["cli_agent"] = sync_cli_providers()
        result["toolkit_runtime"] = sync_toolkit_local_profile()
    # MCP teardown: never sync mcp_server entries.
    result["mcp_server"] = []
    return result
