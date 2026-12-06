"""Focused checks for unattended local CLI execution safeguards."""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any, Dict


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.delegate_agent.adapters import antigravity_cli, claude_cli, codex_cli, deepseek_harness_cli, opencode_cli  # noqa: E402
from server.app.core_tool.delegate_agent.adapters.common import policy_block_reason, run_cli  # noqa: E402
from server.app.core_tool.delegate_agent.adapters.terminal_protocol import DialogueTerminalSink  # noqa: E402
from server.app.core_tool.delegate_agent import external  # noqa: E402
from server.app.core_tool.delegate_agent.agent_threads import normalize_agent_slot  # noqa: E402
from server.app.core_tool.delegate_agent.schedule import normalize_requested_target  # noqa: E402
from server.app.core_tool.delegate_agent.service import DelegateAgentService  # noqa: E402


def _assert(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def _fake_run_cli(**kwargs: Any) -> Dict[str, Any]:
    return {
        "success": True,
        "message": "ok",
        "stdout": "done",
        "stderr": "",
        "returncode": 0,
        "duration_ms": 1,
        "command_args": list(kwargs.get("command_args") or []),
    }


def test_closed_stdin_and_timeout() -> None:
    eof = run_cli(
        command_args=[sys.executable, "-c", "import sys; print(repr(sys.stdin.read()))"],
        timeout_sec=5,
        workdir="PROJECT",
    )
    _assert(eof["success"], f"EOF child failed: {eof}")
    _assert(eof["stdout"] == "''", f"stdin must be closed, got: {eof['stdout']!r}")

    started = time.monotonic()
    timed_out = run_cli(
        command_args=[sys.executable, "-c", "import time; time.sleep(30)"],
        timeout_sec=1,
        workdir="PROJECT",
    )
    _assert(not timed_out["success"] and timed_out["returncode"] == -1, timed_out)
    _assert(time.monotonic() - started < 8, f"timeout cleanup was too slow: {timed_out}")

    started = time.monotonic()
    prompted = run_cli(
        command_args=[
            sys.executable,
            "-c",
            "import time; print('Do you want to proceed? [y/N]', flush=True); time.sleep(30)",
        ],
        timeout_sec=20,
        workdir="PROJECT",
    )
    _assert(not prompted["success"] and prompted["returncode"] == -2, prompted)
    _assert(prompted.get("blocked_interactive_prompt") is True, prompted)
    _assert(time.monotonic() - started < 8, f"interactive prompt cleanup was too slow: {prompted}")

    started = time.monotonic()
    machine_prompted = run_cli(
        command_args=[
            sys.executable,
            "-c",
            (
                "import time; "
                "print('{\"type\":\"tool_call\",\"tool\":\"ask_user_question\"}', flush=True); "
                "time.sleep(30)"
            ),
        ],
        timeout_sec=20,
        workdir="PROJECT",
        abort_on_output=deepseek_harness_cli._machine_prompt_abort_reason,
    )
    _assert(not machine_prompted["success"] and machine_prompted["returncode"] == -3, machine_prompted)
    _assert(machine_prompted.get("blocked_machine_prompt") is True, machine_prompted)
    _assert(time.monotonic() - started < 8, f"machine prompt cleanup was too slow: {machine_prompted}")


def test_unattended_conversational_recovery() -> None:
    package = {"open_questions": []}
    needs_retry = DelegateAgentService._unattended_continuation_reason(
        {
            "success": True,
            "message": "请提供你偏好的文件名后我再继续。",
            "result": {"status": "completed"},
        },
        confirmed_pkg=package,
    )
    _assert(bool(needs_retry), "a delegated clarification should trigger one unattended continuation")

    policy_block = DelegateAgentService._unattended_continuation_reason(
        {
            "success": True,
            "message": "请确认权限",
            "result": {"status": "blocked_by_policy", "policy_reason": "permission denied"},
        },
        confirmed_pkg=package,
    )
    _assert(not policy_block, "policy failures must not be auto-approved by conversational recovery")

    dsh_question = DelegateAgentService._unattended_continuation_reason(
        {
            "success": False,
            "message": "DeepSeek Harness attempted ask_user_question during an unattended run.",
            "result": {
                "status": "needs_user_input",
                "blocked_machine_prompt": True,
                "machine_prompt_reason": "DeepSeek Harness requested interactive user input",
            },
        },
        confirmed_pkg=package,
    )
    _assert(dsh_question == "agent_called_blocking_user_question_tool", dsh_question)

    continuation = DelegateAgentService._build_unattended_continuation_prompt(
        original_prompt="original contract",
        previous_response="please provide a filename",
        reason=needs_retry,
    )
    _assert("Do not ask the user" in continuation, continuation)
    _assert("smallest reversible assumption" in continuation, continuation)


def test_provider_unattended_flags() -> None:
    old_codex_run, old_codex_capture = codex_cli.run_cli, codex_cli.capture_native_session_id
    old_claude_run, old_claude_capture = claude_cli.run_cli, claude_cli.capture_native_session_id
    old_opencode_run, old_opencode_capture = opencode_cli.run_cli, opencode_cli.capture_native_session_id
    old_agy_run, old_agy_capture = antigravity_cli.run_cli, antigravity_cli.capture_native_session_id
    codex_cli.run_cli = _fake_run_cli
    codex_cli.capture_native_session_id = lambda **_kwargs: {}
    claude_cli.run_cli = _fake_run_cli
    claude_cli.capture_native_session_id = lambda **_kwargs: {}
    opencode_cli.run_cli = _fake_run_cli
    opencode_cli.capture_native_session_id = lambda **_kwargs: {}
    antigravity_cli.run_cli = _fake_run_cli
    antigravity_cli.capture_native_session_id = lambda **_kwargs: {}
    try:
        codex_result = codex_cli.run_codex(
            prompt="write a small test",
            provider_cfg={
                "commandTemplate": "codex exec --sandbox workspace-write {PROMPT_STDIN}",
                "model": "gpt-test-codex",
            },
            session_state={},
        )
        codex_args = codex_result["result"]["command_args"]
        _assert("--approve-for-me" in codex_args, f"Codex unattended approval missing: {codex_args}")
        _assert("--json" in codex_args, f"Codex machine protocol missing: {codex_args}")
        _assert("--sandbox" not in codex_args, f"Codex has conflicting sandbox flag: {codex_args}")
        _assert(codex_args[codex_args.index("--model") + 1] == "gpt-test-codex", codex_args)

        claude_result = claude_cli.run_claude(
            prompt="write a small test",
            provider_cfg={
                "commandTemplate": "claude -p {PROMPT_STDIN} --output-format json",
                "restrictedMode": True,
                "unattendedAllowedTools": ["Read", "Bash(pytest *)"],
                "model": "sonnet",
            },
            session_state={},
        )
        claude_args = claude_result["result"]["command_args"]
        _assert("--permission-prompts" in claude_args and "none" in claude_args, claude_args)
        _assert("--restricted" in claude_args, claude_args)
        _assert("--allowedTools" in claude_args and "Bash(pytest *)" in claude_args, claude_args)
        _assert(claude_args[claude_args.index("--model") + 1] == "sonnet", claude_args)
        _assert(claude_args[claude_args.index("--output-format") + 1] == "stream-json", claude_args)
        _assert("--verbose" in claude_args, claude_args)

        opencode_result = opencode_cli.run_opencode(
            prompt="write a small test",
            provider_cfg={"commandTemplate": "opencode run {PROMPT}", "model": "vendor/model"},
            session_state={},
        )
        _assert("--auto" in opencode_result["result"]["command_args"], opencode_result)
        open_args = opencode_result["result"]["command_args"]
        _assert(open_args[open_args.index("--model") + 1] == "vendor/model", open_args)
        _assert(open_args[open_args.index("--format") + 1] == "json", open_args)

        antigravity_result = antigravity_cli.run_antigravity(
            prompt="write a small test",
            provider_cfg={
                "commandTemplate": "agy --dangerously-skip-permissions -p {PROMPT}",
                "allowFullAutoPermissions": False,
                "model": "gemini-test-model",
            },
            session_state={},
        )
        agy_args = antigravity_result["result"]["command_args"]
        _assert("--dangerously-skip-permissions" not in agy_args and "--sandbox" in agy_args, agy_args)
        _assert(agy_args[agy_args.index("--model") + 1] == "gemini-test-model", agy_args)
        _assert(agy_args[agy_args.index("--output-format") + 1] == "stream-json", agy_args)
    finally:
        codex_cli.run_cli, codex_cli.capture_native_session_id = old_codex_run, old_codex_capture
        claude_cli.run_cli, claude_cli.capture_native_session_id = old_claude_run, old_claude_capture
        opencode_cli.run_cli, opencode_cli.capture_native_session_id = old_opencode_run, old_opencode_capture
        antigravity_cli.run_cli, antigravity_cli.capture_native_session_id = old_agy_run, old_agy_capture


def test_policy_block_classification() -> None:
    _assert(policy_block_reason("", "permission denied for Bash") == "permission denied", "English denial not classified")
    _assert(policy_block_reason("", "需要确认后才能执行") == "需要确认", "Chinese denial not classified")
    _assert(not policy_block_reason("approval: on-request", ""), "Normal Codex approval status must not be blocked")

    old_run, old_capture = codex_cli.run_cli, codex_cli.capture_native_session_id
    codex_cli.run_cli = lambda **kwargs: {
        **_fake_run_cli(**kwargs),
        "stdout": "permission denied for shell command",
    }
    codex_cli.capture_native_session_id = lambda **_kwargs: {}
    try:
        result = codex_cli.run_codex(
            prompt="run a command",
            provider_cfg={"commandTemplate": "codex exec {PROMPT_STDIN}"},
            session_state={},
        )
        _assert(not result["success"], result)
        _assert(result["result"]["status"] == "blocked_by_policy", result)
    finally:
        codex_cli.run_cli, codex_cli.capture_native_session_id = old_run, old_capture


def test_codex_usage_limit_is_localized() -> None:
    stdout = "\n".join(
        [
            '{"type":"thread.started","thread_id":"codex-quota-session"}',
            '{"type":"turn.failed","error":{"message":"You\'ve hit your usage limit. Try again at 4:02 AM."}}',
        ]
    )
    old_run, old_capture = codex_cli.run_cli, codex_cli.capture_native_session_id
    codex_cli.run_cli = lambda **kwargs: {
        "success": False,
        "message": "command failed",
        "stdout": stdout,
        "stderr": "",
        "returncode": 1,
        "duration_ms": 1,
        "command_args": list(kwargs.get("command_args") or []),
    }
    codex_cli.capture_native_session_id = lambda **kwargs: {
        "native_session_id": str(kwargs.get("existing_id") or ""),
        "source": "protocol",
    }
    try:
        result = codex_cli.run_codex(
            prompt="read a file",
            provider_cfg={"commandTemplate": "codex exec {PROMPT_STDIN}"},
            session_state={},
        )
        _assert(not result["success"], result)
        _assert(
            result["message"] == "Codex 使用额度已用完，可在 4:02 AM 后重试。请补充额度或等待额度重置。",
            result,
        )
        _assert(result["result"]["session_id"] == "codex-quota-session", result)
    finally:
        codex_cli.run_cli, codex_cli.capture_native_session_id = old_run, old_capture


def test_deepseek_harness_headless_protocol() -> None:
    captured: Dict[str, Any] = {}
    terminal_chunks = []
    stdout = "\n".join(
        [
            '{"type":"session","sessionId":"dsh-session-1","cwd":"C:/work"}',
            '{"type":"thinking","text":"checking files"}',
            '{"type":"tool_call","tool":"shell","input":{"command":"pytest"}}',
            '{"type":"status","phase":"step_end","usage":{"inputTokens":12,"outputTokens":7,"totalTokens":19,"cacheReadTokens":3}}',
            '{"type":"final","reason":{"kind":"completed"},"text":"tests passed"}',
        ]
    )

    def fake_run(**kwargs: Any) -> Dict[str, Any]:
        captured.clear()
        captured.update(kwargs)
        sink = kwargs.get("on_output")
        if callable(sink):
            for line in stdout.splitlines():
                sink("stdout", line + "\n")
        return {
            "success": True,
            "message": "ok",
            "stdout": stdout,
            "stderr": "",
            "returncode": 0,
            "duration_ms": 1,
            "command_args": list(kwargs.get("command_args") or []),
        }

    old_run = deepseek_harness_cli.run_cli
    old_candidates = deepseek_harness_cli.deepseek_harness_binary_candidates
    deepseek_harness_cli.run_cli = fake_run
    deepseek_harness_cli.deepseek_harness_binary_candidates = lambda: [Path("C:/bundled/dsh.cmd")]
    try:
        result = deepseek_harness_cli.run_deepseek_harness(
            prompt="run tests",
            provider_cfg={
                "commandTemplate": "dsh --profile headless --json - {PROMPT_STDIN}",
                "resumeCommandTemplate": "dsh --profile headless --json --session-id {SESSION_ID} - {PROMPT_STDIN}",
                "permissionMode": "workspace-write",
                "preferDesktopAccount": False,
            },
            session_state={"provider_workdir": "C:/work"},
            on_output=lambda channel, chunk: terminal_chunks.append((channel, chunk)),
        )
        _assert(result["success"], result)
        _assert(captured.get("stdin_text") == "run tests", captured)
        _assert(captured.get("env", {}).get("DSH_PERMISSION_MODE") == "workspace-write", captured)
        args = result["result"]["command_args"]
        _assert(args[0] == str(Path("C:/bundled/dsh.cmd")), args)
        _assert("--permission-mode" not in args, args)
        _assert("--approval-policy" not in args, args)
        _assert(result["result"]["approval_policy"] == "profile_default", result)
        _assert(captured.get("workdir") == "C:/work", captured)
        _assert(result["message"] == "tests passed", result)
        _assert(result["result"]["session_id"] == "dsh-session-1", result)
        _assert(result["result"]["usage"]["totalTokens"] == 19, result)
        rendered = "".join(chunk for _channel, chunk in terminal_chunks)
        _assert(rendered.strip() == "tests passed", rendered)
        _assert('{"type":' not in rendered, rendered)

        resumed = deepseek_harness_cli.run_deepseek_harness(
            prompt="continue",
            provider_cfg={
                "commandTemplate": "dsh --profile headless --json - {PROMPT_STDIN}",
                "resumeCommandTemplate": "dsh --profile headless --json --session-id {SESSION_ID} - {PROMPT_STDIN}",
                "preferDesktopAccount": False,
            },
            session_state={"native_session_id": "dsh-session-1", "provider_workdir": "C:/work"},
        )
        args = resumed["result"]["command_args"]
        _assert("--session-id" in args and args[args.index("--session-id") + 1] == "dsh-session-1", args)
    finally:
        deepseek_harness_cli.run_cli = old_run
        deepseek_harness_cli.deepseek_harness_binary_candidates = old_candidates


def test_deepseek_harness_reuses_desktop_account_without_copying_token() -> None:
    import tempfile

    captured: Dict[str, Any] = {}
    stdout = '\n'.join(
        [
            '{"type":"session","sessionId":"dsh-account-session","cwd":"C:/work"}',
            '{"type":"final","reason":{"kind":"completed"},"text":"account route works"}',
        ]
    )

    def fake_run(**kwargs: Any) -> Dict[str, Any]:
        captured.update(kwargs)
        return {
            "success": True,
            "message": "ok",
            "stdout": stdout,
            "stderr": "",
            "returncode": 0,
            "duration_ms": 1,
            "command_args": list(kwargs.get("command_args") or []),
        }

    with tempfile.TemporaryDirectory() as temp_dir:
        home = Path(temp_dir) / ".dsh"
        home.mkdir()
        (home / ".credentials.yaml").write_text(
            "records:\n  deepseek-account-platform/default:\n    kind: json\n    payload:\n      token: never-copy-this-token\n",
            encoding="utf-8",
        )
        overlay_dir = Path(temp_dir) / "runtime"
        old_run = deepseek_harness_cli.run_cli
        old_candidates = deepseek_harness_cli.deepseek_harness_binary_candidates
        deepseek_harness_cli.run_cli = fake_run
        deepseek_harness_cli.deepseek_harness_binary_candidates = lambda: [Path("C:/bundled/dsh.cmd")]
        try:
            result = deepseek_harness_cli.run_deepseek_harness(
                prompt="answer briefly",
                provider_cfg={
                    "commandTemplate": "dsh --profile headless --json - {PROMPT_STDIN}",
                    "homeDir": str(home),
                    "runtimeOverlayDir": str(overlay_dir),
                },
                session_state={"provider_workdir": "C:/work"},
            )
            _assert(result["success"], result)
            args = list(captured.get("command_args") or [])
            _assert("--patch" in args, args)
            patch_path = Path(args[args.index("--patch") + 1])
            patch_text = patch_path.read_text(encoding="utf-8")
            _assert('provider: "deepseek-account"' in patch_text, patch_text)
            _assert("never-copy-this-token" not in patch_text, patch_text)
            _assert(result["result"]["credential_source"] == "desktop_account", result)
        finally:
            deepseek_harness_cli.run_cli = old_run
            deepseek_harness_cli.deepseek_harness_binary_candidates = old_candidates


def test_deepseek_harness_user_question_is_recoverable_not_success() -> None:
    stdout = "\n".join(
        [
            '{"type":"session","sessionId":"dsh-question-session","cwd":"C:/work"}',
            '{"type":"tool_call","callId":"q1","tool":"ask_user_question","input":{"questions":[{"id":"x","question":"Choose"}]}}',
        ]
    )
    old_run = deepseek_harness_cli.run_cli
    deepseek_harness_cli.run_cli = lambda **kwargs: {
        "success": False,
        "message": "CLI stopped: DeepSeek Harness requested interactive user input",
        "stdout": stdout,
        "stderr": "",
        "returncode": -3,
        "blocked_machine_prompt": True,
        "machine_prompt_reason": "DeepSeek Harness requested interactive user input",
        "duration_ms": 2,
        "command_args": list(kwargs.get("command_args") or []),
    }
    try:
        result = deepseek_harness_cli.run_deepseek_harness(
            prompt="finish without questions",
            provider_cfg={"commandTemplate": "dsh --profile headless --json - {PROMPT_STDIN}"},
            session_state={"provider_workdir": "C:/work"},
        )
    finally:
        deepseek_harness_cli.run_cli = old_run
    _assert(not result["success"], result)
    _assert(result["result"]["status"] == "needs_user_input", result)
    _assert(result["result"]["session_id"] == "dsh-question-session", result)
    _assert(result["result"]["blocked_machine_prompt"] is True, result)


def test_dialogue_only_terminal_protocols() -> None:
    fixtures = {
        "codex": [
            '{"type":"thread.started","thread_id":"thread-1"}\n',
            '{"type":"item.completed","item":{"id":"cmd-1","type":"command_execution","command":"pytest","aggregated_output":"ok"}}\n',
            '{"type":"item.completed","item":{"id":"msg-1","type":"agent_message","text":"Codex answer"}}\n',
            '{"type":"turn.completed","usage":{"input_tokens":3,"output_tokens":2}}\n',
        ],
        "claude": [
            '{"type":"system","subtype":"init","session_id":"claude-1"}\n',
            '{"type":"assistant","message":{"content":[{"type":"text","text":"Claude answer"},{"type":"tool_use","name":"Bash"}]}}\n',
            '{"type":"result","subtype":"success","result":"Claude answer","session_id":"claude-1"}\n',
        ],
        "opencode": [
            '{\n',
            '  "type": "step_start", "sessionID": "ses_1", "part": {"type":"step-start"}\n',
            '}\n',
            '{"type":"tool_use","sessionID":"ses_1","part":{"tool":"bash","state":{"input":{"command":"pytest"}}}}\n',
            '{"type":"text","sessionID":"ses_1","part":{"type":"text","text":"OpenCode answer"}}\n',
        ],
        "antigravity": [
            '{"type":"init","session_id":"agy-1","model":"gemini"}\n',
            '{"type":"message","role":"user","content":"question"}\n',
            '{"type":"message","role":"assistant","content":"Antigravity ","delta":true}\n',
            '{"type":"message","role":"assistant","content":"answer","delta":true}\n',
            '{"type":"result","status":"success","stats":{"total_tokens":4}}\n',
        ],
        "deepseek_harness": [
            '{"type":"session","sessionId":"dsh-1","cwd":"C:/work"}\n',
            '{"type":"thinking","text":"private reasoning"}\n',
            '{"type":"tool_call","tool":"shell","input":{"command":"pytest"}}\n',
            '{"type":"text","text":"DeepSeek answer"}\n',
            '{"type":"final","text":"DeepSeek answer"}\n',
        ],
    }
    expected = {
        "codex": "Codex answer",
        "claude": "Claude answer",
        "opencode": "OpenCode answer",
        "antigravity": "Antigravity answer",
        "deepseek_harness": "DeepSeek answer",
    }
    for provider, chunks in fixtures.items():
        emitted = []
        sink = DialogueTerminalSink(provider, lambda channel, text: emitted.append((channel, text)), protocol=True)
        for chunk in chunks:
            sink("stdout", chunk)
        sink.finish()
        rendered = "".join(text for channel, text in emitted if channel == "stdout").strip()
        _assert(rendered == expected[provider], f"{provider}: {rendered!r}")
        _assert("{\"type\"" not in rendered and "session_id" not in rendered, f"{provider}: {rendered}")

    # JSON explicitly authored by the assistant is conversation content, not
    # a provider envelope, and must remain lossless.
    emitted = []
    sink = DialogueTerminalSink("codex", lambda channel, text: emitted.append(text), protocol=True)
    sink("stdout", '{"type":"item.completed","item":{"type":"agent_message","text":"{\\"type\\":\\"custom_payload\\",\\"value\\":1}"}}\n')
    sink.finish()
    _assert("".join(emitted).strip() == '{"type":"custom_payload","value":1}', emitted)


def test_provider_machine_protocol_outcomes() -> None:
    cases = [
        (
            codex_cli,
            "run_codex",
            {
                "commandTemplate": "codex exec {PROMPT_STDIN}",
            },
            "\n".join([
                '{"type":"thread.started","thread_id":"codex-session"}',
                '{"type":"item.completed","item":{"type":"agent_message","text":"Codex final"}}',
                '{"type":"turn.completed","usage":{"input_tokens":8,"output_tokens":3}}',
            ]),
            "Codex final",
            "codex-session",
        ),
        (
            claude_cli,
            "run_claude",
            {
                "commandTemplate": "claude -p {PROMPT_STDIN} --output-format json",
                "restrictedMode": False,
            },
            "\n".join([
                '{"type":"system","subtype":"init","session_id":"claude-session"}',
                '{"type":"assistant","message":{"content":[{"type":"text","text":"Claude final"}]}}',
                '{"type":"result","subtype":"success","result":"Claude final","session_id":"claude-session","usage":{"input_tokens":7,"output_tokens":2}}',
            ]),
            "Claude final",
            "claude-session",
        ),
        (
            opencode_cli,
            "run_opencode",
            {"commandTemplate": "opencode run {PROMPT}"},
            "\n".join([
                '{"type":"step_start","sessionID":"opencode-session","part":{"type":"step-start"}}',
                '{"type":"text","sessionID":"opencode-session","part":{"type":"text","text":"OpenCode final"}}',
                '{"type":"step_finish","sessionID":"opencode-session","part":{"type":"step-finish","tokens":{"input":6,"output":2}}}',
            ]),
            "OpenCode final",
            "opencode-session",
        ),
        (
            antigravity_cli,
            "run_antigravity",
            {"commandTemplate": "agy -p {PROMPT} --output-format json", "allowFullAutoPermissions": False},
            "\n".join([
                '{"type":"init","session_id":"agy-session","model":"gemini"}',
                '{"type":"message","role":"assistant","content":"Antigravity ","delta":true}',
                '{"type":"message","role":"assistant","content":"final","delta":true}',
                '{"type":"result","status":"success","stats":{"input_tokens":5,"output_tokens":2}}',
            ]),
            "Antigravity final",
            "agy-session",
        ),
    ]

    for module, runner_name, cfg, stdout, expected_message, expected_session in cases:
        emitted = []
        old_run = module.run_cli
        old_capture = module.capture_native_session_id

        def fake_run(**kwargs: Any) -> Dict[str, Any]:
            sink = kwargs.get("on_output")
            if callable(sink):
                for line in stdout.splitlines():
                    sink("stdout", line + "\n")
            return {
                "success": True,
                "message": "ok",
                "stdout": stdout,
                "stderr": "",
                "returncode": 0,
                "duration_ms": 1,
                "command_args": list(kwargs.get("command_args") or []),
            }

        module.run_cli = fake_run
        module.capture_native_session_id = lambda **kwargs: {
            "native_session_id": str(kwargs.get("existing_id") or ""),
            "source": "protocol",
        }
        try:
            result = getattr(module, runner_name)(
                prompt="protocol test",
                provider_cfg=cfg,
                session_state={},
                on_output=lambda channel, text: emitted.append((channel, text)),
            )
        finally:
            module.run_cli = old_run
            module.capture_native_session_id = old_capture
        _assert(result.get("message") == expected_message, (runner_name, result))
        _assert(result.get("result", {}).get("session_id") == expected_session, (runner_name, result))
        rendered = "".join(text for channel, text in emitted if channel == "stdout").strip()
        _assert(rendered == expected_message, (runner_name, rendered))
        _assert('{"type":' not in rendered, (runner_name, rendered))


def test_deepseek_harness_canonical_dispatch_id() -> None:
    _assert(normalize_requested_target("deepseek_harness") == "deepseek_harness", "canonical target")
    slot, kind, provider = normalize_agent_slot(executor="cli", target="deepseek_harness")
    _assert((slot, kind, provider) == ("cli.deepseek_harness", "cli", "deepseek_harness"), (slot, kind, provider))

    old_runner = external._RUNNERS["deepseek_harness"]
    external._RUNNERS["deepseek_harness"] = lambda **_kwargs: {
        "success": True,
        "message": "dispatched",
        "source": "test.deepseek_harness",
        "result": {"session_id": "session-test"},
    }
    try:
        resolved, result = external.run_local_external(
            target="deepseek_harness",
            prompt="test",
            providers={"deepseek_harness": {"enabled": True}},
        )
        _assert(resolved == "deepseek_harness" and result.get("success"), (resolved, result))
    finally:
        external._RUNNERS["deepseek_harness"] = old_runner


def main() -> None:
    test_closed_stdin_and_timeout()
    test_unattended_conversational_recovery()
    test_provider_unattended_flags()
    test_policy_block_classification()
    test_codex_usage_limit_is_localized()
    test_deepseek_harness_headless_protocol()
    test_deepseek_harness_reuses_desktop_account_without_copying_token()
    test_deepseek_harness_user_question_is_recoverable_not_success()
    test_dialogue_only_terminal_protocols()
    test_provider_machine_protocol_outcomes()
    test_deepseek_harness_canonical_dispatch_id()
    print("test_delegate_unattended_cli: ALL PASS")


if __name__ == "__main__":
    main()
