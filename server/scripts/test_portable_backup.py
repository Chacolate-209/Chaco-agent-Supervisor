from __future__ import annotations

import io
import json
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path

from server.app.runtime.portable_backup import PortableBackupError, PortableBackupService


class PortableBackupServiceTest(unittest.TestCase):
    def _seed(self, root: Path) -> PortableBackupService:
        data = root / "data"
        roles = data / "chaco" / "agent"
        (data / "graphbase").mkdir(parents=True)
        (data / "memory").mkdir(parents=True)
        package = data / "function_packages" / "writer-tools"
        package.mkdir(parents=True)
        role = roles / "role-writer"
        (role / "skills" / "writing").mkdir(parents=True)
        (role / "materials").mkdir(parents=True)
        (role / "results").mkdir(parents=True)

        graph = {
            "memory_facts": {
                "1": {"text": "用户偏好简洁表达", "normalized_key": "preference:concise"}
            },
            "entities": {"1": {"id": "person_1", "name": "用户"}},
        }
        (data / "graphbase" / "knowledge_base.json").write_text(
            json.dumps(graph, ensure_ascii=False), encoding="utf-8"
        )
        (data / "memory" / "working_memory.json").write_text(
            json.dumps([{"text": "待跟进计划"}], ensure_ascii=False), encoding="utf-8"
        )

        conn = sqlite3.connect(data / "chat_history.db")
        try:
            conn.execute("CREATE TABLE memory_episodes (id INTEGER PRIMARY KEY, summary_text TEXT)")
            conn.execute("INSERT INTO memory_episodes (summary_text) VALUES (?)", ("一次任务总结",))
            conn.commit()
        finally:
            conn.close()

        profiles = [
            {
                "id": "role-writer",
                "name": "写作角色",
                "core_goal": "写出可直接使用的文章",
                "cli_provider": "codex",
                "cli_sessions": [{"native_session_id": "machine-only"}],
                "workspace_root": "C:/old-machine/role-writer",
                "knowledgeBases": [{"kb_id": "warehouse-docs"}],
                "function_package_id": "writer-tools",
                "model_config": {"provider": "custom", "api_key": "secret", "model_name": "writer"},
                "avatar_type": "builtin",
                "avatar_value": "slate",
            }
        ]
        (data / "agents.json").write_text(json.dumps(profiles, ensure_ascii=False), encoding="utf-8")
        (role / "ROLE.md").write_text("# 写作角色\n", encoding="utf-8")
        (role / "PREFERENCES.md").write_text("- 保持简洁\n", encoding="utf-8")
        (role / "WORK_LOG.jsonl").write_text('{"task":"写文章"}\n', encoding="utf-8")
        (role / "skills" / "writing" / "SKILL.md").write_text("# Writing\n", encoding="utf-8")
        (role / "materials" / "source.pdf").write_bytes(b"not portable")
        (role / "results" / "article.md").write_text("not portable", encoding="utf-8")
        (package / "package.json").write_text(
            json.dumps({"id": "writer-tools", "title": "写作工具", "tools": []}, ensure_ascii=False),
            encoding="utf-8",
        )
        (package / "main.py").write_text("def run():\n    return 'ok'\n", encoding="utf-8")
        (package / "ignored.pyc").write_bytes(b"cache")
        return PortableBackupService(data, roles, refresh_runtime=False)

    def test_export_and_restore_portable_domains(self):
        with tempfile.TemporaryDirectory() as source_dir, tempfile.TemporaryDirectory() as dest_dir:
            source = self._seed(Path(source_dir))
            payload, manifest = source.export_archive()

            names = {entry["path"] for entry in manifest["files"]}
            self.assertIn("memory/graphbase/knowledge_base.json", names)
            self.assertIn("roles/workspaces/role-writer/skills/writing/SKILL.md", names)
            self.assertIn("roles/function_packages/writer-tools/package.json", names)
            self.assertIn("roles/function_packages/writer-tools/main.py", names)
            self.assertNotIn("roles/groups.json", names)
            self.assertFalse(any(name.endswith(".pyc") for name in names))
            self.assertFalse(any("materials" in name or "results" in name for name in names))

            with zipfile.ZipFile(io.BytesIO(payload)) as archive:
                profiles = json.loads(archive.read("roles/profiles.json"))
            restored_profile = profiles[0]
            self.assertNotIn("workspace_root", restored_profile)
            self.assertEqual(restored_profile["cli_sessions"], [])
            self.assertNotIn("knowledgeBases", restored_profile)
            self.assertNotIn("model_config", restored_profile)
            self.assertEqual(restored_profile["function_package_id"], "writer-tools")

            dest_data = Path(dest_dir) / "data"
            dest_roles = dest_data / "chaco" / "agent"
            destination = PortableBackupService(dest_data, dest_roles, refresh_runtime=False)
            result = destination.import_archive(payload, keep_rollback=False)

            self.assertEqual(result["role_count"], 1)
            self.assertEqual(result["memory_file_count"], 3)
            restored_graph = json.loads((dest_data / "graphbase" / "knowledge_base.json").read_text("utf-8"))
            self.assertEqual(restored_graph["memory_facts"]["1"]["text"], "用户偏好简洁表达")
            self.assertTrue((dest_roles / "role-writer" / "skills" / "writing" / "SKILL.md").exists())
            self.assertTrue((dest_data / "function_packages" / "writer-tools" / "main.py").exists())
            self.assertFalse((dest_roles / "role-writer" / "materials" / "source.pdf").exists())
            self.assertTrue((dest_data / "memory" / "local_search_rebuild_required.json").exists())

    def test_rejects_unregistered_archive_member(self):
        with tempfile.TemporaryDirectory() as source_dir:
            service = self._seed(Path(source_dir))
            payload, _ = service.export_archive()
            source_zip = zipfile.ZipFile(io.BytesIO(payload), "r")
            output = io.BytesIO()
            with source_zip, zipfile.ZipFile(output, "w") as target_zip:
                for info in source_zip.infolist():
                    target_zip.writestr(info.filename, source_zip.read(info.filename))
                target_zip.writestr("../escape.txt", b"bad")
            with self.assertRaises(PortableBackupError):
                service.import_archive(output.getvalue(), keep_rollback=False)


if __name__ == "__main__":
    unittest.main()
