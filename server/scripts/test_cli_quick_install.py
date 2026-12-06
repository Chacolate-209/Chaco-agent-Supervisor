from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from server.app.core_tool.delegate_agent.cli_quick_install import (
    CliInstallJobStore,
    list_cli_install_options,
)


class CliQuickInstallTests(unittest.TestCase):
    def test_catalog_covers_every_supported_settings_provider(self):
        options = list_cli_install_options()
        self.assertEqual(
            set(options),
            {
                "codex",
                "claude",
                "opencode",
                "antigravity",
                "deepseek_harness",
                "qwen",
                "hermes",
            },
        )
        for item in options.values():
            self.assertIn("method", item)
            self.assertIn("requirements", item)
            self.assertIn("direct_install", item)

    def test_unknown_provider_cannot_become_a_shell_argument(self):
        store = CliInstallJobStore()
        with self.assertRaisesRegex(ValueError, "不支持"):
            store.start("codex; Remove-Item C:\\\\")

    def test_manual_only_provider_is_not_started(self):
        store = CliInstallJobStore()
        with self.assertRaisesRegex(ValueError, "仅支持"):
            store.start("deepseek_harness")

    @unittest.skipUnless(os.name == "nt", "direct installer is Windows-only")
    def test_direct_job_uses_canonical_provider_and_reuses_active_job(self):
        store = CliInstallJobStore()
        with patch("server.app.core_tool.delegate_agent.cli_quick_install.threading.Thread") as thread:
            first = store.start("qwen-code")
            second = store.start("qwen")
        self.assertEqual(first["provider"], "qwen")
        self.assertEqual(first["job_id"], second["job_id"])
        thread.assert_called_once()


if __name__ == "__main__":
    unittest.main()

