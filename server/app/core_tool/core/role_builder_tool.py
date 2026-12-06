"""Guided Workbench role creation for the supervisor.

The supervisor uses this module in two phases:

1. ``refine`` stores the facts already learned from the conversation and
   returns every still-blocking question in one response.
2. ``create`` validates the accumulated draft and creates a Workbench profile.

Drafts are keyed by conversation/session so a multi-turn interview does not
depend on the LLM keeping every earlier answer inside its short history window.
"""

from __future__ import annotations

import json
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from server.app.core_tool.core.global_params import DATA_PATH


_LIST_FIELDS = (
    "responsibilities",
    "workflow",
    "deliverables",
    "success_criteria",
    "boundaries",
    "task_examples",
    "dialogue_examples",
    "workspace_skills",
)
_TEXT_FIELDS = (
    "name",
    "identity",
    "core_goal",
    "working_style",
    "communication_style",
    "cli_provider",
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _text_list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        raw_items = re.split(r"[\n；;]+", value)
    elif isinstance(value, (list, tuple, set)):
        raw_items = list(value)
    else:
        raw_items = [value]
    output: List[str] = []
    seen: set[str] = set()
    for raw in raw_items:
        item = str(raw or "").strip().lstrip("-•0123456789.、 ").strip()
        if item and item not in seen:
            seen.add(item)
            output.append(item)
    return output


def normalize_role_spec(value: Any) -> Dict[str, Any]:
    raw = value if isinstance(value, dict) else {}
    spec: Dict[str, Any] = {}
    aliases = {
        "goal": "core_goal",
        "task": "core_goal",
        "tasks": "responsibilities",
        "duties": "responsibilities",
        "persona": "working_style",
        "behavior": "working_style",
        "behaviour": "working_style",
        "process": "workflow",
        "steps": "workflow",
        "outputs": "deliverables",
        "criteria": "success_criteria",
        "constraints": "boundaries",
        "examples": "task_examples",
        "conversation_examples": "dialogue_examples",
        "sample_dialogue": "dialogue_examples",
        "style": "communication_style",
        "speaking_style": "communication_style",
        "default_cli": "cli_provider",
    }
    expanded = dict(raw)
    for source, target in aliases.items():
        if target not in expanded and source in expanded:
            expanded[target] = expanded.get(source)
    for field in _TEXT_FIELDS:
        text = str(expanded.get(field) or "").strip()
        if text:
            spec[field] = text
    for field in _LIST_FIELDS:
        items = _text_list(expanded.get(field))
        if items:
            spec[field] = items
    from server.app.core_tool.agent_workbench._cli import normalize_allowed_cli_providers, normalize_cli_provider

    default_cli = normalize_cli_provider(spec.get("cli_provider"))
    if not default_cli:
        # Older drafts may still contain the former multi-CLI field. Workbench
        # roles now bind exactly one CLI, so only the first valid item is used.
        legacy_allowed = normalize_allowed_cli_providers(expanded.get("allowed_cli_providers"))
        default_cli = legacy_allowed[0] if legacy_allowed else ""
    if default_cli:
        spec["cli_provider"] = default_cli
    return spec


def merge_role_spec(current: Any, incoming: Any) -> Dict[str, Any]:
    merged = normalize_role_spec(current)
    update = normalize_role_spec(incoming)
    for field in _TEXT_FIELDS:
        if update.get(field):
            merged[field] = update[field]
    for field in _LIST_FIELDS:
        if update.get(field):
            # A new supervisor summary is authoritative. This also lets the
            # user correct an earlier answer instead of accumulating stale text.
            merged[field] = update[field]
    return merged


def missing_role_fields(spec: Any) -> List[str]:
    value = normalize_role_spec(spec)
    missing: List[str] = []
    if not value.get("core_goal"):
        missing.append("core_goal")
    if not value.get("responsibilities"):
        missing.append("responsibilities")
    if not (value.get("identity") or value.get("working_style")):
        missing.append("identity")
    if not (value.get("deliverables") or value.get("success_criteria")):
        missing.append("deliverables")
    if not value.get("cli_provider"):
        missing.append("cli_provider")
    return missing


def build_guidance_questions(missing: List[str]) -> List[str]:
    questions: List[str] = []
    if "core_goal" in missing:
        questions.append("这个角色长期替你解决什么问题？最重要的结果是什么？")
    if "responsibilities" in missing:
        questions.append("它会反复承接哪 2～5 类任务？可以顺手给一个典型指令。")
    if "identity" in missing:
        questions.append("它以什么身份与你配合？遇到需求含糊、资料不足或结果有风险时，具体会怎么做？")
    if "deliverables" in missing:
        questions.append("它通常交付什么，哪些检查通过才算做好？")
    if "cli_provider" in missing:
        questions.append("它固定使用哪个 CLI：Codex、Claude、OpenCode、Antigravity 还是 DeepSeek Harness？")
    return questions


class RoleDraftStore:
    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = Path(path or (Path(DATA_PATH) / "role_builder" / "drafts.json")).resolve()
        self._lock = threading.RLock()

    def _read(self) -> Dict[str, Any]:
        if not self.path.exists():
            return {}
        try:
            value = json.loads(self.path.read_text(encoding="utf-8"))
            return value if isinstance(value, dict) else {}
        except Exception:
            return {}

    def _write(self, value: Dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = self.path.with_suffix(self.path.suffix + ".tmp")
        temp_path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
        temp_path.replace(self.path)

    @staticmethod
    def normalize_key(value: Any) -> str:
        text = str(value or "").strip()
        return text or "default"

    def get(self, key: Any) -> Dict[str, Any]:
        draft_key = self.normalize_key(key)
        with self._lock:
            item = self._read().get(draft_key)
        if not isinstance(item, dict):
            return {}
        return normalize_role_spec(item.get("spec"))

    def update(self, key: Any, spec: Any) -> Dict[str, Any]:
        draft_key = self.normalize_key(key)
        with self._lock:
            all_drafts = self._read()
            current = all_drafts.get(draft_key)
            current_spec = current.get("spec") if isinstance(current, dict) else {}
            merged = merge_role_spec(current_spec, spec)
            all_drafts[draft_key] = {"spec": merged, "updated_at": _utc_now()}
            self._write(all_drafts)
        return merged

    def clear(self, key: Any) -> None:
        draft_key = self.normalize_key(key)
        with self._lock:
            all_drafts = self._read()
            if draft_key in all_drafts:
                all_drafts.pop(draft_key, None)
                self._write(all_drafts)


role_draft_store = RoleDraftStore()


def _derive_name(spec: Dict[str, Any], existing_names: List[str]) -> str:
    explicit = str(spec.get("name") or "").strip()
    if explicit:
        base = explicit
    else:
        goal = str(spec.get("core_goal") or "").strip()
        goal = re.sub(r"^(负责|用于|专门|帮助|协助)", "", goal).strip()
        base = re.split(r"[，。；;：:\n]", goal, maxsplit=1)[0].strip()[:12]
        base = f"{base or '自定义'}专员"
    if base not in existing_names:
        return base
    index = 2
    while f"{base}-{index}" in existing_names:
        index += 1
    return f"{base}-{index}"


def _bullets(items: Any, fallback: str = "") -> str:
    values = _text_list(items)
    if not values and fallback:
        values = [fallback]
    return "\n".join(f"- {item}" for item in values)


def _build_persona(spec: Dict[str, Any]) -> str:
    identity = str(spec.get("identity") or "面向用户的专业工作角色").strip()
    working_style = str(spec.get("working_style") or "先确认目标与材料，再给出可执行结果并自行校验").strip()
    communication = str(spec.get("communication_style") or "表达直接、自然，先讲结论，再说明必要依据").strip()
    return "\n".join(
        (
            f"身份：{identity}",
            f"工作表现：{working_style}",
            f"沟通方式：{communication}",
        )
    )


def _build_duties(spec: Dict[str, Any]) -> str:
    lines = [f"核心目标：{str(spec.get('core_goal') or '').strip()}", "", "固定职责："]
    lines.extend(f"- {item}" for item in spec.get("responsibilities", []))
    if spec.get("deliverables"):
        lines.extend(["", "常见交付：", *(f"- {item}" for item in spec.get("deliverables", []))])
    return "\n".join(lines).strip()


def _build_rules(spec: Dict[str, Any]) -> str:
    workflow = _bullets(
        spec.get("workflow"),
        "先确认目标、材料和验收口径；不影响结果的细节采用合理默认值并说明假设",
    )
    criteria = _bullets(spec.get("success_criteria"), "交付结果完整、可核验、可继续使用")
    boundaries = _bullets(spec.get("boundaries"), "不越过当前任务明确授权的范围")
    task_examples = _bullets(spec.get("task_examples"))
    dialogue_examples = _bullets(spec.get("dialogue_examples"))
    sections = [
        "# 工作规则",
        "",
        "## 执行流程",
        workflow,
        "",
        "## 交付检查",
        criteria,
        "",
        "## 边界",
        boundaries,
    ]
    if task_examples:
        sections.extend(["", "## 典型任务", task_examples])
    if dialogue_examples:
        sections.extend(["", "## 协作样例", dialogue_examples])
    sections.extend(
        [
            "",
            "## 避免失真",
            "- 用具体行动体现角色，不堆叠“专业、严谨、友好”等空泛形容词。",
            "- 不替用户编造业务事实；低风险空缺可作温和假设，高影响缺口一次问齐。",
            "- 不复述整份角色设定，直接按它工作。",
        ]
    )
    return "\n".join(part for part in sections if part is not None).strip()


def _build_system_prompt(name: str, spec: Dict[str, Any]) -> str:
    identity = str(spec.get("identity") or "专业工作角色").strip()
    working_style = str(spec.get("working_style") or "先理解目标，再执行并校验").strip()
    style = str(spec.get("communication_style") or "先讲结论，再补必要说明").strip()
    return (
        f"你是 Workbench 固定角色「{name}」。\n\n"
        f"身份定位：{identity}\n"
        f"核心目标：{spec.get('core_goal', '')}\n"
        f"行为准则：{working_style}\n"
        f"表达方式：{style}\n\n"
        "用具体行动体现角色，不复述或表演设定。开始工作前读取 .chaco/persona.md、"
        ".chaco/rules.md 及 files/ 中与本轮有关的材料；遇到会改变目标、交付物、"
        "权限或验收的信息缺口时一次问齐，其余细节采用合理默认并说明。"
    )


def build_profile_payload(spec: Any, existing_names: Optional[List[str]] = None) -> Dict[str, Any]:
    value = normalize_role_spec(spec)
    missing = missing_role_fields(value)
    if missing:
        raise ValueError("角色信息不完整：" + ", ".join(missing))
    name = _derive_name(value, existing_names or [])
    default_cli = str(value.get("cli_provider") or "").strip().lower()
    return {
        "name": name,
        "core_goal": str(value.get("core_goal") or "").strip(),
        "persona": _build_persona(value),
        "duties": _build_duties(value),
        "rules": _build_rules(value),
        "system_prompt": _build_system_prompt(name, value),
        "cli_provider": default_cli,
        "allowed_cli_providers": [default_cli],
        "workspace_skills": value.get("workspace_skills", []),
        # Workbench is now one role + one CLI + one continuing conversation.
        # Responsibilities belong to the role contract, not legacy task modules.
        "task_goals": [],
        "role_spec": value,
        "role_design_version": 2,
        "is_fixed_agent": True,
        "personality_trait": "active",
    }


def render_role_preview(spec: Any) -> str:
    value = normalize_role_spec(spec)
    name = str(value.get("name") or "（创建时自动命名）").strip()
    lines = [
        "角色草稿：",
        f"- 名称：{name}",
        f"- 身份：{value.get('identity') or '待从现有描述推定'}",
        f"- 核心目标：{value.get('core_goal') or '未填写'}",
    ]
    if value.get("responsibilities"):
        lines.append("- 主要职责：" + "；".join(value["responsibilities"][:5]))
    if value.get("working_style"):
        lines.append("- 工作表现：" + str(value["working_style"]))
    if value.get("communication_style"):
        lines.append("- 沟通方式：" + str(value["communication_style"]))
    if value.get("deliverables"):
        lines.append("- 常见交付：" + "；".join(value["deliverables"][:4]))
    if value.get("success_criteria"):
        lines.append("- 完成标准：" + "；".join(value["success_criteria"][:4]))
    if value.get("boundaries"):
        lines.append("- 边界：" + "；".join(value["boundaries"][:4]))
    lines.append(f"- 固定 CLI：{value.get('cli_provider') or '未选择'}")
    return "\n".join(lines)


def render_draft_context(key: Any, store: Optional[RoleDraftStore] = None) -> str:
    draft = (store or role_draft_store).get(key)
    if not draft:
        return ""
    missing = missing_role_fields(draft)
    lines = ["Active Workbench role draft:"]
    for field in _TEXT_FIELDS:
        if draft.get(field):
            lines.append(f"- {field}: {draft[field]}")
    for field in _LIST_FIELDS:
        if draft.get(field):
            lines.append(f"- {field}: {'；'.join(draft[field])}")
    lines.append(f"- missing: {', '.join(missing) if missing else 'none'}")
    lines.append("Continue this role interview; do not start an unrelated new role unless the user explicitly asks.")
    return "\n".join(lines)


def run(
    operation: str,
    role_spec: Any,
    *,
    draft_key: Any,
    service: Any = None,
    store: Optional[RoleDraftStore] = None,
) -> Dict[str, Any]:
    draft_store = store or role_draft_store
    action = str(operation or "refine").strip().lower()
    aliases = {"draft": "refine", "guide": "refine", "update": "refine", "save": "refine"}
    action = aliases.get(action, action)

    if action == "cancel":
        draft_store.clear(draft_key)
        return {
            "success": True,
            "message": "ROLE_DRAFT_CANCELLED：已取消本次角色创建。",
            "result": {"operation": "cancel", "cancelled": True},
        }
    if action in {"new", "restart", "reset"}:
        draft_store.clear(draft_key)
        action = "refine"

    merged = draft_store.update(draft_key, role_spec)
    missing = missing_role_fields(merged)
    questions = build_guidance_questions(missing)

    if action != "create":
        if missing:
            message = "ROLE_NEEDS_INPUT：创建前还需要一次补齐以下信息：\n" + "\n".join(
                f"{index}. {question}" for index, question in enumerate(questions, 1)
            )
        else:
            message = (
                "ROLE_READY_TO_CONFIRM：必要信息已齐全。请把下面的短草稿复述给用户确认；"
                "用户明确确认后再调用 role_builder.create。\n" + render_role_preview(merged)
            )
        return {
            "success": True,
            "message": message,
            "result": {
                "operation": "refine",
                "ready": not missing,
                "missing_fields": missing,
                "questions": questions,
                "draft": merged,
            },
        }

    if missing:
        return {
            "success": True,
            "message": "ROLE_NEEDS_INPUT：尚不能创建，请先向用户一次问齐：\n" + "\n".join(
                f"{index}. {question}" for index, question in enumerate(questions, 1)
            ),
            "result": {
                "operation": "create",
                "created": False,
                "ready": False,
                "missing_fields": missing,
                "questions": questions,
                "draft": merged,
            },
        }

    if service is None:
        from server.app.core_tool.agent_workbench.service import agent_workbench_service

        service = agent_workbench_service
    existing_profiles = service.list_profiles()
    existing_names = [
        str(item.get("name") or "").strip()
        for item in existing_profiles
        if isinstance(item, dict) and str(item.get("name") or "").strip()
    ]
    payload = build_profile_payload(merged, existing_names)
    try:
        profile = service.create_profile(payload)
    except Exception as exc:
        return {
            "success": False,
            "message": f"ROLE_CREATE_FAILED：Workbench 角色创建失败：{exc}",
            "result": {"operation": "create", "created": False, "draft": merged},
        }

    draft_store.clear(draft_key)
    return {
        "success": True,
        "message": (
            f"ROLE_CREATED：角色「{profile.get('name') or payload['name']}」已创建并写入 Workbench，"
            "现在可以直接选择并开始任务。"
        ),
        "result": {
            "operation": "create",
            "created": True,
            "profile": profile,
            "workbench_route": "/workbench",
        },
    }

