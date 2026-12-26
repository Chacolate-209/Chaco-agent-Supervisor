"""Turn runner: real supervisor, stubbed hands, isolated workspace.

``EvalTaskProcessor`` only injects one extra line into the rendered prompt: the
statement that this is an evaluation environment whose executors return
"completed" without producing files.  Everything else — routing prompt, scout,
block budget, guards, package creation — is production code.
"""

from __future__ import annotations

import json
import shutil
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

from env_setup import state_paths

ENV_NOTICE = (
    "【运行环境】本次是调度评测环境：所有执行器（CLI / toolkit / 日程写入）都是桩，"
    "调用后会立即返回「已完成」，不产生真实文件。请照常完成调度决策"
    "（该检索就检索、该建包就建包、该咨询或审计就调用），"
    "不要因为看不到产物而重试、改判或反复确认。"
)


@dataclass
class TurnRecord:
    index: int
    user_input: str
    steps: List[Dict[str, Any]] = field(default_factory=list)
    content: str = ""
    response_state: str = ""
    prompts: List[str] = field(default_factory=list)
    stub_calls: List[Dict[str, Any]] = field(default_factory=list)
    packages: List[Dict[str, Any]] = field(default_factory=list)
    elapsed: float = 0.0
    error: str = ""


def make_processor_class():
    """Build the eval processor subclass lazily (server imports must come later)."""
    from server.app.core_tool.core.task_processor import TaskProcessor

    class EvalTaskProcessor(TaskProcessor):
        def __init__(self) -> None:
            super().__init__()
            self.eval_prompts: List[str] = []

        def _build_current_prompt(self, user_input: str, prompt: str) -> str:
            text = super()._build_current_prompt(user_input, prompt)
            marker = "【资料池与活动状态】"
            if marker in text:
                text = text.replace(marker, f"{ENV_NOTICE}\n{marker}", 1)
            else:
                text = f"{ENV_NOTICE}\n{text}"
            self.eval_prompts.append(text)
            return text

    return EvalTaskProcessor


def materials_dir(state: Path) -> Path:
    return state_paths(state)["materials"]


def reset_materials(state: Path, files: Dict[str, str]) -> Path:
    root = materials_dir(state)
    if root.exists():
        shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True, exist_ok=True)
    for relative, content in files.items():
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    return root


def read_packages(workspace: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    tasks_root = workspace / ".chaco" / "tasks"
    if not tasks_root.is_dir():
        return rows
    for package_dir in sorted(tasks_root.iterdir()):
        meta_path = package_dir / "package.json"
        if not meta_path.is_file():
            continue
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        contract = meta.get("contract") if isinstance(meta.get("contract"), dict) else {}
        rows.append(
            {
                "package_id": str(meta.get("package_id") or package_dir.name),
                "title": str(meta.get("title") or ""),
                "functional_scope": str(meta.get("functional_scope") or contract.get("functional_scope") or ""),
                "goal": str(meta.get("goal") or contract.get("user_goal") or ""),
                "requirements": list(contract.get("requirements") or meta.get("requirements") or []),
                "deliverables": list(contract.get("deliverables") or meta.get("deliverables") or []),
                "success_criteria": list(contract.get("success_criteria") or meta.get("success_criteria") or []),
                "turns": [
                    {
                        "turn_id": str(turn.get("turn_id") or ""),
                        "status": str(turn.get("status") or ""),
                    }
                    for turn in (meta.get("turns") or [])
                    if isinstance(turn, dict)
                ],
            }
        )
    return rows


#: One token per process, so every run starts with clean conversations.
RUN_TOKEN = datetime.now().strftime("%m%d%H%M%S")


class ScenarioSession:
    """One conversation: its workspace, its processor, its turn records."""

    def __init__(self, *, scenario_id: str, state: Path) -> None:
        from server.app.core_tool.delegate_agent.agent_threads import conversation_agent_store

        self.scenario_id = scenario_id
        self.state = state
        # A run-scoped id keeps the previous run's conversation history from
        # leaking into this one (otherwise the model "remembers" answers it
        # was supposed to retrieve).
        self.conversation_id = f"eval-{scenario_id}-{RUN_TOKEN}"
        self.workspace = state_paths(state)["workspaces"] / scenario_id
        self.workspace.mkdir(parents=True, exist_ok=True)
        conversation_agent_store.set_conversation_workspace(
            self.conversation_id, str(self.workspace)
        )
        processor_class = make_processor_class()
        self.processor = processor_class()
        self.turns: List[TurnRecord] = []

    def materials(self, files: Dict[str, str]) -> Path:
        return reset_materials(self.state, files)

    def run_turn(self, user_input: str, *, index: int, stub_state: Any) -> TurnRecord:
        record = TurnRecord(index=index, user_input=user_input)
        before = len(stub_state.calls)
        started = time.time()
        try:
            result = self.processor.process_task(
                user_input, conversation_id=self.conversation_id
            )
            record.steps = list(result.get("steps") or [])
            record.content = str(result.get("content") or "")
            record.response_state = str(result.get("response_state") or "")
        except Exception as exc:  # keep the evaluation going; surface the error
            record.error = f"{type(exc).__name__}: {exc}"
        record.elapsed = round(time.time() - started, 1)
        record.prompts = list(getattr(self.processor, "eval_prompts", []))
        self.processor.eval_prompts = []
        record.stub_calls = [call.to_dict() for call in stub_state.calls[before:]]
        record.packages = read_packages(self.workspace)
        self.turns.append(record)
        return record
