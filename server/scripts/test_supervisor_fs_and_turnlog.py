from __future__ import annotations

import json
import sys
import threading
import uuid
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.core import supervisor_fs


def verify_file_commands() -> None:
    with TemporaryDirectory() as directory:
        root = Path(directory).resolve()
        roots = {
            "work": root / "work",
            "diary": root / "diary",
            "library": root / "library",
            "materials": root / "materials",
        }
        for path in roots.values():
            path.mkdir(parents=True)
        (roots["library"] / "read.md").write_text("资料库内容", encoding="utf-8")
        with (
            patch.object(supervisor_fs, "supervisor_roots", return_value=roots),
            patch.object(supervisor_fs, "_CWD_STATE_PATH", root / "cwd.json"),
        ):
            def run(command, **kwargs):
                return supervisor_fs.run_file_command("conv-fs", command, **kwargs)

            assert run("pwd")["message"] == "/work"
            assert run("write notes.md", content="第一行")["success"]
            assert run("append notes.md", content="\n第二行")["success"]
            assert run("replace notes.md", old_text="第一行", new_text="改过")["success"]
            assert "改过" in run("cat work/notes.md")["message"]
            assert "第二行" in run("tail -n 1 work/notes.md")["message"]
            assert "改过" in run("grep -n 改过 work")["message"]
            assert "notes.md" in run("find work notes.md")["message"]
            assert run("cd work")["message"].endswith("/work")
            assert run("mkdir sub")["success"]
            assert run("cat library/read.md")["success"]
            with zipfile.ZipFile(roots["work"] / "sample.docx", "w") as archive:
                archive.writestr(
                    "word/document.xml",
                    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                    "<w:body><w:p><w:r><w:t>文档提取测试</w:t></w:r></w:p></w:body></w:document>",
                )
            extracted = run("extract work/sample.docx")
            assert extracted["success"] and "文档提取测试" in extracted["message"]
            assert not run("write library/deny.md", content="x")["success"]
            assert not run("rm library/read.md")["success"]
            assert not run("cat ../outside.md")["success"]
            assert not run("write /etc/passwd", content="x")["success"]
            assert not run("rm -rf /work")["success"]
            assert not run("unknown-command")["success"]
            assert run("write diary/tmp.md", content="diary")["success"]
            assert run("rm diary/tmp.md")["success"]
            print("file command tests passed")


def verify_file_batch() -> None:
    with TemporaryDirectory() as directory:
        root = Path(directory).resolve()
        roots = {
            "work": root / "work",
            "diary": root / "diary",
            "library": root / "library",
            "materials": root / "materials",
        }
        for path in roots.values():
            path.mkdir(parents=True)
        with (
            patch.object(supervisor_fs, "supervisor_roots", return_value=roots),
            patch.object(supervisor_fs, "_CWD_STATE_PATH", root / "cwd.json"),
        ):
            results = supervisor_fs.run_file_batch(
                "conv-batch",
                [
                    {"command": "write batch.md", "content": "第一行\n"},
                    "cat work/batch.md",
                    {"command": "append batch.md", "content": "第二行\n"},
                    "cat work/batch.md",
                    "ls work",
                ],
            )
            assert [item["success"] for item in results] == [True] * 5, results
            assert "第一行" in results[1]["message"], results[1]
            assert "第一行" in results[3]["message"] and "第二行" in results[3]["message"], results[3]
            assert results[4].get("read_result") is True

            for invalid in (
                "cat work/batch.md",
                [],
                ["cat work/batch.md"] * 9,
                [{"command": "cat work/batch.md\nls work"}],
            ):
                try:
                    supervisor_fs.run_file_batch("conv-batch", invalid)
                except ValueError:
                    pass
                else:
                    raise AssertionError(f"invalid batch was accepted: {invalid!r}")

            # Two safe reads must overlap; writes and cd are exclusive barriers.
            barrier = threading.Barrier(2, timeout=3)
            events: list[tuple[str, str]] = []
            event_lock = threading.Lock()

            def fake(conversation_id, command, **kwargs):
                with event_lock:
                    events.append(("start", command))
                if command in {"cat work/left.md", "cat work/right.md"}:
                    barrier.wait()
                with event_lock:
                    events.append(("end", command))
                return {
                    "success": True,
                    "message": command,
                    "read_result": command.startswith("cat "),
                    "changed": False if command.startswith("cat ") else True,
                    "command": command,
                }

            with patch.object(supervisor_fs, "run_file_command", side_effect=fake):
                parallel_results = supervisor_fs.run_file_batch(
                    "conv-batch",
                    [
                        "cat work/left.md",
                        "cat work/right.md",
                        "write work/after.md",
                        "cat work/after.md",
                    ],
                )
            assert [item["command"] for item in parallel_results] == [
                "cat work/left.md",
                "cat work/right.md",
                "write work/after.md",
                "cat work/after.md",
            ], parallel_results
            by_command = {command: event for event, command in events}
            assert events.index(("end", "cat work/left.md")) < events.index(("start", "write work/after.md"))
            assert events.index(("end", "cat work/right.md")) < events.index(("start", "write work/after.md"))
            assert events.index(("end", "write work/after.md")) < events.index(("start", "cat work/after.md"))
            assert "cat work/after.md" in by_command
            print("file batch tests passed")


def verify_file_batch_tool() -> None:
    from server.app.core_tool.core.task_processor import TaskProcessor

    with TemporaryDirectory() as directory:
        root = Path(directory).resolve()
        roots = {
            "work": root / "work",
            "diary": root / "diary",
            "library": root / "library",
            "materials": root / "materials",
        }
        for path in roots.values():
            path.mkdir(parents=True)
        (roots["work"] / "a.md").write_text("A 文件正文", encoding="utf-8")
        (roots["work"] / "b.md").write_text("B 文件正文", encoding="utf-8")
        processor = TaskProcessor()
        processor.current_conversation_id = "conv-batch-tool"
        with (
            patch.object(supervisor_fs, "supervisor_roots", return_value=roots),
            patch.object(supervisor_fs, "_CWD_STATE_PATH", root / "cwd.json"),
        ):
            response = processor._file_command(
                {
                    "tool": "file",
                    "params": {
                        "command": "",
                        "commands": ["cat work/a.md", "cat work/b.md", "cat work/missing.md"],
                        "content": None,
                        "old_text": None,
                        "new_text": None,
                    },
                },
                "批量读两个文件",
            )
            assert response["success"] is True, response
            assert response["result"]["batch"] is True
            assert response["result"]["failed_count"] == 1, response["result"]
            ids = response["result"]["data_block_ids"]
            assert len(ids) == 2, response["result"]
            bodies = [processor.data_manager.get_block(block_id).data for block_id in ids]
            assert "A 文件正文" in bodies[0] and "B 文件正文" in bodies[1], bodies
            assert "资料块 #" in response["message"], response["message"]
            assert "失败" in response["message"], response["message"]
        print("file batch tool tests passed")


def verify_turn_log_blocks() -> None:
    from server.app.core_tool.core.recent_work_context import conversation_block_state_store
    from server.app.core_tool.core.task_processor import TaskProcessor

    with TemporaryDirectory() as directory:
        root = Path(directory).resolve()
        work = root / "work"
        diary = root / "diary"
        library = root / "library"
        materials = root / "materials"
        for path in (work, diary, library, materials):
            path.mkdir(parents=True)
        roots = {
            "work": work,
            "diary": diary,
            "library": library,
            "materials": materials,
        }
        conversation_id = f"conv-turn-log-test-{uuid.uuid4().hex[:8]}"
        processor = TaskProcessor()
        responses = iter(
            [
                json.dumps(
                    {"tool": "file", "command": "write notes.md", "content": "回合日志", "think": "写文件"},
                    ensure_ascii=False,
                ),
                json.dumps(
                    {"tool": "file", "command": "cat notes.md", "think": "读文件"},
                    ensure_ascii=False,
                ),
                json.dumps(
                    {"tool": "final_answer", "response_state": "completed", "content": "写好了", "think": "收口"},
                    ensure_ascii=False,
                ),
                json.dumps(
                    {"tool": "final_answer", "response_state": "completed", "content": "这一轮没有操作", "think": "收口"},
                    ensure_ascii=False,
                ),
            ]
        )
        seen: list[dict] = []

        def fake_json(*args, **kwargs):
            logs = [
                block
                for block in processor.data_manager.get_all_blocks()
                if block.metadata.get("internal_log")
            ]
            seen.append(
                {
                    "ids": [block.id for block in logs],
                    "pinned": [bool(block.metadata.get("pinned")) for block in logs],
                    "summaries": [block.summary for block in logs],
                    "first_context": processor._get_context_block_ids()[:1],
                }
            )
            return next(responses)

        with (
            patch.object(supervisor_fs, "supervisor_roots", return_value=roots),
            patch.object(supervisor_fs, "supervisor_work_dir", return_value=work),
            patch.object(supervisor_fs, "_CWD_STATE_PATH", root / "cwd.json"),
            patch("server.app.core_tool.core.task_processor.Chat_llm_json", side_effect=fake_json),
            patch("server.app.core_tool.core.task_processor.Chat_llm_raw", return_value="写好了。"),
        ):
            first = processor.process_task(
                "把回合日志写好",
                conversation_id=conversation_id,
                persist_history=False,
            )
            second = processor.process_task(
                "再说一句",
                conversation_id=conversation_id,
                persist_history=False,
            )
            assert first["success"], first
            assert second["success"], second
            logs = [
                block
                for block in processor.data_manager.get_all_blocks()
                if block.metadata.get("internal_log")
            ]
            assert len(logs) == 2, [block.id for block in logs]
            first_log = next(block for block in logs if "对话第 1 次回答内容" in block.summary)
            second_log = next(block for block in logs if "对话第 2 次回答内容" in block.summary)
            assert not first_log.metadata.get("pinned")
            assert not second_log.metadata.get("pinned")
            assert "置顶｜" not in first_log.summary and "置顶｜" not in second_log.summary
            body = str(first_log.data or "")
            assert f"对话ID：{conversation_id}" in body
            assert "## 用户输入\n把回合日志写好" in body
            assert "write notes.md" in body and "cat notes.md" in body
            assert "工具调用与返回" in body
            assert seen[0]["pinned"] == [True], seen[0]
            assert seen[0]["first_context"] == seen[0]["ids"], seen[0]
            assert seen[3]["ids"], seen[3]
            # Turn two has a new pinned log; the first turn's log is now a
            # normal block and is no longer at the pinned position.
            assert seen[3]["pinned"][-1] is True, seen[3]
            assert seen[3]["first_context"] == [seen[3]["ids"][-1]], seen[3]
            assert (work / "logs" / "dialog-1.md").is_file()
            assert (work / "logs" / "dialog-2.md").is_file()
            conversation_block_state_store.delete(
                conversation_id=conversation_id,
                session_id=processor.current_session_id or "",
            )
            print("turn log tests passed")


def main() -> int:
    verify_file_commands()
    verify_file_batch()
    verify_file_batch_tool()
    verify_turn_log_blocks()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
