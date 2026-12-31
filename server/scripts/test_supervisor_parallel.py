"""Concurrency checks. Uses temporary stores and synthetic model responses."""
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from server.app.core_tool.core import chat_glm as chat
from server.app.core_tool.core import task_processor as tp
from server.app.core_tool.core.main_manager.history_manager import HistoryManager
from server.app.core_tool.core.main_manager.memory_identity import SHARED_CONVERSATION_ID as HOME
from server.app.core_tool.core.main_manager.schedule_scheduler import ScheduleScheduler
from server.app.core_tool.core.main_manager.vector_store import LocalSearchIndex
from server.app.core_tool.core.recent_work_context import ConversationBlockStateStore
from server.app.core_tool.core import supervisor_fs as fs


def wait_until(check, timeout=6):
    end = time.monotonic() + timeout
    while not check():
        if time.monotonic() > end:
            raise AssertionError("timed out waiting for " + str(check))
        time.sleep(0.01)


class ParallelDispatch(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, CHACO_TASK_PROCESSOR_WORKERS="4",
                                     CHACO_TASK_PROCESSOR_QUEUE_SIZE="16"))
        self.queue = chat._TaskProcessorDispatchQueue()
        self.enterContext(patch.object(chat, "task_processor_dispatch_queue", self.queue))
        self.enterContext(patch.object(chat, "system_state"))
        self.client = "test-" + str(time.monotonic_ns())
        self.key = "web_" + self.client
        self.addCleanup(chat.message_cache_manager.clear_messages, self.key)

    def send(self, cid, text):
        return chat.give_chat(text, client_id=self.client, conversation_id=cid)

    def drain(self):
        wait_until(lambda: not self.queue.get_stats()["inflight_tasks"])

    def test_fifo_parallel_and_stop(self):
        started = []
        release = threading.Event()
        def run(text, key, cid, *, cancel_event, **kw):
            started.append(text)
            if text == "a1":
                release.wait(8)
            if text == "b":
                cancel_event.wait(8)
        with patch.object(chat, "_run_task_processor", side_effect=run):
            try:
                self.send("A", "a1")
                for i in range(2, 9):
                    self.send("A", "a"+str(i))
                b = self.send("B", "b")
                self.send("C", "c")
                wait_until(lambda: "c" in started)
                self.assertEqual(set(started), {"a1", "b", "c"})
                self.assertTrue(self.queue.is_pending(b["request_id"], self.key, "B"))
                self.assertFalse(self.queue.is_pending(b["request_id"], self.key, "A"))
                self.assertFalse(self.queue.cancel(b["request_id"], self.key, "A"))
                self.assertTrue(self.queue.cancel(b["request_id"], self.key, "B"))
                wait_until(lambda: self.queue.get_stats()["active_tasks"] == 1)
                self.assertEqual(self.queue.get_stats()["queue_size"], 7)
                with self.queue.reserve_idle("A") as idle:
                    self.assertFalse(idle)
            finally:
                release.set()
            self.drain()
            self.assertEqual([x for x in started if x.startswith("a")], ["a"+str(i) for i in range(1,9)])

    def test_four_real_processors_and_recovery(self):
        barrier = threading.Barrier(4, timeout=10)
        instances = []
        gate = threading.Lock()
        def process(processor, text, **opts):
            with gate:
                instances.append(processor)
            cid = opts["conversation_id"]
            if text.startswith("first"):
                barrier.wait()
            chat.message_cache_manager.add_message(opts["cache_key"], {"type":"message","content":text})
            return {"success": True, "content": cid}
        with patch.dict(os.environ, CHACO_TASK_PROCESSOR_WORKERS=""), patch.object(tp.TaskProcessor, "process_task", process):
            self.queue = chat.task_processor_dispatch_queue = chat._TaskProcessorDispatchQueue()
            self.assertEqual(self.queue.get_stats()["max_workers"], 4)
            tickets = {cid:self.send(cid, "first-"+cid) for cid in "ABCD"}
            self.drain()
            self.send("A","second")
            self.drain()
        self.assertEqual(len({id(p.data_manager) for p in instances}), 5)
        self.assertEqual(self.queue.get_stats()["completed_total"], 5)
        from quart import Quart
        from server.app.views.chat import mod
        app = Quart(__name__)
        app.register_blueprint(mod)
        async def check():
            async with app.test_client() as client:
                for cid, ticket in tickets.items():
                    response = await client.get("/api/chat/messages", query_string={
                        "client_id":self.client, "conversation_id":cid, "request_id":ticket["request_id"]})
                    data = await response.get_json()
                    self.assertIs(data["pending"], False)
                    rows = data["messages"]
                    self.assertTrue(all(row["conversation_id"] == cid for row in rows))
                    self.assertEqual([row["content"] for row in rows if row["type"]=="message"],["first-"+cid])
        with patch("server.app.views.chat.task_processor_dispatch_queue", self.queue):
            asyncio.run(check())

    def test_restore_blocks_between_runs_without_cross_talk(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        store = ConversationBlockStateStore(root=base / "blocks")
        history = HistoryManager(str(base / "test.db"))
        for obj, name, value in (
            (fs, "CHACO_SUPERVISOR_DIR", base / "supervisor"),
            (fs, "CHACO_DATA_PATH", base / "warehouse"),
            (fs, "DATA_PATH", base),
            (fs, "_CWD_STATE_PATH", base / "cwd.json"),
            (tp, "conversation_block_state_store", store),
        ):
            self.enterContext(patch.object(obj, name, value))
        manager = "server.app.core_tool.core.main_manager."
        self.enterContext(patch(manager + "history_manager.history_manager", history))
        self.enterContext(patch(manager + "session_entity_extractor.session_entity_extractor"))
        self.enterContext(patch(manager + "context_compression.context_compression_store.maybe_compress_async"))
        self.enterContext(patch.object(tp, "build_context_scout", return_value={}))
        self.enterContext(patch.object(tp.TaskProcessor, "_render_available_agents", return_value=""))
        self.enterContext(patch.object(tp.TaskProcessor, "_render_package_roster", return_value=""))
        barrier = threading.Barrier(2, timeout=4)
        prompts = []
        def route(**args):
            prompts.append(args["prompt"])
            if "again-iris" not in args["prompt"]:
                barrier.wait()
            return json.dumps({"tool":"final_answer", "response_state":"completed", "content":"ok"})
        self.enterContext(patch.object(tp, "Chat_llm_json", side_effect=route))
        self.enterContext(patch.object(tp, "Chat_llm_raw", return_value="ok"))
        self.send("A", "first-iris")
        self.send("A", "again-iris")
        self.send("B", "first-orchid")
        self.drain()
        self.assertEqual(len(prompts), 3)
        for cid, own, other in (("A","iris","orchid"), ("B","orchid","iris")):
            state = store.load(conversation_id=cid, session_id=tp.get_memory_owner_session_id())
            blocks = str(state.data_state["blocks"])
            self.assertIn("first-" + own, blocks)
            self.assertNotIn("first-" + other, blocks)
        self.assertIn("first-iris", prompts[-1])
        self.assertIn("again-iris", prompts[-1])
        self.assertNotIn("first-orchid", prompts[-1])

    def test_schedule_joins_home_fifo(self):
        started = []
        release = threading.Event()
        def process(processor, text, **opts):
            started.append((text,processor,opts))
            if text == "one":
                release.wait(8)
            return {"success":True,"content":text}
        with patch.object(tp.TaskProcessor, "process_task", process), ThreadPoolExecutor(1) as executor:
            try:
                self.send(HOME,"one")
                self.send(HOME,"two")
                wait_until(lambda: len(started) == 1)
                wake = executor.submit(ScheduleScheduler._run_supervisor, "wake", context_conversation_id="source")
                wait_until(lambda: len(self.queue._queue) == 2)
                self.send("","three")
                self.send("B","parallel")
                wait_until(lambda: len(started) == 2)
                self.assertEqual([r[0] for r in started], ["one","parallel"])
            finally:
                release.set()
            self.assertEqual(wake.result(timeout=5)["content"],"wake")
            self.drain()
        self.assertEqual([r[0] for r in started], ["one","parallel","two","wake","three"])
        self.assertEqual(len({id(r[1]) for r in started}),5)
        wake_opts = started[3][2]
        self.assertEqual(wake_opts["conversation_id"],HOME)
        self.assertEqual(wake_opts["context_conversation_id"],"source")
        self.assertFalse(wake_opts["persist_blocks"] or wake_opts["persist_history"])

    def test_single_worker_queue_backpressure_and_failure(self):
        with patch.dict(os.environ, CHACO_TASK_PROCESSOR_WORKERS="1", CHACO_TASK_PROCESSOR_QUEUE_SIZE="1"):
            self.queue = chat.task_processor_dispatch_queue = chat._TaskProcessorDispatchQueue()
        release = threading.Event()
        seen = []
        def process(text, *args, **kwargs):
            seen.append(text)
            if text == "first":
                release.wait(6)
                raise ValueError("test exception")
        with patch.object(chat,"_run_task_processor",side_effect=process):
            try:
                self.send("A","first")
                wait_until(lambda: seen)
                b = self.send("B","second")
                self.assertEqual(self.send("C","reject")["task_error"],"queue_full")
                self.assertTrue(self.queue.cancel(b["request_id"],self.key,"B"))
                self.assertFalse(self.queue.is_pending(b["request_id"],self.key,"B"))
                self.assertEqual(self.send("A","last")["task_status"],"queued")
                self.assertEqual(seen,["first"])
            finally:
                release.set()
            self.drain()
        self.assertEqual(seen,["first","last"])
        stats = self.queue.get_stats()
        self.assertEqual((stats["rejected_total"],stats["completed_total"],stats["failed_total"]),(1,1,1))

    def test_state_and_shared_stores(self):
        from server.app.core_tool.core.system_state import system_state
        with patch.object(system_state,"_notify"):
            for name in ["running","running","output","output"]:
                system_state.activate(name)
            system_state.deactivate("output")
            self.assertEqual(system_state.current,"output")
            system_state.deactivate("output")
            system_state.deactivate("running")
            self.assertEqual(system_state.current,"running")
            system_state.deactivate("running")
            self.assertEqual(system_state.current,"idle")
        with tempfile.TemporaryDirectory() as temp, patch(
            "server.app.core_tool.core.main_manager.context_compression.context_compression_store.maybe_compress_async"
        ):
            h = HistoryManager(str(Path(temp)/"history.db"))
            index = LocalSearchIndex(dim=3, db_path=Path(temp)/"index.db")
            def store(cid):
                for n in range(12):
                    key = cid+str(n)
                    h.add_dialogue(key, "out",conversation_id=cid)
                    index.upsert("test",key,"shared "+key,{},[0.,1.,0.])
                    self.assertTrue(index.exists("test",key))
                    self.assertTrue(index.search("test","shared",None,5))
            try:
                with ThreadPoolExecutor(4) as pool:
                    list(pool.map(store,"ABCD"))
                self.assertEqual(len(index.ids("test")),48)
                for cid in "ABCD":
                    self.assertEqual(len(h.get_conversation_records(cid)),12)
            finally:
                index.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
