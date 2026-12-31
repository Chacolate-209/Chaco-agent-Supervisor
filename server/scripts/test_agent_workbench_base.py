"""No real CLI launches, credentials, or role files are needed."""
import json
import tempfile
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from server.app.core_tool.agent_workbench._base import BaseMixin, WEEK
from server.app.core_tool.agent_workbench._runs import RunMixin
from server.app.core_tool.agent_workbench._util import UtilMixin


class BaseHarness(BaseMixin, RunMixin, UtilMixin):
    def __init__(self, root):
        self.data_root = root
        self._lock = threading.Lock()
        self._base_lock = threading.Lock()
        self._base_worker = None
        self.people = ["a", "b"]

    def _read_agents(self):
        return [dict(id=k, name=k, cli_provider="codex") for k in self.people]


class BaseTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.service = BaseHarness(Path(temp.name))
        self.calls = []
        self.fail = set()
        mock = patch("server.app.core_tool.agent_workbench._base.ask_resident", self.answer)
        mock.start()
        self.addCleanup(mock.stop)
        self.addCleanup(self.wait)

    def answer(self, profile, prompt, workspace):
        self.assertTrue((workspace / profile["id"]).is_dir())
        context = json.loads(prompt.splitlines()[-1].split("：", 1)[1])
        key = profile["id"]
        self.calls.append((key, context))
        if key in self.fail:
            return "invalid"
        return json.dumps(
            {
                "answers": {i: "答复 " + key for i in context["topics"]},
                "post": key + "留言",
                "route": ["花园", "不存在", "讨论室"],
                "letter": {"text": "来自" + key, "to": "b"},
            }
        )

    def wait(self):
        worker = self.service._base_worker
        if worker:
            worker.join(timeout=5)
            self.assertFalse(worker.is_alive())
        self.assertFalse(self.service._base_read()["queue"])

    def act(self, action, **payload):
        return self.service.base_request({"action": action, **payload})

    def test_snapshot_retry_and_no_social_side_effects(self):
        self.fail.add("b")
        topic = self.act("topic", text="题目", now=True)["topics"][0]
        self.wait()
        state = self.service.base_request()
        self.assertEqual(set(state["topics"][0]["answers"]), {"a"})
        self.assertIn("b", state["topics"][0]["errors"])
        self.assertFalse(state["board"] or state["mail"])
        self.fail.clear()
        self.service.people.append("c")
        self.act("collect", id=topic["id"])
        self.wait()
        self.act("collect", id=topic["id"])
        self.wait()
        self.assertEqual([k for k, _ in self.calls], ["a", "b", "b"])
        self.assertEqual(set(self.service.base_request()["topics"][0]["answers"]), {"a", "b"})

    def test_once_per_day_and_private_delivery(self):
        self.act("mail", text="机密", to="a")
        self.act("topic", text="题目")
        self.act("settings", enabled=True, clock="10:00")
        self.service.tick_base(datetime(2026, 12, 1, 9, 59))
        self.assertFalse(self.calls)
        for _ in range(2):
            self.service.tick_base(datetime(2026, 12, 1, 10, 0))
        self.wait()
        self.assertEqual(len(self.calls), 2)
        a, b = [c for _, c in self.calls]
        self.assertEqual(a["inbox"][0]["text"], "机密")
        self.assertNotIn("机密", str(b))
        self.assertEqual(b["inbox"][0]["text"], "来自a")
        state = self.service.base_request()
        self.assertTrue(state["mail"]["a"][0]["read"])
        self.assertEqual(state["residents"]["a"]["route"], ["花园", "讨论室"])
        self.assertEqual(len(state["board"]), 2)
        self.assertEqual(len(state["mail"]["b"]), 1)
        self.service.tick_base(datetime(2026, 12, 2, 11, 30))
        self.wait()
        self.assertEqual(len(self.calls), 4)
        self.assertFalse(any(c["topics"] or c["inbox"] for _, c in self.calls[2:3]))
        self.assertFalse(self.calls[-1][1]["topics"])

    def test_duplicate_collection_while_in_flight_and_restart(self):
        lock = self.service._role_lock("a")
        with lock:
            t = self.act("topic", text="第一题", now=True)["topics"][0]
            self.act("collect", id=t["id"])
            self.act("topic", text="第二题", now=True)
        self.wait()
        self.assertEqual(len(self.calls), 4)
        self.service = BaseHarness(self.service.data_root)
        self.act("collect", id=t["id"])
        self.wait()
        self.assertEqual(len(self.calls), 4)

    def test_seven_days_and_input_validation(self):
        with patch("time.time", return_value=time.time() - WEEK - 1):
            self.act("post", text="过期")
        self.assertEqual(self.act("post", text="新留言")["board"][0]["sender"], "user")
        self.assertEqual(len(self.service.base_request()["board"]), 1)
        for action, payload in [
            ("settings", {"clock": "25:00"}),
            ("post", {"text": " "}),
            ("mail", {"to": "../b", "text": "a"}),
            ("collect", {"id": "none"}),
        ]:
            with self.assertRaises(ValueError):
                self.act(action, **payload)

    def test_real_codex_adapter_with_stubbed_process(self):
        from server.app.core_tool.agent_workbench._base_cli import ask_resident

        root = self.service.data_root
        (root / "a").mkdir()
        answer = json.dumps({"answers": {"t": "hello"}})
        result = {
            "success": True,
            "stdout": json.dumps(
                {"type": "item.completed", "item": {"type": "agent_message", "text": answer}}
            ),
        }
        delegate = "server.app.core_tool.delegate_agent."
        with patch(delegate + "adapters.codex_cli.run_cli", return_value=result) as runner, patch(
            delegate + "config.DelegateAgentConfigStore.load",
            return_value={"providers": {"codex": {"enabled": True}}},
        ), patch(delegate + "run_controller.cli_run_controller") as controller, patch(
            delegate + "token_usage.token_usage_manager"
        ) as usage:
            controller.is_cancel_requested.return_value = False
            self.assertEqual(ask_resident(self.service._read_agents()[0], "hello", root), answer)
            args = runner.call_args.kwargs
            self.assertIn("read-only", args["command_args"])
            self.assertIn("--ephemeral", args["command_args"])
            self.assertEqual(args["workdir"], str(root))
            self.assertEqual(args["stdin_text"], "hello")
            self.assertEqual(usage.record_result.call_args.kwargs["agent_id"], "a")


if __name__ == "__main__":
    unittest.main()
