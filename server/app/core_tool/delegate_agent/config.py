from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Dict, Iterable

from dotenv import load_dotenv

from server.app.core_tool.core.global_params import DATA_PATH
from server.app.runtime import get_env_path

from .providers import LOCAL_CLI_PROVIDERS, normalize_provider_id

ENV_PATH = get_env_path()


def normalize_provider_role_tags(value: Any, *, limit: int = 6) -> list[str]:
    """Keep user-authored scheduler labels compact and prompt-safe."""
    if isinstance(value, str):
        value = [part.strip() for part in value.replace("，", ",").split(",")]
    if not isinstance(value, (list, tuple, set)):
        return []
    rows: list[str] = []
    seen: set[str] = set()
    for item in value:
        text = " ".join(str(item or "").strip().split())[:20]
        key = text.lower()
        if not text or key in seen:
            continue
        seen.add(key)
        rows.append(text)
        if len(rows) >= max(1, int(limit or 6)):
            break
    return rows


def normalize_schedulable_providers(
    value: Any,
    *,
    fallback: Iterable[str] | None = None,
) -> list[str]:
    """Normalize the one global supervisor scheduling/consultation allow-list."""
    if isinstance(value, str):
        value = [part.strip() for part in value.replace("，", ",").split(",")]
    source = value if isinstance(value, (list, tuple, set)) else list(fallback or ())
    rows: list[str] = []
    for item in source:
        provider = normalize_provider_id(item)
        if provider not in LOCAL_CLI_PROVIDERS or provider in rows:
            continue
        rows.append(provider)
    if rows:
        return rows
    for item in fallback or ("codex",):
        provider = normalize_provider_id(item)
        if provider in LOCAL_CLI_PROVIDERS:
            return [provider]
    return ["codex"]


def schedulable_provider_names(config: Dict[str, Any] | None) -> list[str]:
    """Enabled providers are schedulable: one switch, one meaning."""
    payload = config if isinstance(config, dict) else {}
    providers = payload.get("providers") if isinstance(payload.get("providers"), dict) else {}
    return [
        name
        for name in LOCAL_CLI_PROVIDERS
        if isinstance(providers.get(name), dict) and providers[name].get("enabled") is not False
    ]


def schedulable_provider_configs(config: Dict[str, Any] | None) -> Dict[str, Dict[str, Any]]:
    """Return only enabled providers allowed for supervisor dispatch/consultation."""
    payload = config if isinstance(config, dict) else {}
    providers = payload.get("providers") if isinstance(payload.get("providers"), dict) else {}
    allowed = set(schedulable_provider_names(payload))
    return {
        str(name): dict(provider)
        for name, provider in providers.items()
        if str(name) in allowed and isinstance(provider, dict) and provider.get("enabled") is not False
    }


def _normalize_builtin_provider_auth(provider_name: str, provider_cfg: Dict[str, Any]) -> None:
    """Keep built-in desktop CLIs on their native sign-in path.

    ``envFrom`` means "forward the variable when it exists".  Older saved
    configs copied the same values into ``requiredEnv`` and consequently
    blocked Codex/Claude before their executable could use its own logged-in
    session.  Required credentials for built-ins are owned by the current
    defaults; custom providers can still declare their own hard requirements.
    """
    default_cfg = DEFAULT_CONFIG.get("providers", {}).get(provider_name)
    if not isinstance(default_cfg, dict):
        return
    provider_cfg["requiredEnv"] = list(default_cfg.get("requiredEnv") or [])

DEFAULT_CONFIG: Dict[str, Any] = {
    "policy": {
        "enabled": True,
        "defaultMode": "local_first",
        "allowAutoForCode": True,
        "allowUserExplicitTargets": True,
        "executionProfile": "unattended_safe",
        "schedulableProviders": ["codex"],
        "auditProvider": "codex",
        "roleAuthorProvider": "codex",
    },
    "providers": {
        "codex": {
            "enabled": True,
            "model": "",
            "roleTags": [],
            "timeoutSec": 900,
            "workdir": "PROJECT",
            "commandTemplate": "codex exec --json --approve-for-me --add-dir {WORKSPACE_DIR} --add-dir {THREAD_DIR} {PROMPT_STDIN}",
            # Non-interactive resume (Codex CLI): codex exec resume <SESSION_ID> "prompt"
            "resumeCommandTemplate": "codex exec --json resume {SESSION_ID} - {PROMPT_STDIN}",
            "interactiveCommandTemplate": "codex resume {SESSION_ID}",
            "output": "jsonl",
            "envFrom": ["OPENAI_API_KEY"],
            "requiredEnv": [],
            "sessionStrategy": "native_resume",
            "unattendedMode": "safe",
            "skillsScanEnabled": True,
            "skillsIncludeSystem": False,
            "maxSkills": 20,
        },
        "claude": {
            "enabled": True,
            "model": "",
            "roleTags": [],
            "timeoutSec": 900,
            "workdir": "PROJECT",
            "commandTemplate": "claude -p {PROMPT_STDIN} --output-format stream-json --verbose --json-schema {SCHEMA} --permission-mode acceptEdits --permission-prompts none --add-dir {WORKSPACE_DIR} --add-dir {THREAD_DIR}",
            "resumeCommandTemplate": "claude -r {SESSION_ID} -p {PROMPT_STDIN} --output-format stream-json --verbose --permission-mode acceptEdits --permission-prompts none --add-dir {WORKSPACE_DIR} --add-dir {THREAD_DIR}",
            "interactiveCommandTemplate": "claude --resume {SESSION_ID}",
            "output": "jsonl",
            "envFrom": ["ANTHROPIC_API_KEY"],
            "requiredEnv": [],
            "sessionStrategy": "native_resume",
            "unattendedMode": "safe",
            # Keep normal coding tools available. ``--permission-prompts none``
            # plus the allow-list below approves routine work and fails closed
            # for everything else without waiting for a human terminal.
            "restrictedMode": False,
            "unattendedAllowedTools": [
                "Read",
                "Glob",
                "Grep",
                "Edit",
                "Write",
                "Bash(git status *)",
                "Bash(git diff *)",
                "Bash(git log *)",
                "Bash(git show *)",
                "Bash(git branch *)",
                "Bash(git rev-parse *)",
                "Bash(pytest *)",
                "Bash(py *)",
                "Bash(python *)",
                "Bash(python -m pytest *)",
                "Bash(python -m compileall *)",
                "Bash(npm test *)",
                "Bash(npm run *)",
                "Bash(npx *)",
                "Bash(pnpm test *)",
                "Bash(pnpm run *)",
                "Bash(yarn test *)",
                "Bash(yarn run *)",
                "Bash(node *)",
                "Bash(ruff *)",
                "Bash(black *)",
                "Bash(uv run *)",
                "Bash(go test *)",
                "Bash(go build *)",
                "Bash(cargo test *)",
                "Bash(cargo build *)",
                "Bash(dotnet test *)",
                "Bash(dotnet build *)",
                "Bash(mvn test *)",
                "Bash(mvn package *)",
                "Bash(gradlew test *)",
                "Bash(gradlew build *)"
            ],
            "skillsScanEnabled": True,
            "skillsIncludeSystem": False,
            "maxSkills": 20,
        },
        "antigravity": {
            "enabled": False,
            "model": "",
            "roleTags": [],
            "timeoutSec": 900,
            "workdir": "PROJECT",
            "commandTemplate": "agy --output-format stream-json --sandbox --add-dir {WORKSPACE_DIR} --print-timeout 15m -p {PROMPT}",
            "resumeCommandTemplate": "agy --conversation {SESSION_ID} --output-format stream-json --sandbox --add-dir {WORKSPACE_DIR} --print-timeout 15m -p {PROMPT}",
            "interactiveCommandTemplate": "agy --conversation {SESSION_ID}",
            "output": "jsonl",
            "envFrom": ["GEMINI_API_KEY"],
            "requiredEnv": [],
            "sessionStrategy": "native_resume",
            "unattendedMode": "safe",
            # False: headless permission requests are soft-denied. Grant
            # normal workspace commands via AGY settings.json allow rules.
            "allowFullAutoPermissions": False,
            "skillsScanEnabled": False,
            "skillsIncludeSystem": False,
            "maxSkills": 20,
        },
        "opencode": {
            "enabled": False,
            "model": "",
            "roleTags": [],
            "timeoutSec": 900,
            "workdir": "PROJECT",
            "commandTemplate": "opencode run --format json --auto {PROMPT}",
            "resumeCommandTemplate": "opencode run --format json --auto --session {SESSION_ID} {PROMPT}",
            "interactiveCommandTemplate": "opencode --session {SESSION_ID}",
            "sessionListCommandTemplate": "opencode session list --format json --max-count 5",
            "output": "jsonl",
            "envFrom": [],
            "requiredEnv": [],
            "sessionStrategy": "native_resume",
            "unattendedMode": "safe",
            "skillsScanEnabled": True,
            "skillsIncludeSystem": False,
            "maxSkills": 20,
        },
        "deepseek_harness": {
            "enabled": False,
            "model": "",
            "roleTags": [],
            "timeoutSec": 900,
            "workdir": "PROJECT",
            # DeepSeek Harness headless is one task per process.  Prompt text
            # is piped through stdin so long task packages never hit argv
            # limits or quoting differences between shells.
            "commandTemplate": "dsh --profile headless --json - {PROMPT_STDIN}",
            "resumeCommandTemplate": "dsh --profile headless --json --session-id {SESSION_ID} - {PROMPT_STDIN}",
            # The desktop bundle currently ships desktop/headless profiles but
            # no embeddable TUI profile. Background session resume still works.
            "interactiveCommandTemplate": "",
            "output": "jsonl",
            "envFrom": ["DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL", "DEEPSEEK_SEARCH_BASE_URL"],
            "requiredEnv": [],
            # Headless has a real durable session id and rejects an invalid
            # resume instead of silently creating an unrelated conversation.
            "sessionStrategy": "native_resume",
            "unattendedMode": "safe",
            # workspace-write permits ordinary work inside the selected
            # workspace. Headless has no live approval channel, so `never`
            # rejects operations that still require human escalation instead
            # of parking an invisible question.
            "permissionMode": "workspace-write",
            "approvalPolicy": "never",
            # Reuse an authenticated DeepSeek Harness Desktop account when no
            # DEEPSEEK_API_KEY was configured for Chaco. The generated
            # headless overlay only selects the account route; it never copies
            # the credential token into Chaco's data or logs.
            "preferDesktopAccount": True,
            "accountProvider": "deepseek-account",
            "accountModel": "deepseek-flash",
            "skillsScanEnabled": False,
            "skillsIncludeSystem": False,
            "maxSkills": 20,
        },
        "qwen": {
            "enabled": False,
            "model": "",
            "roleTags": [],
            "timeoutSec": 900,
            "workdir": "PROJECT",
            "commandTemplate": "qwen -p {PROMPT} --output-format stream-json --approval-mode auto --include-directories {THREAD_DIR}",
            "resumeCommandTemplate": "qwen --resume {SESSION_ID} -p {PROMPT} --output-format stream-json --approval-mode auto --include-directories {THREAD_DIR}",
            "interactiveCommandTemplate": "qwen --resume {SESSION_ID}",
            "sessionListCommandTemplate": "qwen sessions list --json --limit 20",
            "output": "jsonl",
            "envFrom": ["QWEN_API_KEY", "OPENAI_API_KEY", "DASHSCOPE_API_KEY"],
            "requiredEnv": [],
            "sessionStrategy": "native_resume",
            "unattendedMode": "safe",
            "requireSessionBinding": True,
            "skillsScanEnabled": True,
            "skillsIncludeSystem": False,
            "maxSkills": 20,
        },
        "hermes": {
            "enabled": False,
            "model": "",
            "roleTags": [],
            "timeoutSec": 900,
            "workdir": "PROJECT",
            "commandTemplate": "hermes chat --oneshot -q {PROMPT} --format stream-json",
            "resumeCommandTemplate": "hermes chat --resume {SESSION_ID} --oneshot -q {PROMPT} --format stream-json",
            "interactiveCommandTemplate": "hermes --tui --resume {SESSION_ID}",
            "output": "jsonl",
            "envFrom": ["HERMES_API_KEY", "OPENROUTER_API_KEY", "ANTHROPIC_API_KEY"],
            "requiredEnv": [],
            "sessionStrategy": "native_resume",
            "unattendedMode": "safe",
            "skillsScanEnabled": False,
            "skillsIncludeSystem": False,
            "maxSkills": 20,
        },
        "github_copilot": {
            "enabled": False,
            "model": "",
            "roleTags": [],
            "timeoutSec": 900,
            "workdir": "PROJECT",
            "commandTemplate": "copilot --session-id {SESSION_ID} --output-format=json --no-ask-user --assisted-approval -p {PROMPT}",
            "resumeCommandTemplate": "copilot --session-id {SESSION_ID} --output-format=json --no-ask-user --assisted-approval -p {PROMPT}",
            "interactiveCommandTemplate": "copilot --session-id {SESSION_ID}",
            "output": "jsonl",
            "envFrom": ["GITHUB_TOKEN", "GH_TOKEN", "COPILOT_GITHUB_TOKEN"],
            "requiredEnv": [],
            "sessionStrategy": "native_resume",
            "unattendedMode": "safe",
            "requireSessionBinding": True,
            "skillsScanEnabled": True,
            "skillsIncludeSystem": False,
            "maxSkills": 20,
        },
        "cursor_agent": {
            "enabled": False,
            "model": "",
            "roleTags": [],
            "timeoutSec": 900,
            "workdir": "PROJECT",
            "commandTemplate": "cursor-agent --print --force --output-format stream-json {PROMPT}",
            "resumeCommandTemplate": "cursor-agent --resume {SESSION_ID} --print --force --output-format stream-json {PROMPT}",
            "interactiveCommandTemplate": "cursor-agent --resume {SESSION_ID}",
            "output": "jsonl",
            "envFrom": ["CURSOR_API_KEY"],
            "requiredEnv": [],
            "sessionStrategy": "native_resume",
            "unattendedMode": "safe",
            "requireSessionBinding": True,
            "skillsScanEnabled": True,
            "skillsIncludeSystem": False,
            "maxSkills": 20,
        },
        "kiro": {
            "enabled": False,
            "model": "",
            "roleTags": [],
            "timeoutSec": 900,
            "workdir": "PROJECT",
            "commandTemplate": "kiro-cli chat --v3 --no-interactive --sandbox --trust-all-tools --output-format stream-json {PROMPT}",
            "resumeCommandTemplate": "kiro-cli chat --v3 --no-interactive --resume-id {SESSION_ID} --sandbox --trust-all-tools --output-format stream-json {PROMPT}",
            "interactiveCommandTemplate": "kiro-cli chat --resume-id {SESSION_ID}",
            "sessionListCommandTemplate": "kiro-cli chat --list-sessions --format json",
            "output": "jsonl",
            "envFrom": ["KIRO_API_KEY"],
            "requiredEnv": ["KIRO_API_KEY"],
            "sessionStrategy": "native_resume",
            "unattendedMode": "safe",
            "requireSessionBinding": True,
            "skillsScanEnabled": True,
            "skillsIncludeSystem": False,
            "maxSkills": 20,
        },
    },
    "device": {
        "deviceId": "local-chaco",
        "displayName": "Local Chaco",
        "siteName": "Local Site",
        "username": "",
        "description": "This computer runs the Chaco supervisor and local CLI agents.",
        "location": "",
        "owner": "",
        "purpose": "mixed",
        "tags": [],
    },
}


def _deep_copy_default() -> Dict[str, Any]:
    return copy.deepcopy(DEFAULT_CONFIG)


class DelegateAgentConfigStore:
    def __init__(self, path: Path | None = None) -> None:
        load_dotenv(ENV_PATH, override=False)
        base = Path(DATA_PATH).resolve() / "external_agents"
        self.path = (path or (base / "config.json")).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._ensure_default()

    def load(self) -> Dict[str, Any]:
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            payload = {}
        merged = self._merge_default(payload)
        if merged != payload:
            try:
                self.save(merged)
            except Exception:
                pass
        return merged

    def save(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        merged = self._merge_default(payload if isinstance(payload, dict) else {})
        self.path.write_text(
            json.dumps(merged, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return merged

    def _ensure_default(self) -> None:
        if self.path.exists():
            return
        self.save({})

    @staticmethod
    def _merge_default(payload: Dict[str, Any]) -> Dict[str, Any]:
        merged = _deep_copy_default()
        if not isinstance(payload, dict):
            return merged

        policy_value = payload.get("policy")
        if isinstance(policy_value, dict):
            merged["policy"].update(policy_value)
            # One-time migration from the former single-consultant setting.
            if "schedulableProviders" not in policy_value and policy_value.get("consultantProvider"):
                merged["policy"]["schedulableProviders"] = [policy_value.get("consultantProvider")]
        merged["policy"].pop("consultantProvider", None)
        role_author = normalize_provider_id(merged["policy"].get("roleAuthorProvider"))
        merged["policy"]["roleAuthorProvider"] = role_author if role_author in LOCAL_CLI_PROVIDERS else "codex"
        merged["policy"]["schedulableProviders"] = normalize_schedulable_providers(
            merged["policy"].get("schedulableProviders"),
            fallback=("codex",),
        )

        device_value = payload.get("device")
        if isinstance(device_value, dict):
            merged["device"].update(device_value)

        providers = payload.get("providers")
        if isinstance(providers, dict):
            for provider_name, provider_cfg in providers.items():
                if not isinstance(provider_cfg, dict):
                    continue
                base_cfg = merged["providers"].get(provider_name, {})
                if isinstance(base_cfg, dict):
                    base_cfg.update(provider_cfg)
                    base_cfg["roleTags"] = normalize_provider_role_tags(base_cfg.get("roleTags"))
                    merged["providers"][provider_name] = base_cfg
                else:
                    normalized_cfg = dict(provider_cfg)
                    normalized_cfg["roleTags"] = normalize_provider_role_tags(normalized_cfg.get("roleTags"))
                    merged["providers"][provider_name] = normalized_cfg
        for provider_cfg in merged["providers"].values():
            if isinstance(provider_cfg, dict):
                provider_cfg["roleTags"] = normalize_provider_role_tags(provider_cfg.get("roleTags"))
        for provider_name, provider_cfg in merged["providers"].items():
            if isinstance(provider_cfg, dict):
                _normalize_builtin_provider_auth(str(provider_name), provider_cfg)
        # Keep the stored list in sync with the one real switch (`enabled`), so
        # the settings page and the scheduler can never disagree.
        merged["policy"]["schedulableProviders"] = [
            name
            for name in LOCAL_CLI_PROVIDERS
            if isinstance(merged["providers"].get(name), dict)
            and merged["providers"][name].get("enabled") is not False
        ]
        return merged
