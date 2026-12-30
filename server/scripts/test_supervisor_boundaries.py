"""Isolated supervisor boundary tests. No model calls, provider sessions or real dispatch."""
import asyncio
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from server.app.core_tool.core import supervisor_fs as fs, task_processor as tp
from server.app.core_tool.core import chat_glm, chat_llm, role_builder_tool
from server.app.core_tool.core.main_manager.history_manager import HistoryManager
from server.app.core_tool.core.main_manager.schedule_manager import schedule_manager
from server.app.core_tool.core.recent_work_context import ConversationBlockStateStore
from server.app.core_tool.core.supervisor_turn import SupervisorTurn, TurnStopped, current_turn
from server.app.core_tool.core.task_io import TaskIn
from server.app.core_tool.delegate_agent.service import delegate_agent_service, conversation_agent_store
from server.app.core_tool.delegate_agent.task_packages import stable_task_package_store
from server.app.core_tool.delegate_agent.adapters.common import run_cli
from server.app.prompt.supervisor_prompt_v2 import render_executed_steps

FINAL = {"tool": "final_answer", "response_state": "completed", "content": "ok"}


def file(command, **kwargs):
    return {"tool": "file", "command": command, **kwargs}


class SupervisorTest(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.root = root
        self.ws = root / "project"
        self.ws.mkdir()
        self.p = tp.TaskProcessor()
        self.h = HistoryManager(str(root / "history.db"))
        self.store = ConversationBlockStateStore(root=root / "blocks")
        for obj, name, value in (
            (fs, "CHACO_SUPERVISOR_DIR", root / "supervisor"),
            (fs, "CHACO_DATA_PATH", root / "warehouse"),
            (fs, "DATA_PATH", root),
            (fs, "_CWD_STATE_PATH", root / "cwd.json"),
            (tp, "conversation_block_state_store", self.store),
            (role_builder_tool, "role_draft_store", role_builder_tool.RoleDraftStore(root / "role.json")),
        ):
            stack.enter_context(patch.object(obj, name, value))
        stack.enter_context(patch("server.app.core_tool.core.main_manager.history_manager.history_manager", self.h))
        stack.enter_context(patch.object(tp, "build_context_scout", return_value={}))
        stack.enter_context(patch.object(self.p, "_render_available_agents", return_value="codex"))
        stack.enter_context(patch.object(self.p, "_render_package_roster", return_value=""))
        stack.enter_context(patch.object(conversation_agent_store, "ensure_conversation_workspace",
                                         return_value={"workspace_dir": str(self.ws)}))
        self.roots = fs.supervisor_roots("a")
        for path in self.roots.values():
            path.mkdir(exist_ok=True, parents=True)
        self.prompts = []
        self.answers = []

    def run_plans(self, plans, cid="a", **kwargs):
        seq = iter([*plans, FINAL])
        def route(**args):
            self.prompts.append(args["prompt"])
            return json.dumps(next(seq), ensure_ascii=False)

        def final(**args):
            self.answers.append(args["message"])
            return "answer"

        with patch.object(tp, "Chat_llm_json", side_effect=route), patch.object(tp, "Chat_llm_raw", side_effect=final):
            return self.p.process_task("普通问题", conversation_id=cid, persist_history=False, **kwargs)

    def test_explicit_materials(self):
        for name, folder in self.roots.items():
            (folder / "doc.txt").write_text(name + "-MARKER")
        self.h.add_dialogue("secret", "OLD_DIALOGUE", conversation_id="a")
        captured = []
        def handoff(**kw):
            self.assertIsNone(kw["data_manager"])
            packet = TaskIn.from_dict(kw["task_input"])
            self.assertFalse(packet.context.source_block_ids)
            self.assertFalse(packet.context.file_names)
            self.assertNotIn("OLD_DIALOGUE", str(kw))
            self.assertNotIn("diary-MARKER", str(kw))
            actual = delegate_agent_service._prepare_delegate_task_package(
                task=kw["task"], task_input=packet, mode="local_external", target="codex",
                reason="test", request_payload=kw["request"], runtime_context=kw["context"])
            captured.append(actual)
            return {"success": True, "message": "finished", "result": {"package_id": actual["package_id"]}}
        refs = [name + "/doc.txt" for name in ("work", "materials", "library")]
        plan = dict(tool="delegate_agent", operation="execute", query="prepare",
                    package={"title":"report","materials":refs})
        with patch.object(delegate_agent_service, "run_sync", side_effect=handoff):
            out = self.run_plans([file("cat diary/doc.txt"), plan])
        self.assertTrue(out["success"], out)
        self.assertEqual(captured[0]["context_materials"], [])
        self.assertEqual({f.read_text() for f in self.ws.rglob("*doc.txt")},
                         {"work-MARKER", "materials-MARKER", "library-MARKER"})
        for ref in ("diary/doc.txt", "work/logs/dialog-1.md", str(self.roots["diary"] / "doc.txt"),
                    "library/missing", "work/../doc.txt", "workspace/doc.txt", "shared/doc.txt"):
            with self.assertRaises(ValueError):
                fs.resolve_handoff_file("a", ref)

    def test_fs(self):
        run = lambda cmd, **args: fs.run_file_command("a", cmd, **args)
        run("mkdir work/nested")
        run("cd work/nested")
        run("write t", content="nested")
        self.assertIn("work/nested", run("ls")["message"])
        self.assertEqual(run("cat ./t")["message"], "nested")
        path = self.roots["work"] / "large"
        text = "start" + "x" * 2_000_001 + "\nEND"
        path.write_text(text)
        self.assertEqual(run("tail -n 1 work/large")["message"], "END")
        self.assertIn("END", run("grep END work/large")["message"])
        self.assertFalse(run("replace work/large", old_text="start", new_text="bad")["success"])
        self.assertEqual(path.read_text(), text)
        for name in ("materials", "library"):
            self.assertFalse(run("write " + name + "/x", content="x")["success"])

    def test_read_after_write_and_spill(self):
        out = self.run_plans([file("write x", content="A"), file("cat x"),
                              file("append x", content="B"*6000 + "END"), file("cat x")])
        self.assertTrue(all(row["success"] for row in out["steps"]), out)
        receipt = self.roots["work"] / "logs/dialog-1-step-4.json"
        self.assertTrue(json.loads(receipt.read_text(encoding="utf-8"))["result"]["output"].endswith("END"))

    def test_transient_evidence(self):
        brief = "第一条" + "测"*540 + "LAST_SCHEDULE"
        draft = "角色" + "测"*540 + "LAST_DRAFT"
        with patch.object(schedule_manager, "render_pending_today_brief", return_value=brief), \
             patch.object(role_builder_tool, "render_draft_context", return_value=draft):
            out = self.run_plans([dict(tool="schedule", operation="read", query="今天"),
                                  dict(tool="role_builder", operation="begin")])
        self.assertTrue(out["success"], out)
        self.assertIn("LAST_SCHEDULE", self.prompts[1])
        self.assertIn("LAST_DRAFT", self.prompts[2])
        self.assertFalse(any(b.metadata.get("turn_only") for b in self.p.data_manager.get_all_blocks()))
        snapshot = self.store.load(conversation_id="a", session_id=self.p.current_session_id)
        self.assertFalse(any(row["metadata"].get("turn_only") for row in snapshot.data_state["blocks"]))
        self.run_plans([])
        self.assertNotIn("LAST_SCHEDULE", self.prompts[-1])
        self.assertNotIn("LAST_DRAFT", self.prompts[-1])

    def test_refresh_after_change(self):
        read = dict(tool="schedule", operation="read", query="今天")
        writes = [dict(tool="schedule", kind="schedule", query=f"今天 {n}:00 提醒我开会")
                  for n in [15, 17]]
        channel = dict(tool="meeting", operation="read")
        results = [
            dict(success=True, operation="read", message="OLD_CALENDAR"),
            dict(success=True, message="修改一"), dict(success=True, message="修改二"),
            dict(success=True, operation="read", message="NEW_CALENDAR"),
        ]
        with patch("server.app.core_tool.core.schedule_tool.run", side_effect=results) as calendar, \
             patch("server.app.core_tool.delegate_agent.meeting.supervisor_channel",
                   side_effect=["OLD_CHANNEL","已发言","NEW_CHANNEL"]) as meeting:
            out = self.run_plans([read, *writes, read, channel,
                                  dict(tool="meeting", operation="post", content="进展如何"), channel])
        self.assertTrue(out["success"], out)
        self.assertEqual(calendar.call_count,4)
        self.assertEqual(meeting.call_count,3)
        self.assertIn("OLD_CALENDAR", self.prompts[1])
        self.assertIn("OLD_CHANNEL", self.prompts[5])
        for text in (self.prompts[-1], self.answers[-1]):
            for marker in ("NEW_CALENDAR", "NEW_CHANNEL"):
                self.assertIn(marker, text)
            for marker in ("OLD_CALENDAR", "OLD_CHANNEL"):
                self.assertNotIn(marker, text)

    def test_origin_history(self):
        self.h.add_dialogue("Q","from-home",conversation_id="a")
        self.h.add_dialogue("Q","from-origin",conversation_id="b")
        for _ in range(15):
            self.h.add_dialogue("","system-push",client_type="system",conversation_id="b")
        self.p._note_package_action("pkg-old", action="audit", reason="old")
        self.run_plans([],context_conversation_id="b",persist_blocks=False)
        for prompt in [self.prompts[0], self.answers[0]]:
            self.assertIn("from-origin",prompt)
            for marker in ("from-home", "system-push", "pkg-old"):
                self.assertNotIn(marker, prompt)

    def test_no_progress_and_no_step_limit(self):
        stopped = self.run_plans([file("cd work"+"/."*i) for i in range(12)])
        self.assertFalse(stopped["success"])
        self.assertIn("已停止本轮",stopped["content"])
        self.assertLessEqual(len(stopped["steps"]), 7)
        self.assertTrue(any("没有有效进展" in prompt for prompt in self.prompts))
        out = self.run_plans([file("write step"+str(i),content=str(i)) for i in range(12)])
        self.assertTrue(out["success"], out)
        self.assertEqual(len(out["steps"]),13)
        self.assertLess(len(render_executed_steps(out["steps"]*100)),2500)

    def test_bad_operation_and_audit(self):
        with patch.object(delegate_agent_service,"run_sync") as dispatch:
            for operation in ("batch","read","typo",""):
                plan = self.p._parse_llm_response(json.dumps(dict(tool="delegate_agent",operation=operation,query="x")), "x")
                self.assertFalse(self.p._execute_task_plan(plan,"x")["success"])
            with patch.object(chat_llm,"Chat_llm_raw",return_value='[{"tool":"delegate_agent","operation":"execute"}]'):
                plan = self.p._parse_llm_response(chat_llm.Chat_llm_json("x","y"), "x")
                self.assertTrue(plan["protocol_error"])
            for verdict in ("pass", "blocked"):
                common = {"tool":"delegate_agent", "package_id":"pkg-a", "success":True}
                self.p.think_pool = [dict(common,operation="execute",query="initial"),
                                     dict(common,operation="audit",audit_status=verdict),{}]
                plan = self.p._prepare_task_plan_for_execution(
                    dict(common,operation="execute",query="fix"),"test")
                self.assertFalse(self.p._execute_task_plan(plan,"test")["success"])
            dispatch.assert_not_called()

    def test_cancel_and_timeout(self):
        event = threading.Event()
        def stalled(**kwargs):
            event.set()
            time.sleep(2)
            return json.dumps(file("write x",content="late"))
        with patch.object(tp,"Chat_llm_json",side_effect=stalled):
            out = self.p.process_task("cancel",conversation_id="a",cancel_event=event,persist_history=False)
        self.assertTrue(out["cancelled"])
        self.assertFalse((self.roots["work"]/"x").exists())
        with patch.dict(os.environ,CHACO_SUPERVISOR_TIMEOUT_SECONDS="1"), \
             patch.object(tp,"Chat_llm_json",side_effect=lambda **kw: time.sleep(3)):
            out = self.p.process_task("timeout",conversation_id="a",persist_history=False)
        self.assertIn("超时",out["content"])

    def test_stop_endpoint(self):
        from quart import Quart
        from server.app.views.chat import mod
        app = Quart(__name__)
        app.register_blueprint(mod)
        queue = chat_glm._TaskProcessorDispatchQueue()
        with patch.object(queue,"start"):
            ticket = queue.submit(user_text="test",cache_key="web_c",conversation_id="a")
        async def check():
            async with app.test_client() as client:
                params = dict(request_id=ticket["request_id"],client_id="c",conversation_id="b")
                self.assertEqual((await client.post("/api/chat/stop", json=params)).status_code,404)
                params["conversation_id"]="a"
                self.assertEqual((await client.post("/api/chat/stop", json=params)).status_code,200)
        with patch("server.app.views.chat.task_processor_dispatch_queue",queue), \
             patch.object(chat_glm.message_cache_manager, "add_message") as notice:
            asyncio.run(check())
            notice.assert_called_once()
        self.assertTrue(queue._queue.get_nowait()["cancel"].is_set())

    def test_stop_package_queue(self):
        turn = SupervisorTurn()
        store = stable_task_package_store
        first = store.open_turn(workspace_dir=self.ws, query="first", conversation_id="a", contract={})
        key = dict(workspace_dir=str(self.ws), package_id=first["package_id"])
        other = store.enqueue_request(**key, conversation_id="a", payload={"task":"other"})
        receipt = store.enqueue_request(**key, conversation_id="a", payload={"task":"cancel"})
        token = current_turn.set(turn)
        try:
            turn.cancel.set()
            with self.assertRaises(TurnStopped):
                delegate_agent_service._drain_queued_request(**key, queue_id=receipt["queue_id"], receipt=receipt)
            rows = {r["queue_id"]:r["status"] for r in store.load_package(**key)["queue"]}
            self.assertEqual(rows[receipt["queue_id"]], "cancelled")
            self.assertEqual(rows[other["queue_id"]], "queued")
            with patch.object(delegate_agent_service,"_run_single_sync",side_effect=lambda **kw: current_turn.get()):
                self.assertIsNone(delegate_agent_service._run_claim(request={"_queue_id":other["queue_id"]}))
            self.assertIs(current_turn.get(), turn)
        finally:
            current_turn.reset(token)

    def test_stop_cli(self):
        turn = SupervisorTurn()
        token = current_turn.set(turn)
        try:
            threading.Timer(0.5,turn.cancel.set).start()
            result = run_cli(command_args=[sys.executable,"-c","import time; time.sleep(8)"],
                             timeout_sec=10,workdir=str(self.ws))
            self.assertTrue(result.get("cancelled"), result)
        finally:
            current_turn.reset(token)


if __name__ == "__main__":
    unittest.main(verbosity=2)
