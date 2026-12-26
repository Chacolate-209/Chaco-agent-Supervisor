"""主管场景测试：真实 process_task + 真实任务包，只替换模型与 CLI 执行。

每个用例是一段真实任务，而不是"断言它调了某个工具"：

1. 项目记忆介绍 PPT + 配套演讲稿 → 紧耦合，可落成一个任务包（不是按文件类型拆包）。
2. 简单问答 → 只回答，不建包、不派活。
3. 缺受众/页数 → 先一次问齐，不派活。
4. 继续同一个包 → 第二个请求复用 package_id，不再新建包。

模型用脚本化的 JSON 轨迹（模拟一次真实决策）；CLI 执行换成假执行，
但包创建、工作区解析、清单渲染、队列接口全部走真实代码。
"""

from __future__ import annotations

import json
import re
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.core import task_processor as task_processor_module
from server.app.core_tool.core.task_processor import TaskProcessor
from server.app.core_tool.delegate_agent.agent_threads import ConversationAgentStore
from server.app.core_tool.delegate_agent.service import DelegateAgentService
from server.app.core_tool.delegate_agent.task_packages import stable_task_package_store


def assert_true(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def _envelope(tool: str, **fields) -> str:
    return json.dumps({"tool": tool, **fields}, ensure_ascii=False)


class _ScriptedRouter:
    def __init__(self, envelopes):
        self.envelopes = [str(item) for item in envelopes]
        self.calls = 0

    def __call__(self, *args, **kwargs):
        index = min(self.calls, len(self.envelopes) - 1)
        self.calls += 1
        return self.envelopes[index]


@contextmanager
def _scenario_environment():
    """Temp conversation store + workspace, patched into the scheduler."""
    with tempfile.TemporaryDirectory() as temp_dir:
        root = Path(temp_dir)
        store = ConversationAgentStore(root / "conversations")
        workspace = root / "cli-workspace"
        conversation_id = "conv-scenario"
        store.set_conversation_workspace(conversation_id, str(workspace))
        service = DelegateAgentService()
        with (
            patch(
                "server.app.core_tool.delegate_agent.service.conversation_agent_store",
                store,
            ),
            patch(
                "server.app.core_tool.delegate_agent.agent_threads.conversation_agent_store",
                store,
            ),
        ):
            yield workspace, conversation_id, service


def _packages_in(workspace: Path):
    rows = []
    tasks_root = workspace / ".chaco" / "tasks"
    if not tasks_root.is_dir():
        return rows
    for package_dir in sorted(tasks_root.iterdir()):
        metadata_path = package_dir / "package.json"
        if metadata_path.is_file():
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            rows.append({"dir": package_dir, "metadata": metadata})
    return rows


def _fake_dispatch(service: DelegateAgentService, *, finalize: bool = True):
    """Create the real package, then fake the CLI result."""
    captured = []

    def run_sync(*, task, task_input, request=None, context=None, data_manager=None):
        request = dict(request or {})
        if str(request.get("operation") or "").strip().lower() == "audit":
            captured.append(
                {
                    "request": request,
                    "package": {},
                    "package_id": str(request.get("package_id") or ""),
                    "dir": "",
                }
            )
            return {
                "success": True,
                "message": "审计结论：needs_fix，缺少测试与验收说明。",
                "result": {
                    "operation": "audit",
                    "status": "needs_fix",
                    "issues": [{"severity": "high", "problem": "缺少测试", "fix": "补测试"}],
                    "checklist": [],
                },
            }
        package = service._prepare_delegate_task_package(
            task=task,
            task_input=task_input,
            mode="local_external",
            target="auto",
            reason="scenario",
            request_payload=request,
            runtime_context=dict(context or {}),
            data_manager=None,
        )
        captured.append(
            {
                "request": request,
                "package": dict(package.get("confirmed_task_package") or {}),
                "package_id": str(package.get("package_id") or ""),
                "dir": str(package.get("task_dir") or ""),
            }
        )
        if finalize:
            stable_task_package_store.finalize_turn(
                package_dir=package["task_dir"],
                turn_id=package["turn_id"],
                status="completed",
                result_payload={"message": "假 CLI 已完成初稿"},
            )
        return {
            "success": True,
            "message": f"已完成：{package.get('confirmed_task_package', {}).get('title')}（{package['package_id']}）",
            "result": {"data_block_ids": []},
        }

    return run_sync, captured


def _run_turn(processor, *, user_text, envelopes, service, router=None, dispatch=None):
    router = router or _ScriptedRouter(envelopes)
    dispatch = dispatch or _fake_dispatch(service)[0]
    rendered = []
    with (
        patch.object(task_processor_module, "Chat_llm_json", side_effect=router),
        patch.object(
            task_processor_module,
            "Chat_llm_raw",
            side_effect=lambda **kwargs: rendered.append(kwargs.get("prompt") or "") or "PPT 和演讲稿都已经生成。",
        ),
        patch(
            "server.app.core_tool.delegate_agent.service.delegate_agent_service.run_sync",
            side_effect=dispatch,
        ),
        patch.object(
            task_processor_module.message_cache_manager,
            "add_message",
            side_effect=lambda *args, **kwargs: None,
        ),
        patch(
            "server.app.core_tool.core.main_manager.history_manager.history_manager.add_dialogue",
            side_effect=lambda *args, **kwargs: None,
        ),
        patch(
            "server.app.core_tool.core.main_manager.session_entity_extractor.session_entity_extractor.add_user_message",
            side_effect=lambda *args, **kwargs: None,
        ),
        patch(
            "server.app.core_tool.core.main_manager.session_entity_extractor.session_entity_extractor.add_assistant_message",
            side_effect=lambda *args, **kwargs: None,
        ),
        patch(
            "server.app.core_tool.core.main_manager.session_entity_extractor.session_entity_extractor.schedule_conversation_flush",
            side_effect=lambda *args, **kwargs: None,
        ),
    ):
        processor.process_task(user_text, conversation_id="conv-scenario")
    return rendered


def test_ppt_and_speech_can_share_one_package() -> None:
    """A tightly coupled deck + speech is one outcome package, not two by file type."""
    with _scenario_environment() as (workspace, conversation_id, service):
        processor = TaskProcessor()
        dispatch, captured = _fake_dispatch(service)
        envelopes = [
            _envelope(
                "delegate_agent",
                operation="execute",
                agent="codex",
                think="同一成果：PPT 与配套演讲稿",
                query="根据资料生成项目记忆功能介绍 PPT 和配套演讲稿，PPT 10 页左右，讲稿约 1500 字",
                package={
                    "title": "项目记忆功能介绍材料",
                    "functional_scope": "项目记忆功能的对外介绍",
                    "user_goal": "产出可演示的介绍 PPT 与可直接照着讲的配套演讲稿",
                    "requirements": ["覆盖写入、检索与范围", "PPT 10 页左右", "讲稿约 1500 字"],
                    "materials": [],
                    "deliverables": ["pptx", "演讲稿 markdown"],
                    "success_criteria": ["PPT 结构完整可演示", "讲稿与 PPT 结构一致且可直接照读"],
                    "constraints": ["中文"],
                },
            ),
            _envelope(
                "final_answer",
                response_state="completed",
                content="PPT 与演讲稿已生成，都在会话工作区。",
            ),
        ]
        rendered = _run_turn(
            processor,
            user_text="做一个解析我们项目记忆功能的介绍 PPT，并配套演讲稿",
            envelopes=envelopes,
            service=service,
            dispatch=dispatch,
        )

        packages = _packages_in(workspace)
        assert_true(len(captured) == 1, f"should dispatch once, got {len(captured)}")
        assert_true(len(packages) == 1, f"expected one coupled package, got {[p['metadata'].get('title') for p in packages]}")
        metadata = packages[0]["metadata"]
        contract = metadata.get("contract") if isinstance(metadata.get("contract"), dict) else {}
        assert_true(
            {"pptx", "演讲稿 markdown"}.issubset(set(contract.get("deliverables") or [])),
            f"coupled package lost deliverables: {contract.get('deliverables')}",
        )
        assert_true(
            contract.get("functional_scope") == "项目记忆功能的对外介绍",
            f"functional_scope changed: {contract.get('functional_scope')}",
        )
        assert_true(bool(metadata.get("turns")), "package has no turn record")
        assert_true(
            packages[0]["dir"].parent == workspace / ".chaco" / "tasks",
            f"package is not under the conversation workspace: {packages[0]['dir']}",
        )
        assert_true(not captured[0]["request"].get("package_id"), "a new package must not carry package_id")
        assert_true(rendered, "final answer was not rendered")
        assert_true(str(processor.think_pool[-1].get("tool")) == "final_answer", "turn did not close with final_answer")


def test_simple_question_does_not_create_package() -> None:
    with _scenario_environment() as (workspace, conversation_id, service):
        processor = TaskProcessor()
        dispatch, captured = _fake_dispatch(service)
        _run_turn(
            processor,
            user_text="解释一下项目记忆和普通聊天的区别",
            envelopes=[
                _envelope(
                    "final_answer",
                    response_state="completed",
                    content="项目记忆跨会话保存事实，普通聊天只保留当前上下文。",
                )
            ],
            service=service,
            dispatch=dispatch,
        )
        assert_true(not captured, f"a chat question dispatched work: {captured}")
        assert_true(not _packages_in(workspace), "a chat question created a package")
        assert_true(len(processor.think_pool) == 1, f"expected one step, got {len(processor.think_pool)}")


def test_missing_information_is_asked_first() -> None:
    with _scenario_environment() as (workspace, conversation_id, service):
        processor = TaskProcessor()
        dispatch, captured = _fake_dispatch(service)
        _run_turn(
            processor,
            user_text="给项目记忆功能做个介绍 PPT",
            envelopes=[
                _envelope(
                    "final_answer",
                    response_state="needs_user_input",
                    content="做之前还缺两点：这份 PPT 给谁看（客户/内部新人），大概多少页？",
                )
            ],
            service=service,
            dispatch=dispatch,
        )
        assert_true(not captured, f"dispatched despite missing information: {captured}")
        assert_true(not _packages_in(workspace), "created a package before asking")
        assert_true(
            str(processor.think_pool[-1].get("outcome") or "").strip() != "",
            "clarification produced no response",
        )


def test_audit_needs_fix_triggers_same_package_fix() -> None:
    """审计给出 needs_fix 后，主管应自动在同一任务包里派修复轮。"""
    with _scenario_environment() as (workspace, conversation_id, service):
        processor = TaskProcessor()
        dispatch, captured = _fake_dispatch(service)

        def router(*args, **kwargs):
            step = len(processor.think_pool)
            if step == 0:
                return _envelope(
                    "delegate_agent",
                    operation="execute",
                    query="实现登录接口并补测试",
                    package={
                        "title": "登录接口",
                        "functional_scope": "认证与权限模块的登录接口",
                        "user_goal": "实现登录接口、测试与接口说明",
                        "materials": [],
                        "deliverables": ["接口代码", "测试", "接口说明"],
                        "success_criteria": ["登录成功/失败路径都有测试", "说明覆盖请求与响应"],
                        "constraints": [],
                    },
                )
            if step == 1:
                previous = str(processor.think_pool[-1].get("outcome") or "")
                found = re.search(r"（(pkg-[a-z0-9-]+)）", previous)
                package_id = found.group(1) if found else "pkg-missing"
                return _envelope(
                    "delegate_agent",
                    operation="audit",
                    package_id=package_id,
                    query="核对登录接口是否满足验收标准",
                )
            if step == 2:
                first = str(processor.think_pool[0].get("outcome") or "")
                found = re.search(r"（(pkg-[a-z0-9-]+)）", first)
                return _envelope(
                    "delegate_agent",
                    operation="execute",
                    package_id=found.group(1) if found else "pkg-missing",
                    query="按审计问题修复：补测试并补接口说明",
                )
            return _envelope(
                "final_answer",
                response_state="completed",
                content="登录接口已按审计意见修复，测试与说明已补齐。",
            )

        _run_turn(
            processor,
            user_text="实现登录接口，做完自己检查一下是否达标",
            envelopes=[],
            service=service,
            router=router,
            dispatch=dispatch,
        )

        assert_true(
            [str(item["request"].get("operation")) for item in captured] == ["execute", "audit", "execute"],
            f"unexpected dispatch order: {[item['request'].get('operation') for item in captured]}",
        )
        audit_call = captured[1]["request"]
        assert_true(bool(audit_call.get("audit_target")), "audit request lost its target package")
        assert_true(
            bool(audit_call["audit_target"].get("success_criteria")),
            "audit target lost the acceptance criteria",
        )
        assert_true(
            str(audit_call["audit_target"].get("module_workspace") or "") == str(workspace),
            "audit target is not bound to the project workspace",
        )
        assert_true(
            captured[2]["request"].get("package_id") == captured[1]["request"].get("package_id"),
            "fix turn did not go back to the audited package",
        )
        packages = _packages_in(workspace)
        assert_true(len(packages) == 1, f"audit/fix created a second package: {[p['metadata'].get('title') for p in packages]}")


def test_audit_session_is_global() -> None:
    """The whole system shares one fixed audit session, separate from executors."""
    from server.app.core_tool.delegate_agent.audit import audit_conversation_id

    assert_true(audit_conversation_id("conv-a") == audit_conversation_id("conv-b"), "audit session must be system-wide")
    assert_true(audit_conversation_id("conv-a") == "__auditor__:primary", "audit session id changed")
    assert_true(
        audit_conversation_id("conv-a") != "conv-a",
        "audit session must not reuse the executor conversation",
    )


def test_consult_block_is_first_and_opened() -> None:
    """咨询结果本轮应作为第一个资料块并默认打开（无需再 check）。"""
    processor = TaskProcessor()
    block_id = processor.data_manager.add_data(
        "建议：先收敛接口边界，再补鉴权与错误码。",
        data_type="consultation",
        source="test",
        metadata={"skip_llm_summary": True, "summary_override": "咨询建议：接口边界"},
    )
    processor._append_result_blocks_to_context(
        {"success": True, "result": {"operation": "consult", "data_block_ids": [block_id]}}
    )
    assert_true(
        processor._get_context_block_ids()[:1] == [block_id],
        f"consult block is not first: {processor._get_context_block_ids()}",
    )
    assert_true(
        block_id in processor._checked_context_block_ids,
        "consult block was not opened for this turn",
    )
    rendered = processor._render_checked_context_data(max_chars=4000)
    assert_true("先收敛接口边界" in rendered, "consult advice is missing from the checked context")


def test_continuation_reuses_package_id() -> None:
    with _scenario_environment() as (workspace, conversation_id, service):
        processor = TaskProcessor()
        dispatch, captured = _fake_dispatch(service)
        ids = []

        def router(*args, **kwargs):
            step = len(processor.think_pool)
            if step == 0:
                return _envelope(
                    "delegate_agent",
                    operation="execute",
                    query="先生成季报初稿",
                    package={
                        "title": "季度经营报告",
                        "functional_scope": "季度经营报告的撰写与修订",
                        "user_goal": "产出一份初稿",
                        "materials": [],
                        "deliverables": ["初稿"],
                        "success_criteria": ["可读"],
                        "constraints": [],
                    },
                )
            if step == 1:
                previous = str(processor.think_pool[-1].get("outcome") or "")
                found = re.search(r"（(pkg-[a-z0-9-]+)）", previous)
                package_id = found.group(1) if found else "pkg-missing"
                ids.append(package_id)
                return _envelope(
                    "delegate_agent",
                    operation="audit",
                    package_id=package_id,
                    query="检查初稿还缺什么",
                )
            if step == 2:
                return _envelope(
                    "delegate_agent",
                    operation="execute",
                    package_id=ids[0],
                    query="补上渠道数据",
                )
            return _envelope(
                "final_answer",
                response_state="completed",
                content="渠道数据已补进同一份季报；审计结论已一并返回。",
            )

        _run_turn(
            processor,
            user_text="先出季报初稿，再补上渠道数据",
            envelopes=[],
            service=service,
            router=router,
            dispatch=dispatch,
        )
        packages = _packages_in(workspace)
        assert_true(len(packages) == 1, f"continuation created a second package: {[p['metadata'].get('title') for p in packages]}")
        assert_true(len(captured) == 3, f"expected audit plus two executes, got {len(captured)}")
        assert_true(
            captured[1]["request"].get("operation") == "audit",
            "continuation did not audit before the second execute",
        )
        assert_true(
            captured[2]["request"].get("package_id") == packages[0]["metadata"].get("package_id"),
            "continuation did not reuse the package id",
        )
        assert_true(
            not captured[1]["request"].get("package"),
            "continuation must not resend the package body",
        )


def main() -> int:
    test_ppt_and_speech_can_share_one_package()
    test_simple_question_does_not_create_package()
    test_missing_information_is_asked_first()
    test_continuation_reuses_package_id()
    test_audit_needs_fix_triggers_same_package_fix()
    test_audit_session_is_global()
    test_consult_block_is_first_and_opened()
    print("supervisor scenario tests passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
