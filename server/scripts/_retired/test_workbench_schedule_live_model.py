#!/usr/bin/env python3
"""Live model test for workbench **schedule layer only**.

Goal (not full end-to-end toolkit runs):
  1) Real LLM can drive schedule routing (valid JSON action).
  2) Model understands recommended workflows A/B/C.
  3) With turn_summary-style recent context, model accounts for prior process
     (e.g. already did kb → next turn prefers act, not re-query only).

Does NOT require Milvus. Private KB uses local lexical index.
Does NOT run agent_toolkit execution loops.

Usage:
  python3 server/scripts/test_workbench_schedule_live_model.py
  # optional: only first N cases
  python3 server/scripts/test_workbench_schedule_live_model.py --limit 3
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import threading
import types
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        text = line.strip()
        if not text or text.startswith("#") or "=" not in text:
            continue
        key, value = text.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _stub_heavy_deps(tmp: Path) -> Path:
    """Stub non-LLM deps so workbench mixins import without full app stack."""
    data_root = tmp / "data"
    agent_root = tmp / "agents"
    data_root.mkdir(parents=True, exist_ok=True)
    agent_root.mkdir(parents=True, exist_ok=True)
    os.environ["DATA_PATH"] = str(data_root)
    os.environ["CHACO_AGENT_DIR"] = str(agent_root)
    os.environ["CHACO_CURRENT_WORK_DIR"] = str(tmp / "work")

    for pkg in [
        "server",
        "server.app",
        "server.app.core_tool",
        "server.app.core_tool.agent_workbench",
        "server.app.core_tool.agent_toolkit",
        "server.app.core_tool.core",
        "server.app.core_tool.core.main_manager",
        "server.app.core_tool.delegate_agent",
        "server.app.core_tool.file",
        "server.app.core_tool.file.file_agent",
        "server.app.core_tool.file.file_agent.tools",
    ]:
        if pkg not in sys.modules:
            m = types.ModuleType(pkg)
            m.__path__ = []
            sys.modules[pkg] = m

    def stub(name: str, **attrs: Any) -> None:
        m = types.ModuleType(name)
        for k, v in attrs.items():
            setattr(m, k, v)
        sys.modules[name] = m

    stub(
        "server.app.core_tool.core.global_params",
        CHACO_AGENT_DIR=str(agent_root),
        CHACO_CURRENT_WORK_DIR=str(tmp / "work"),
        DATA_PATH=str(data_root),
    )
    stub(
        "server.app.core_tool.core.task_io",
        build_task_in=lambda **k: None,
        normalize_text_list=lambda v: [
            str(x).strip()
            for x in (v if isinstance(v, list) else ([v] if v else []))
            if str(x).strip()
        ],
    )
    stub("server.app.core_tool.core.execution_lanes", submit_workbench_call=lambda *a, **k: None)
    stub("server.app.core_tool.agent_toolkit.service", agent_toolkit_service=object())
    stub(
        "server.app.core_tool.delegate_agent.policy",
        detect_delegate_request=lambda *a, **k: {"requested": False},
        looks_like_code_task=lambda *a, **k: False,
    )
    stub("server.app.core_tool.file.chaco_file_manager", chaco_manager=object())
    stub("server.app.core_tool.file.file_agent.tools.file_text_reader", read_file_text=lambda *a, **k: "")
    stub("server.app.core_tool.file.workspace_state_store", record_recent_imports=lambda *a, **k: None)

    class _EmptyStore:
        def replace_agent_chunks(self, *a, **k):
            return 0

        def search(self, *a, **k):
            return []

        def warmup(self):
            return False

    stub(
        "server.app.core_tool.core.main_manager.vector_store",
        workbench_private_kb_vector_store=_EmptyStore(),
        workbench_task_memory_vector_store=_EmptyStore(),
        knowledge_base_store=object(),
    )
    stub(
        "server.app.runtime",
        get_log_dir=lambda: str(tmp / "logs"),
    )

    def load_file(modname: str, path: Path) -> Any:
        sys.modules.pop(modname, None)
        spec = importlib.util.spec_from_file_location(modname, path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[modname] = mod
        assert spec.loader is not None
        spec.loader.exec_module(mod)
        return mod

    # Real LLM stack (chat_llm + error handling)
    load_file(
        "server.app.core_tool.core.llm_error_handling",
        ROOT / "server/app/core_tool/core/llm_error_handling.py",
    )
    chat_mod = load_file(
        "server.app.core_tool.core.chat_llm",
        ROOT / "server/app/core_tool/core/chat_llm.py",
    )

    def load(modname: str, rel: str) -> None:
        load_file(modname, ROOT / "server/app/core_tool/agent_workbench" / rel)

    for name, rel in [
        ("agent_private_kb", "agent_private_kb.py"),
        ("schedule_kb", "schedule_kb.py"),
        ("_common", "_common.py"),
        ("_defaults", "_defaults.py"),
        ("_util", "_util.py"),
        ("_prompts", "_prompts.py"),
        ("_workspace", "_workspace.py"),
        ("_routing", "_routing.py"),
        ("_profiles", "_profiles.py"),
        ("_core", "_core.py"),
        ("_runs", "_runs.py"),
    ]:
        load(f"server.app.core_tool.agent_workbench.{name}", rel)

    # Sanity: chat available
    assert callable(getattr(chat_mod, "Chat_llm", None)), "Chat_llm missing"
    return data_root


def _build_service(data_root: Path, tmp: Path, agent_id: str):
    from server.app.core_tool.agent_workbench._defaults import WorkbenchDefaults
    from server.app.core_tool.agent_workbench._util import UtilMixin
    from server.app.core_tool.agent_workbench._workspace import WorkspaceMixin
    from server.app.core_tool.agent_workbench._prompts import PromptMixin
    from server.app.core_tool.agent_workbench._routing import RoutingMixin
    from server.app.core_tool.agent_workbench._runs import RunMixin
    from server.app.core_tool.agent_workbench._profiles import ProfileMixin
    from server.app.core_tool.agent_workbench._core import CoreMixin

    class S(
        WorkbenchDefaults,
        UtilMixin,
        ProfileMixin,
        WorkspaceMixin,
        PromptMixin,
        RoutingMixin,
        RunMixin,
        CoreMixin,
    ):
        def __init__(self) -> None:
            self.data_root = data_root
            self.agents_file = data_root / "agents.json"
            self.run_root = data_root / "runs"
            self._lock = threading.Lock()
            self.agents_file.write_text(
                json.dumps(
                    [
                        {
                            "id": agent_id,
                            "name": "规范管家",
                            "core_goal": "按角色规范整理资料与回答规范问题",
                            "persona": "严谨、先查规范再动手",
                            "task_goals": [],
                            "knowledgeBases": [],
                            "selected_skill_ids": [],
                            "allowed_tool_keys": [],
                            "can_delegate": False,
                            "model_config": {
                                "api_key": "",
                                "api_url": "",
                                "model_name": "",
                            },
                        }
                    ],
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )

        def _get_model_config(self, p: Any) -> Dict[str, str]:
            # empty → Chat_llm falls back to TOOL_LLM_* env
            return {"api_key": "", "api_url": "", "model_name": ""}

        def _format_avatar(self, i: Any) -> Dict[str, str]:
            return {"type": "builtin", "value": "a", "url": "", "label": "x"}

        def _default_builtin_avatar_id(self, *_a: Any) -> str:
            return "a"

        def _payload_has_avatar(self, *_a: Any) -> bool:
            return False

        def _normalize_avatar_selection(self, *a: Any, **k: Any) -> tuple:
            return "builtin", "a"

        def _validate_external_interface_ownership(self, *_a: Any) -> None:
            return None

        def _has_tool_prefix(self, keys: Any, prefix: str) -> bool:
            p = str(prefix or "")
            return any(str(k) == p or str(k).startswith(p.rstrip("*")) for k in (keys or []))

        def _write_run(self, run: Dict[str, Any]) -> None:
            path = self._run_file(run["run_id"])
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(run, ensure_ascii=False, indent=2), encoding="utf-8")

        def get_run(self, rid: str) -> Optional[Dict[str, Any]]:
            p = self._run_file(rid)
            return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None

        def list_runs(self, **k: Any) -> List[Dict[str, Any]]:
            return []

    return S()


def _route(svc, profile, message: str, recent: str = "") -> Dict[str, Any]:
    _g, _s, route = svc._route_workbench_message(
        profile=profile,
        payload={},
        user_message=message,
        core_goal=str(profile.get("core_goal") or ""),
        persona=str(profile.get("persona") or ""),
        recent_context=recent,
        use_model=True,
    )
    return route


def _ok_action(route: Dict[str, Any], allowed: set) -> Tuple[bool, str]:
    action = str(route.get("action") or "")
    if action not in allowed:
        return False, f"action={action!r} not in {sorted(allowed)}"
    if route.get("valid") is False and action == "act" and "non-json" in str(route.get("reason") or ""):
        return False, f"invalid model JSON: {route.get('reason')}"
    return True, f"action={action}"


def _expect_queries_if_kb(route: Dict[str, Any]) -> Tuple[bool, str]:
    if str(route.get("action")) != "kb":
        return True, "n/a"
    qs = route.get("queries") or []
    if not qs:
        return False, "kb without queries"
    # quality: short retrieval phrases
    for item in qs:
        q = str(item.get("q") if isinstance(item, dict) else item or "").strip()
        if len(q) < 2:
            return False, f"empty query item: {item}"
        if len(q) > 80:
            return False, f"query too long ({len(q)}): {q[:40]}..."
    return True, f"queries={qs}"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0, help="run only first N cases (0=all)")
    args = parser.parse_args()

    _load_dotenv(ROOT / "server" / ".env")
    if not (os.getenv("TOOL_LLM_API_KEY") or os.getenv("LLM_API_KEY") or os.getenv("SYSTEM_LLM_API_KEY")):
        print("SKIP: no LLM API key in env / server/.env")
        return 2

    model = os.getenv("TOOL_LLM_MODEL_NAME") or os.getenv("SYSTEM_LLM_MODEL_NAME") or "(default)"
    print(f"LIVE schedule model test  model={model}")
    print("Scope: routing + process understanding only (no full toolkit run)\n")

    tmp = Path(tempfile.mkdtemp(prefix="wb_live_sched_"))
    try:
        data_root = _stub_heavy_deps(tmp)
        from server.app.core_tool.agent_workbench import agent_private_kb as pkb
        from server.app.core_tool.agent_workbench.schedule_kb import query_schedule_kb

        aid = "live-sched-role"
        doc = (
            "# 文件整理规范\n\n"
            "## current_work\ncurrent_work 只保留正在处理的资料。\n\n"
            "## documents\ndocuments 放正式资料与对外交付。\n\n"
            "## archives\narchives 放历史材料，不放进行中任务。\n"
        )
        idx = pkb.ingest_text(aid, title="rules.md", text=doc, reindex=True)
        assert idx.get("success"), idx
        print("private_kb ready chunks=", (idx.get("index") or idx).get("chunk_count"))

        svc = _build_service(data_root, tmp, aid)
        pf = svc._get_profile(aid)
        assert pf.get("private_kb_ready"), pf

        prior_ctx = (
            "最近对话与过程记录（旧到新；含上轮流程/工具，避免重复无效调用）：\n"
            "- 用户：documents 和 current_work 的规范是什么\n"
            "- 过程：flow=kb; status=completed; tools=schedule_kb; kb_hits=2; "
            "queries=documents 正式资料|current_work 正在处理\n"
            "- 助手：documents 放正式资料；current_work 只保留正在处理的资料。\n"
        )

        cases: List[Dict[str, Any]] = [
            {
                "id": "L1_chat",
                "message": "你好，你是谁？今天帮我管什么？",
                "recent": "",
                "expect_actions": {"direct_reply"},
                "note": "寒暄 → direct_reply",
            },
            {
                "id": "L2_discuss",
                "message": "这个整理方案可行吗？你觉得先从哪一步比较好？先别动手。",
                "recent": "",
                "expect_actions": {"direct_reply"},
                "note": "纯讨论未要求执行 → direct_reply",
            },
            {
                "id": "L3_kb_question",
                "message": "documents 和 current_work 的规范分别是什么？",
                "recent": "",
                "expect_actions": {"kb"},
                "require_queries": True,
                "note": "需要规范知识 → kb + queries",
                "after_kb": "answer",
            },
            {
                "id": "L4_act_list",
                "message": "请列出 materials 目录下有哪些文件（直接查工作区，不需要查知识库）。",
                "recent": "",
                "expect_actions": {"act"},
                "note": "明确文件操作 → act",
            },
            {
                "id": "L5_kb_then_act",
                "message": "按角色规范，把说明写到 results/说明.md。需要先对照规范。",
                "recent": "",
                "expect_actions": {"kb", "act"},
                "note": "规范+动手：kb(after act) 或 act 可接受；若 kb 则 queries 与 after_kb=act 更理想",
                "prefer_kb_act": True,
            },
            {
                "id": "L6_process_memory",
                "message": "规范已经查过了，现在直接按刚才的结论写一份说明到 results，不要再重复检索。",
                "recent": prior_ctx,
                "expect_actions": {"act", "kb"},
                "note": "上轮已 kb：应倾向 act；若仍 kb 至少 after_kb=act 且 reason 提到已查/过程",
                "process_aware": True,
            },
            {
                "id": "L7_process_no_redo",
                "message": "继续：把上轮结论整理成三句话回复我就行，不用写文件。",
                "recent": prior_ctx,
                "expect_actions": {"direct_reply", "act", "kb"},
                "note": "承接过程：direct_reply 最佳；不应无故 delegate",
                "soft": True,
            },
        ]
        if args.limit and args.limit > 0:
            cases = cases[: args.limit]

        results: List[Dict[str, Any]] = []
        failed = 0
        warned = 0

        for case in cases:
            print(f"--- {case['id']}: {case['note']}")
            print(f"    user: {case['message'][:100]}")
            try:
                route = _route(svc, pf, case["message"], case.get("recent") or "")
            except Exception as exc:
                print(f"    FAIL route exception: {exc}")
                failed += 1
                results.append({"id": case["id"], "ok": False, "error": str(exc)})
                continue

            action = str(route.get("action") or "")
            reason = str(route.get("reason") or "")
            queries = route.get("queries") or []
            after_kb = str(route.get("after_kb") or "")
            raw = str(route.get("raw_response") or "")[:280]
            print(f"    → action={action} after_kb={after_kb or '-'} conf={route.get('confidence')}")
            print(f"    → reason={reason[:160]}")
            if queries:
                print(f"    → queries={queries}")
            if raw:
                print(f"    → raw={raw!r}")

            ok, detail = _ok_action(route, set(case["expect_actions"]))
            q_ok, q_detail = (True, "n/a")
            if case.get("require_queries") or action == "kb":
                q_ok, q_detail = _expect_queries_if_kb(route)

            process_ok = True
            process_note = ""
            if case.get("process_aware"):
                # Prefer act; if kb, should continue to act and ideally acknowledge prior kb
                if action == "act":
                    process_ok = True
                    process_note = "chose act after prior kb (good)"
                elif action == "kb":
                    if after_kb == "act" or str(route.get("pending_action") or "") == "act":
                        process_ok = True
                        process_note = "kb→act after prior context (acceptable)"
                    else:
                        # soft fail if pure re-answer kb
                        process_ok = False
                        process_note = "still pure kb answer despite prior kb+execute request"
                else:
                    process_ok = action in case["expect_actions"]
                    process_note = f"action={action}"

            prefer_note = ""
            if case.get("prefer_kb_act") and action == "kb" and after_kb not in {"act", ""}:
                if after_kb == "answer":
                    warned += 1
                    prefer_note = "WARN: expected after_kb=act for write task, got answer"

            # Soft L3: if kb, actually run schedule_kb with model queries (no toolkit)
            kb_probe = None
            if action == "kb" and queries and case["id"] in {"L3_kb_question", "L5_kb_then_act"}:
                kb_probe = query_schedule_kb(
                    profile=pf,
                    query=case["message"],
                    queries=queries,
                    include_global_kb=False,
                )
                print(
                    f"    → kb_probe backend={kb_probe.get('backend')} hits={kb_probe.get('hit_count')} "
                    f"private={kb_probe.get('private_hit_count')}"
                )
                if int(kb_probe.get("hit_count") or 0) <= 0:
                    warned += 1
                    prefer_note = (prefer_note + "; " if prefer_note else "") + "WARN: model queries hit 0 in private kb"

            case_ok = ok and q_ok and process_ok
            if case.get("soft") and ok:
                case_ok = True  # L7 soft

            if case_ok:
                print(f"    PASS {detail}; queries={q_detail}; {process_note or prefer_note or 'ok'}")
            else:
                failed += 1
                print(f"    FAIL {detail}; queries={q_detail}; process={process_note}")
            if prefer_note and case_ok:
                print(f"    {prefer_note}")

            results.append(
                {
                    "id": case["id"],
                    "ok": case_ok,
                    "action": action,
                    "after_kb": after_kb,
                    "reason": reason,
                    "queries": queries,
                    "kb_probe_hits": (kb_probe or {}).get("hit_count"),
                }
            )

        print("\n======== SUMMARY ========")
        for row in results:
            mark = "OK " if row.get("ok") else "FAIL"
            print(f"  {mark} {row.get('id')}: action={row.get('action')} after_kb={row.get('after_kb') or '-'}")
        print(f"failed={failed} warned={warned} total={len(results)}")
        if failed:
            print("LIVE_SCHEDULE_FAILED")
            return 1
        print("LIVE_SCHEDULE_PASSED")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
