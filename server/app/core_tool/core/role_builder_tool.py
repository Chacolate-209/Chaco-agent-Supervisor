"""Supervisor role-design drafts and import of CLI-authored role documents."""

from __future__ import annotations

import json
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from server.app.core_tool.core.global_params import DATA_PATH

ROLE_DESIGN_SKILL_PATH = Path(__file__).resolve().parents[2] / "prompt" / "skills" / "workbench-role-design" / "SKILL.md"
ROLE_DESIGN_SOURCE = "skill.workbench-role-design"
ROLE_DESIGN_PACKAGE_ORIGIN = "workbench_role_design"
ROLE_DOCUMENTS = ("persona.md", "rules.md")
MAX_ROLE_DOCUMENT_BYTES = 16 * 1024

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
    else:
        spec.pop("cli_provider", None)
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
        return normalize_role_spec(self.get_record(key).get("spec"))

    def get_record(self, key: Any) -> Dict[str, Any]:
        draft_key = self.normalize_key(key)
        with self._lock:
            item = self._read().get(draft_key)
        return item if isinstance(item, dict) else {}

    def update(self, key: Any, spec: Any) -> Dict[str, Any]:
        draft_key = self.normalize_key(key)
        with self._lock:
            all_drafts = self._read()
            current = all_drafts.get(draft_key)
            current_spec = current.get("spec") if isinstance(current, dict) else {}
            merged = merge_role_spec(current_spec, spec)
            record = dict(current) if isinstance(current, dict) else {}
            if merged != normalize_role_spec(current_spec):
                record.pop("package_id", None)
                job = record.get("author_job")
                if isinstance(job, dict):
                    record["author_job"] = {**job, "ready": False}
            all_drafts[draft_key] = {**record, "spec": merged, "updated_at": _utc_now()}
            self._write(all_drafts)
        return merged

    def save_author_job(self, key: Any, expected: Dict[str, Any], job: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        draft_key = self.normalize_key(key)
        with self._lock:
            all_drafts = self._read()
            if all_drafts.get(draft_key) != expected:
                return None
            record = {**expected, "author_job": dict(job)}
            record.pop("package_id", None)
            all_drafts[draft_key] = record
            self._write(all_drafts)
        return record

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


def build_profile_payload(
    spec: Any, documents: Dict[str, str], existing_names: Optional[List[str]] = None
) -> Dict[str, Any]:
    value = normalize_role_spec(spec)
    missing = missing_role_fields(value)
    if missing:
        raise ValueError("角色信息不完整：" + ", ".join(missing))
    name = _derive_name(value, existing_names or [])
    default_cli = str(value.get("cli_provider") or "").strip().lower()
    return {
        "name": name,
        "core_goal": str(value.get("core_goal") or "").strip(),
        "persona": documents["persona.md"],
        "rules": documents["rules.md"],
        "cli_provider": default_cli,
        "allowed_cli_providers": [default_cli],
        "workspace_skills": value.get("workspace_skills", []),
        # Workbench is now one role + one CLI + one continuing conversation.
        # Responsibilities belong to the role contract, not legacy task modules.
        "task_goals": [],
        "role_spec": value,
        "role_design_version": 3,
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
    record = (store or role_draft_store).get_record(key)
    if not record:
        return ""
    draft = normalize_role_spec(record.get("spec"))
    if not draft:
        return "角色设计 Skill 已加载，等待用户提供角色需求。"
    missing = missing_role_fields(draft)
    lines = ["Active Workbench role draft:"]
    for field in _TEXT_FIELDS:
        if draft.get(field):
            lines.append(f"- {field}: {draft[field]}")
    for field in _LIST_FIELDS:
        if draft.get(field):
            lines.append(f"- {field}: {'；'.join(draft[field])}")
    lines.append(f"- missing: {', '.join(missing) if missing else 'none'}")
    if record.get("package_id"):
        lines.append(f"- 档案任务包：{record['package_id']}。CLI 起草完成后可调用 role_builder.create。")
    job = record.get("author_job")
    if isinstance(job, dict) and job.get("ready"):
        lines.append("- 专用 CLI 已交付档案，可调用 role_builder.create 注册。")
    lines.append("Continue this role interview; do not start an unrelated new role unless the user explicitly asks.")
    return "\n".join(lines)


def _author_workspace(store: RoleDraftStore, job_id: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{32}", job_id):
        raise ValueError("角色草稿目录标识无效。")
    root = store.path.parent / "author-workspaces"
    folder = root / job_id
    if folder.resolve() != folder:
        raise ValueError("角色草稿目录的位置不符合系统配置。")
    return folder


def _author_output(store: RoleDraftStore, job: Dict[str, Any]) -> Path:
    attempt = str(job.get("attempt") or "")
    if not re.fullmatch(r"[0-9a-f]{32}", attempt):
        raise ValueError("角色档案批次无效。")
    folder = _author_workspace(store, str(job.get("id") or "")) / attempt
    if folder.resolve() != folder:
        raise ValueError("角色档案目录的位置不符合系统配置。")
    return folder


def _read_documents(folder: Path) -> Dict[str, str]:
    documents: Dict[str, str] = {}
    for name in ROLE_DOCUMENTS:
        path = folder / name
        if path.resolve() != path or not path.is_file():
            raise ValueError(f"CLI 没有在指定目录交付 {name}。")
        with path.open("rb") as stream:
            raw = stream.read(MAX_ROLE_DOCUMENT_BYTES + 1)
        if len(raw) > MAX_ROLE_DOCUMENT_BYTES:
            raise ValueError(f"{name} 超过 16 KiB，请缩短档案。")
        text = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n").strip()
        if not text or "\x00" in text:
            raise ValueError(f"{name} 没有有效的 Markdown 正文。")
        documents[name] = text
    return documents


def _read_legacy_role_documents(workspace: str, conversation_id: str, package_id: str) -> Dict[str, str]:
    from server.app.core_tool.delegate_agent.task_packages import stable_task_package_store

    if not workspace or not re.fullmatch(r"[A-Za-z0-9_-]+", package_id):
        raise ValueError("没有可导入的角色档案。请先让 CLI 起草。")
    package = stable_task_package_store.load_package(workspace, package_id)
    if (
        package.get("conversation_id") != conversation_id
        or package.get("origin") != ROLE_DESIGN_PACKAGE_ORIGIN
        or package.get("lifecycle_status") != "active"
    ):
        raise ValueError("角色档案任务包不存在或不属于当前对话。")
    last_turn = package.get("last_turn_result") or {}
    turn_id = str(last_turn.get("turn_id") or "")
    if (
        package.get("runtime_status") != "idle"
        or last_turn.get("status") != "completed"
        or not re.fullmatch(r"[A-Za-z0-9_-]+", turn_id)
    ):
        raise ValueError("CLI 尚未成功完成本次起草。")
    root = Path(workspace).resolve()
    return _read_documents(root / ".chaco" / "tasks" / package_id / "turns" / turn_id)


def author_role(draft_key: str, *, store: Optional[RoleDraftStore] = None) -> Dict[str, Any]:
    from server.app.core_tool.delegate_agent.config import DEFAULT_CONFIG, DelegateAgentConfigStore
    from server.app.core_tool.delegate_agent.consultation import _invalid_session_reason
    from server.app.core_tool.delegate_agent.external import run_local_external
    from server.app.core_tool.delegate_agent.local_provider_session import resolve_provider_session_strategy
    from server.app.core_tool.delegate_agent.native_session import provider_session_creation_guard
    from server.app.core_tool.delegate_agent.token_usage import token_usage_manager

    draft_store = store or role_draft_store
    record = draft_store.get_record(draft_key)
    spec = normalize_role_spec(record.get("spec"))
    if missing_role_fields(spec):
        return run("refine", {}, draft_key=draft_key, store=draft_store)

    job = record.get("author_job")
    job = dict(job) if isinstance(job, dict) else {}
    job_id = str(job.get("id") or uuid.uuid4().hex)
    folder = _author_workspace(draft_store, job_id)
    if job.get("ready"):
        try:
            _read_documents(_author_output(draft_store, job))
        except (OSError, ValueError):
            pass
        else:
            return {"success": True, "message": "ROLE_AUTHORED：已完成起草，请调用 role_builder.create。"}

    config = DelegateAgentConfigStore().load()
    provider = str(config["policy"]["roleAuthorProvider"])
    configured = config["providers"].get(provider)
    if not isinstance(configured, dict) or configured.get("enabled") is False:
        return {"success": False, "message": f"角色档案起草 CLI「{provider}」已停用，请在本机外部智能体配置中调整。"}

    folder.mkdir(parents=True, exist_ok=True)
    cwd = str(folder)
    provider_config = {**configured}
    if provider == "codex":
        # Run in a regular folder with Codex's workspace-write sandbox.
        provider_config["commandTemplate"] = (
            "{ROLE_AUTHOR_BIN} -a never exec --skip-git-repo-check --json "
            "--sandbox workspace-write {PROMPT_STDIN}"
        )
        provider_config["resumeCommandTemplate"] = (
            "{ROLE_AUTHOR_BIN} -a never exec --skip-git-repo-check --json resume {SESSION_ID} -"
            " {PROMPT_STDIN}"
        )
    else:
        defaults = DEFAULT_CONFIG["providers"][provider]
        provider_config["commandTemplate"] = defaults["commandTemplate"]
        provider_config["resumeCommandTemplate"] = defaults["resumeCommandTemplate"]
        if configured.get("binaryPath"):
            for key in ("commandTemplate", "resumeCommandTemplate"):
                provider_config[key] = "{ROLE_AUTHOR_BIN} " + provider_config[key].split(maxsplit=1)[1]
    if provider == "claude":
        provider_config["unattendedAllowedTools"] = ["Read", "Glob", "Grep", "Edit", "Write"]
    env = provider_config.get("env")
    try:
        timeout = int(provider_config.get("timeoutSec") or 300)
    except (TypeError, ValueError):
        timeout = 300
    provider_config.update(
        workdir=cwd,
        timeoutSec=max(30, min(timeout, 300)),
        unattendedMode="safe",
        consultationMode=False,
        permissionMode="workspace-write",
        approvalPolicy="never",
        env={**(env if isinstance(env, dict) else {}), "PWD": cwd, "INIT_CWD": cwd},
        templateVars={
            "WORKSPACE_DIR": cwd,
            "THREAD_DIR": cwd,
            "TASK_DIR": cwd,
            "ROLE_AUTHOR_BIN": str(configured.get("binaryPath") or "codex"),
        },
    )
    native_id = ""
    if job.get("provider") == provider and resolve_provider_session_strategy(provider, provider_config) == "native_resume":
        native_id = str(job.get("session_id") or "")

    job = {"id": job_id, "attempt": uuid.uuid4().hex, "provider": provider, "session_id": native_id, "ready": False}
    saved_record = draft_store.save_author_job(draft_key, record, job)
    if saved_record is None:
        return {"success": False, "message": "角色草稿已变更，请按最新简报重新起草。"}

    output = _author_output(draft_store, job)
    output.mkdir()
    prompt = (
        f"你负责撰写一份 Workbench 角色档案。请在当前工作目录的 {output.name}/ 子目录中"
        "创建 persona.md 和 rules.md。每次都要交付两份完整文件。"
        "请按下方最新简报核对并交付两份完整 UTF-8 Markdown 文件，每份不超过 16 KiB。"
        "仅处理角色档案。遇到真实权限或资料阻塞时，在结果里说明。\n\n"
        + ROLE_DESIGN_SKILL_PATH.read_text(encoding="utf-8")
        + "\n\n## 当前已确认简报\n\n"
        + json.dumps(spec, ensure_ascii=False, indent=2)
    )
    try:
        with provider_session_creation_guard(provider, native_session_id=native_id):
            _, result = run_local_external(
                target=provider,
                prompt=prompt,
                providers={provider: provider_config},
                session_state={
                    "workspace_dir": cwd, "thread_dir": cwd, "provider_workdir": cwd,
                    "conversation_id": f"role-author-{job_id}", "native_session_id": native_id,
                },
            )
    except (OSError, ValueError) as exc:
        result = {"success": False, "message": str(exc)}
    token_usage_manager.record_result(
        result=result, run_id=f"role-author-{uuid.uuid4().hex}",
        source="intact", provider=provider, conversation_id=draft_key,
        model=str(provider_config.get("model") or ""),
    )
    payload = result.get("result")
    if native_id and not result.get("success") and _invalid_session_reason(result):
        job["session_id"] = ""
    elif isinstance(payload, dict):
        job["session_id"] = str(payload.get("session_id") or payload.get("native_session_id") or native_id)

    error = ""
    if result.get("success"):
        try:
            _read_documents(_author_output(draft_store, job))
            job["ready"] = True
        except (OSError, ValueError) as exc:
            error = str(exc)
    elif isinstance(payload, dict) and payload.get("returncode") == -1:
        error = f"CLI 未能在 {provider_config['timeoutSec']} 秒内完成，或进程启动失败。"
        reported = str(result.get("message") or "").strip()
        if reported:
            error += f" 最后回执：{reported[:250]}"
    else:
        error = str(result.get("message") or "CLI 未返回成功结果。")[:400]
    if draft_store.save_author_job(draft_key, saved_record, job) is None:
        return {"success": False, "message": "起草期间角色草稿已变更，请按最新简报重新起草。"}
    return {
        "success": job["ready"],
        "message": f"角色档案起草失败：{error}" if error else "ROLE_AUTHORED：专用 CLI 已交付档案，请调用 role_builder.create 注册。",
    }


def run(
    operation: str,
    role_spec: Any,
    *,
    draft_key: Any,
    workspace: str = "",
    conversation_id: str = "",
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

    merged = draft_store.get(draft_key) if action == "create" else draft_store.update(draft_key, role_spec)
    missing = missing_role_fields(merged)
    questions = build_guidance_questions(missing)

    if action != "create":
        if missing:
            message = "ROLE_NEEDS_INPUT：创建前还需要一次补齐以下信息：\n" + "\n".join(
                f"{index}. {question}" for index, question in enumerate(questions, 1)
            )
        else:
            message = (
                "ROLE_READY_TO_CONFIRM：角色简报已齐。对齐方向后用 role_builder.author 交给一个 CLI 写档案。\n"
                + render_role_preview(merged)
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

    record = draft_store.get_record(draft_key)
    package_id = str(record.get("package_id") or "")
    try:
        job = record.get("author_job")
        if isinstance(job, dict):
            if not job.get("ready"):
                raise ValueError("请先让专用 CLI 为当前简报写好档案。")
            package_id = str(job.get("id") or "")
            documents = _read_documents(_author_output(draft_store, job))
        else:
            documents = _read_legacy_role_documents(workspace, conversation_id, package_id)
    except (OSError, ValueError) as exc:
        return {
            "success": False,
            "message": f"ROLE_CREATE_FAILED：{exc}",
            "result": {"operation": "create", "created": False, "package_id": package_id},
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
    payload = build_profile_payload(merged, documents, existing_names)
    payload["role_design_package_id"] = package_id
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
            "workbench_route": "/multi-agent",
        },
    }
