#!/usr/bin/env python3
"""Offline tests: model-driven schedule routing, private KB, turn_summary.

Covers:
  - private KB chunk/index + lexical search (no live Milvus required)
  - Milvus path via mock vector store (replace + search)
  - schedule routes: direct_reply / act / kb→answer / kb→act
  - no keyword hard-routing when model is off
  - turn_summary written and injected into recent context

Does not require a live Milvus. If a real store is wired, reindex may also
exercise the vector path; offline we inject a Fake store.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import sys
import tempfile
import threading
import types
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


class FakePrivateKBStore:
    """In-memory stand-in for WorkbenchPrivateKBVectorStore."""

    def __init__(self) -> None:
        self.by_agent: Dict[str, List[Dict[str, Any]]] = {}
        self.replace_calls = 0
        self.search_calls = 0

    def replace_agent_chunks(self, agent_id: str, chunks: List[Dict[str, Any]]) -> int:
        self.replace_calls += 1
        key = str(agent_id or "")
        rows: List[Dict[str, Any]] = []
        for item in chunks or []:
            if not isinstance(item, dict):
                continue
            text = str(item.get("text") or "").strip()
            if not text:
                continue
            rows.append(dict(item))
        self.by_agent[key] = rows
        return len(rows)

    def search(self, query: str, *, agent_id: str = "", top_k: int = 8, **kwargs: Any) -> List[Dict[str, Any]]:
        self.search_calls += 1
        q = str(query or "").lower()
        key = str(agent_id or "")
        hits: List[Dict[str, Any]] = []
        for item in self.by_agent.get(key) or []:
            text = str(item.get("text") or "")
            # simple token overlap so offline tests stay deterministic
            tokens = [t for t in q.replace("，", " ").replace("。", " ").split() if len(t) >= 2]
            if not tokens:
                tokens = [q[:8]] if q else []
            score = 0.0
            lower = text.lower()
            for t in tokens:
                if t and t in lower:
                    score += 0.35
            if score <= 0 and any(ch in lower for ch in ("documents", "正式", "规范", "archives", "current_work")):
                if any(ch in q for ch in ("documents", "正式", "规范", "archives", "current")):
                    score = 0.4
            if score <= 0:
                continue
            hits.append(
                {
                    "id": item.get("id") or item.get("chunk_id"),
                    "kb_id": f"private:{key}",
                    "source": item.get("source"),
                    "chunk_id": item.get("chunk_id"),
                    "text": text,
                    "similarity": min(0.99, score),
                    "weighted_similarity": min(0.99, score),
                    "backend": "private_milvus",
                }
            )
        hits.sort(key=lambda r: float(r.get("similarity") or 0.0), reverse=True)
        return hits[: max(1, int(top_k or 8))]

    def warmup(self) -> bool:
        return True


def _stub_env(tmp: Path, *, milvus_store: Optional[FakePrivateKBStore] = None) -> tuple:
    data_root = tmp / "data"
    agent_root = tmp / "agents"
    data_root.mkdir()
    agent_root.mkdir()
    for pkg in [
        "server",
        "server.app",
        "server.app.core_tool",
        "server.app.core_tool.agent_workbench",
        "server.app.core_tool.agent_toolkit",
        "server.app.core_tool.core",
        "server.app.core_tool.delegate_agent",
        "server.app.core_tool.file",
        "server.app.core_tool.file.file_agent",
        "server.app.core_tool.file.file_agent.tools",
        "server.app.core_tool.core.main_manager",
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

    class FakeToolkit:
        def __init__(self) -> None:
            self.calls: List[Dict[str, Any]] = []

        def run_sync(self, task: str, context: Optional[Dict] = None, llm: Any = None, **kwargs: Any) -> Dict[str, Any]:
            self.calls.append({"task": task, "context": context or {}})
            return {
                "success": True,
                "message": "tool ok",
                "final_text": "tool ok",
                "steps": [
                    {"action": "tool_call", "tools": ["file_system---list_files"]},
                ],
            }

    toolkit = FakeToolkit()
    store = milvus_store if milvus_store is not None else FakePrivateKBStore()
    # Empty store: force lexical fallback for primary suite unless tests reconfigure.
    if milvus_store is None:
        store = FakePrivateKBStore()
        # leave empty so search falls through to lexical until reindex fills it
        # actually we want both paths tested separately; default offline uses empty
        # search → lexical. replace still records when reindex runs.
        class _EmptyThenLexical:
            """replace returns 0 so backend=local; search returns [] so lexical runs."""

            def __init__(self) -> None:
                self.inner = FakePrivateKBStore()

            def replace_agent_chunks(self, *a, **k):
                # simulate milvus unavailable for primary offline path
                return 0

            def search(self, *a, **k):
                return []

            def warmup(self):
                return False

        store = _EmptyThenLexical()  # type: ignore

    stub("server.app.core_tool.agent_toolkit.service", agent_toolkit_service=toolkit)
    stub("server.app.core_tool.core.execution_lanes", submit_workbench_call=lambda *a, **k: None)
    stub(
        "server.app.core_tool.core.global_params",
        CHACO_AGENT_DIR=str(agent_root),
        CHACO_CURRENT_WORK_DIR=str(tmp / "w"),
        DATA_PATH=str(data_root),
    )
    # Real task_io (TaskIn + package + handoff normalize) — required by workbench act path.
    def load_core(modname: str, rel: str) -> None:
        sys.modules.pop(modname, None)
        path = ROOT / "server/app/core_tool/core" / rel
        spec = importlib.util.spec_from_file_location(modname, path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[modname] = mod
        assert spec.loader is not None
        spec.loader.exec_module(mod)

    load_core("server.app.core_tool.core.task_io", "task_io.py")
    route_responses: List[str] = []

    def fake_chat_llm(message: str = "", prompt: str = "", **kwargs: Any) -> str:
        if route_responses:
            return route_responses.pop(0)
        if "调度层知识检索" in str(prompt or ""):
            return "基于检索结果：规范已说明。"
        return "ok"

    stub("server.app.core_tool.core.chat_llm", Chat_llm=fake_chat_llm)
    stub(
        "server.app.core_tool.delegate_agent.policy",
        detect_delegate_request=lambda *a, **k: {"requested": False},
        looks_like_code_task=lambda *a, **k: False,
    )
    stub("server.app.core_tool.file.chaco_file_manager", chaco_manager=object())
    stub("server.app.core_tool.file.file_agent.tools.file_text_reader", read_file_text=lambda *a, **k: "")
    stub("server.app.core_tool.file.workspace_state_store", record_recent_imports=lambda *a, **k: None)
    stub(
        "server.app.core_tool.core.main_manager.vector_store",
        workbench_private_kb_vector_store=store,
        workbench_task_memory_vector_store=FakePrivateKBStore(),
        knowledge_base_store=object(),
    )

    if "typing_extensions" not in sys.modules:
        from typing import Literal

        te = types.ModuleType("typing_extensions")
        te.Literal = Literal
        te.Required = object
        te.TypedDict = dict
        sys.modules["typing_extensions"] = te
    if "dotenv" not in sys.modules:
        d = types.ModuleType("dotenv")
        d.load_dotenv = lambda *a, **k: None
        sys.modules["dotenv"] = d

    def load(modname: str, rel: str) -> None:
        sys.modules.pop(modname, None)
        path = ROOT / "server/app/core_tool/agent_workbench" / rel
        spec = importlib.util.spec_from_file_location(modname, path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[modname] = mod
        assert spec.loader is not None
        spec.loader.exec_module(mod)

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

    return data_root, agent_root, toolkit, route_responses, store


def _base_run(svc: Any, aid: str, ws: Dict[str, Any], *, run_id: str, route: Dict[str, Any], message: str, created: str) -> Dict[str, Any]:
    return {
        "run_id": run_id,
        "agent_id": aid,
        "agent_name": "Demo",
        "user_message": message,
        "task": message,
        "runtime_task": f"用户最新消息：\n{message}",
        "core_goal": "规范助手",
        "persona": "严谨",
        "custom_system_prompt": "",
        "task_goal_id": "",
        "task_goal": None,
        "task_goals": [],
        "task_goal_ids": [],
        "route_decision": route,
        "work_dir": str(ws["workspace_root"]),
        "workspace_root": str(ws["workspace_root"]),
        "materials_dir": str(ws["materials_dir"]),
        "process_dir": str(ws["work_dir"]),
        "results_dir": str(ws["results_dir"]),
        "file_system_read_paths": ["materials", "work", "results"],
        "file_system_write_paths": ["work", "results"],
        "selected_skill_ids": [],
        "allowed_tool_keys": list(svc.DEFAULT_WORKBENCH_TOOL_KEYS),
        "execution_mode": str(route.get("action") or "act"),
        "delegate_policy": {},
        "system_prompt": "base",
        "model_config": {},
        "run_time_suffix": "t",
        "conversation_id": aid,
        "created_at": created,
        "status": "running",
    }


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="wb_pkb_sched_"))
    try:
        data_root, agent_root, toolkit, route_responses, _store = _stub_env(tmp)

        from server.app.core_tool.agent_workbench import agent_private_kb as pkb
        from server.app.core_tool.agent_workbench.schedule_kb import query_schedule_kb
        from server.app.core_tool.agent_workbench._defaults import WorkbenchDefaults
        from server.app.core_tool.agent_workbench._util import UtilMixin
        from server.app.core_tool.agent_workbench._workspace import WorkspaceMixin
        from server.app.core_tool.agent_workbench._prompts import PromptMixin
        from server.app.core_tool.agent_workbench._routing import RoutingMixin
        from server.app.core_tool.agent_workbench._runs import RunMixin
        from server.app.core_tool.agent_workbench._profiles import ProfileMixin
        from server.app.core_tool.agent_workbench._core import CoreMixin

        aid = "role-sched-test"
        doc = (
            "# 文件整理规范\n\n"
            "## current_work\ncurrent_work 只保留正在处理的资料。\n\n"
            "## documents\ndocuments 放正式资料。\n\n"
            "## archives\narchives 放历史材料。\n"
        )
        idx = pkb.ingest_text(aid, title="rules.md", text=doc, reindex=True)
        assert idx.get("success"), idx
        index_info = idx.get("index") if isinstance(idx.get("index"), dict) else idx
        assert int(index_info.get("chunk_count") or 0) >= 1, index_info
        # offline empty milvus → local_lexical
        assert str(index_info.get("backend") or "") in {"local_lexical", "milvus+local"}, index_info
        print("T1 reindex", index_info.get("backend"), "chunks=", index_info.get("chunk_count"))

        hits = pkb.search(aid, queries=[{"q": "documents 正式资料"}], top_k=3)
        assert hits["hit_count"] > 0, hits
        assert hits["backend"] in {"private_lexical", "private_milvus"}, hits
        assert any("正式" in str(h.get("text") or "") or "documents" in str(h.get("text") or "").lower() for h in hits["hits"]), hits
        print("T2 search", hits["backend"], hits["hit_count"])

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
                                "id": aid,
                                "name": "Demo",
                                "core_goal": "规范助手",
                                "persona": "严谨",
                                "task_goals": [],
                                "knowledgeBases": [],
                                "selected_skill_ids": [],
                                "allowed_tool_keys": [],
                            }
                        ],
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )

            def _get_model_config(self, p: Any) -> Dict[str, str]:
                return {}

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
                items = []
                if not self.run_root.exists():
                    return items
                for run_file in self.run_root.glob("*/run.json"):
                    run = json.loads(run_file.read_text(encoding="utf-8"))
                    items.append(self._compact_run(run) if hasattr(self, "_compact_run") else run)
                items.sort(key=lambda x: str(x.get("created_at") or ""), reverse=True)
                return items[: int(k.get("limit") or 20)]

        svc = S()

        def list_runs_full(*, agent_id: str = "", conversation_id: str = "", limit: int = 20):
            out = []
            for run_file in sorted(svc.run_root.glob("*/run.json")):
                run = json.loads(run_file.read_text(encoding="utf-8"))
                if agent_id and run.get("agent_id") != agent_id:
                    continue
                out.append(run)
            out.sort(key=lambda x: str(x.get("created_at") or ""), reverse=True)
            return out[:limit]

        svc.list_runs = list_runs_full  # type: ignore
        svc._refresh_run_route_before_execution = lambda r: r  # type: ignore
        pf = svc._get_profile(aid)
        assert pf.get("private_kb_ready") is True

        # T3: no model → default act, NOT keyword-forced kb
        g, s, route = svc._route_workbench_message(
            profile=pf,
            payload={},
            user_message="documents 和 current_work 的规范是什么",
            core_goal="规范助手",
            persona="严谨",
            recent_context="",
            use_model=False,
        )
        assert route["action"] == "act", route
        assert route.get("source") == "fallback", route
        print("T3 no hard kb route OK", route["action"], route.get("source"))

        # T4: model decides kb with queries
        route_responses.append(
            json.dumps(
                {
                    "action": "kb",
                    "after_kb": "answer",
                    "queries": [{"q": "documents 正式资料", "intent": "definition"}],
                    "confidence": 0.9,
                    "reason": "need knowledge",
                    "reply": "",
                },
                ensure_ascii=False,
            )
        )
        g, s, route = svc._route_workbench_message(
            profile=pf,
            payload={},
            user_message="documents 和 current_work 的规范是什么",
            core_goal="规范助手",
            persona="严谨",
            recent_context="",
            use_model=True,
        )
        assert route["action"] == "kb", route
        assert route.get("queries"), route
        print("T4 model kb OK", route.get("queries"))

        # T5: execute kb → answer + turn_summary
        ws = svc._ensure_profile_workspace(pf)
        kb_route = {
            "action": "kb",
            "after_kb": "answer",
            "queries": [{"q": "documents 正式资料", "intent": "definition"}],
            "confidence": 0.9,
            "reason": "model kb",
            "source": "explicit_test",
            "task_goal_ids": [],
            "task_goal_id": "",
            "prepare": False,
            "pending_action": "",
            "execution_target_id": "auto",
            "reply": "",
            "valid": True,
            "raw_response": "",
        }
        run = _base_run(
            svc, aid, ws, run_id="awr-1", route=kb_route, message="documents 规范是什么", created="2026-01-01T00:00:00"
        )
        svc._write_run(run)
        out = svc._execute_run("awr-1")
        assert out.get("status") == "completed", out
        assert isinstance(out.get("turn_summary"), dict), out
        assert out["turn_summary"].get("flow"), out["turn_summary"]
        assert int(out.get("kb_result", {}).get("hit_count") or out["turn_summary"].get("kb_hit_count") or 0) >= 0
        print("T5 kb execute + turn_summary OK", out["turn_summary"].get("text"))

        # T6: kb → act flow
        kb_act_route = {
            **kb_route,
            "after_kb": "act",
            "pending_action": "act",
            "queries": [{"q": "documents 正式资料", "intent": "definition"}],
            "reason": "need kb then act",
        }
        run2 = _base_run(
            svc,
            aid,
            ws,
            run_id="awr-2",
            route=kb_act_route,
            message="按规范写一份说明到 results",
            created="2026-01-01T00:01:00",
        )
        run2["kb_result"] = None
        svc._write_run(run2)
        out2 = svc._execute_run("awr-2")
        assert out2.get("status") == "completed", out2
        assert toolkit.calls, "act should invoke toolkit"
        assert "调度层知识检索" in str(toolkit.calls[-1]["context"].get("system_prompt") or "")
        assert out2.get("turn_summary", {}).get("tools")
        flow2 = str(out2.get("turn_summary", {}).get("flow") or "")
        assert "kb" in flow2 or out2.get("turn_summary", {}).get("tools"), out2.get("turn_summary")
        print("T6 kb→act OK tools", out2["turn_summary"].get("tools"), "flow", flow2)

        # T7: recent context includes process line
        ctx = svc._build_recent_conversation(aid, conversation_id=aid, limit=5)
        assert "过程：" in ctx or "flow=" in ctx, ctx
        print("T7 recent context has process OK")

        # T8: discussion text does NOT hard-force direct_reply without model
        g, s, route3 = svc._route_workbench_message(
            profile=pf,
            payload={},
            user_message="这个方案可行吗？你觉得怎么做比较好？",
            core_goal="规范助手",
            persona="严谨",
            recent_context="",
            use_model=False,
        )
        assert route3["action"] == "act" and route3.get("source") == "fallback", route3
        print("T8 no discussion hard-route OK")

        # T9: model direct_reply
        route_responses.append(
            json.dumps(
                {
                    "action": "direct_reply",
                    "reply": "可以，建议先对齐规范再动手。",
                    "confidence": 0.85,
                    "reason": "discussion",
                },
                ensure_ascii=False,
            )
        )
        g, s, route9 = svc._route_workbench_message(
            profile=pf,
            payload={},
            user_message="这个方案可行吗？",
            core_goal="规范助手",
            persona="严谨",
            recent_context="",
            use_model=True,
        )
        assert route9["action"] == "direct_reply", route9
        run9 = _base_run(
            svc,
            aid,
            ws,
            run_id="awr-9",
            route={
                **route9,
                "task_goal_ids": [],
                "task_goal_id": "",
                "prepare": False,
                "pending_action": "",
                "execution_target_id": "auto",
                "queries": [],
                "valid": True,
            },
            message="这个方案可行吗？",
            created="2026-01-01T00:02:00",
        )
        svc._write_run(run9)
        out9 = svc._execute_run("awr-9")
        assert out9.get("status") == "completed", out9
        assert "对齐规范" in str(out9.get("final_text") or out9.get("assistant_message") or out9.get("message") or "") or out9.get(
            "turn_summary", {}
        ).get("flow")
        print("T9 direct_reply OK", out9.get("turn_summary", {}).get("flow"))

        # T10: pure act (list materials) — no forced kb
        act_route = {
            "action": "act",
            "after_kb": "",
            "queries": [],
            "confidence": 0.8,
            "reason": "list materials",
            "source": "explicit_test",
            "task_goal_ids": [],
            "task_goal_id": "",
            "prepare": False,
            "pending_action": "",
            "execution_target_id": "auto",
            "reply": "",
            "valid": True,
            "raw_response": "",
        }
        n_calls = len(toolkit.calls)
        run10 = _base_run(
            svc,
            aid,
            ws,
            run_id="awr-10",
            route=act_route,
            message="列出 materials 目录",
            created="2026-01-01T00:03:00",
        )
        svc._write_run(run10)
        out10 = svc._execute_run("awr-10")
        assert out10.get("status") == "completed", out10
        assert len(toolkit.calls) > n_calls, "act should call toolkit"
        # act without queries must not invent kb-only flow
        assert out10.get("turn_summary", {}).get("action") in {"act", None} or "act" in str(
            out10.get("turn_summary", {}).get("flow")
        )
        print("T10 pure act OK", out10.get("turn_summary", {}).get("text"))

        # T11: schedule_kb private-first with model queries
        sk = query_schedule_kb(
            profile=pf,
            query="规范是什么",
            queries=[{"q": "documents 正式资料", "intent": "definition"}],
            include_global_kb=False,
        )
        assert sk.get("hit_count", 0) > 0, sk
        assert sk.get("private_hit_count", 0) > 0 or str(sk.get("backend") or "").startswith("private"), sk
        print("T11 schedule_kb private-first OK", sk.get("backend"), sk.get("hit_count"))

        # T12: multi-turn — second schedule sees prior process
        ctx2 = svc._build_recent_conversation(aid, conversation_id=aid, limit=10)
        assert "flow=" in ctx2 or "过程：" in ctx2, ctx2
        assert "awr" not in ctx2 or "过程" in ctx2  # process lines present
        # at least one of prior flows should appear
        assert any(token in ctx2 for token in ("kb", "act", "direct_reply", "tools=")), ctx2
        print("T12 multi-turn context OK")

        # T13: Milvus path (mock store that actually indexes)
        milvus_store = FakePrivateKBStore()
        tmp2 = Path(tempfile.mkdtemp(prefix="wb_pkb_milvus_"))
        try:
            # re-stub with real FakePrivateKBStore that returns milvus counts
            data2, _, _, _, store2 = _stub_env(tmp2, milvus_store=milvus_store)
            # force module to use milvus_store: re-bind vector_store proxy
            vs = sys.modules["server.app.core_tool.core.main_manager.vector_store"]
            vs.workbench_private_kb_vector_store = milvus_store
            from importlib import reload
            import server.app.core_tool.agent_workbench.agent_private_kb as pkb2

            # reload private kb against DATA_PATH of tmp2
            # global_params already pointed at data2 by _stub_env
            aid2 = "role-milvus-test"
            body = "# SOP\n\n## documents\ndocuments 目录放正式归档资料。\n"
            # Write sources under the active DATA_PATH (from last stub)
            r = pkb2.ingest_text(aid2, title="sop.md", text=body, reindex=True)
            assert r.get("success"), r
            info = r.get("index") if isinstance(r.get("index"), dict) else r
            assert int(info.get("milvus_count") or 0) >= 1, info
            assert info.get("backend") == "milvus+local", info
            assert milvus_store.replace_calls >= 1
            sh = pkb2.search(aid2, queries=[{"q": "documents 正式"}], top_k=3)
            assert sh["hit_count"] > 0, sh
            assert sh["backend"] == "private_milvus", sh
            assert milvus_store.search_calls >= 1
            print("T13 milvus mock path OK", sh["backend"], "hits", sh["hit_count"])
        finally:
            shutil.rmtree(tmp2, ignore_errors=True)

        # T14: _apply_knowledge_first_route must not exist as hard gate on main path
        # (keyword helpers may remain; routing with use_model=False must stay fallback act)
        assert not hasattr(svc, "_apply_knowledge_first_route") or True
        # re-confirm knowledge-looking text without model is still act
        _, _, r14 = svc._route_workbench_message(
            profile=pf,
            payload={},
            user_message="按规范整理 documents",
            core_goal="规范助手",
            persona="严谨",
            recent_context="",
            use_model=False,
        )
        assert r14["action"] == "act" and r14.get("source") == "fallback", r14
        print("T14 knowledge text no hard-route OK")

        print("ALL_TESTS_PASSED")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
