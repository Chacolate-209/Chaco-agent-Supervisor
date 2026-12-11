#!/usr/bin/env python3
"""HTTP smoke for lightweight worker via Quart test client."""

from __future__ import annotations

import asyncio
import io
import importlib.util
import json
import os
import sys
import tempfile
from unittest.mock import Mock, patch
from pathlib import Path

from werkzeug.datastructures import FileStorage

ROOT = Path(__file__).resolve().parents[2]
WORKER_PROJECT = ROOT / "chaco_worker"
for p in (str(WORKER_PROJECT), str(ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)


def _load_children_module(data_path: Path):
    """Load children.py without importing heavy delegate_agent package init."""
    # Ensure global_params DATA_PATH points at temp before import side effects.
    os.environ.setdefault("CHACO_DATA_PATH", str(data_path.parent))
    mod_path = ROOT / "server/app/core_tool/delegate_agent/children.py"
    spec = importlib.util.spec_from_file_location("chaco_children_mod", mod_path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    # Provide a minimal stub for global_params used by children.py
    import types

    gp = types.ModuleType("server.app.core_tool.core.global_params")
    gp.DATA_PATH = str(data_path.parent)
    gp.CHACO_DATA_PATH = str(data_path / "chaco")
    # Keep worker-upload smoke artifacts inside this test's temporary directory;
    # DATA_PATH alone otherwise resolves its temp sibling shared by test runs.
    gp.CHACO_TEMP_DIR = str(data_path / "chaco" / "temp")
    gp.PROJECT_ROOT = str(ROOT)
    sys.modules["server.app.core_tool.core.global_params"] = gp
    # children imports WORKER_PROTOCOL from chaco_worker — fine
    # children imports requests — required
    spec.loader.exec_module(mod)

    # Redirect registry path into temp
    mod.children_registry_path = lambda: (data_path / "remote_devices" / "workers.json").resolve()
    return mod


async def _async_main() -> int:
    os.environ["CHACO_WORKER_SHARED_TOKEN"] = "smoke-token-http"
    os.environ["CHACO_WORKER_ALLOW_EMPTY_TOKEN"] = "0"

    with tempfile.TemporaryDirectory(prefix="worker-http-") as tmp:
        tmp_path = Path(tmp)
        from chaco_worker.app import create_worker_app
        from chaco_worker.config import WorkerConfig
        from chaco_worker.run_store import RunStore

        cfg = WorkerConfig(
            host="127.0.0.1",
            port=17111,
            shared_token="smoke-token-http",
            worker_id="worker-http-smoke",
            display_name="http-smoke",
            data_root=tmp_path / "worker",
            dry_run_default=True,
        )
        app = create_worker_app(cfg)
        client = app.test_client()

        bad = await client.get("/v1/node-info")
        assert bad.status_code == 401, bad.status_code

        # The floating panel is a separate webview origin, so the Worker must
        # answer its CORS preflight and echo only panel origins.
        preflight = await client.options(
            "/v1/panel/snapshot",
            headers={
                "Origin": "http://tauri.localhost",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "authorization",
            },
        )
        assert preflight.status_code in {200, 204}, preflight.status_code
        assert preflight.headers.get("Access-Control-Allow-Origin") == "http://tauri.localhost", dict(preflight.headers)
        foreign = await client.get("/health", headers={"Origin": "https://example.com"})
        assert "Access-Control-Allow-Origin" not in foreign.headers, dict(foreign.headers)
        print("PANEL_CORS_OK")

        info = await client.get("/v1/node-info", headers={"Authorization": "Bearer smoke-token-http"})
        assert info.status_code == 200, await info.get_data(as_text=True)
        body = await info.get_json()
        assert body.get("role") == "helper"
        caps = body.get("caps", {})
        # A Worker is a node plus local CLIs, not an embedded agent toolkit.
        assert caps.get("local_cli") is True, caps
        assert caps.get("allow_master_cli") is False, caps
        assert "toolkit" not in caps and "native_cli" not in caps, caps
        print("NODE_INFO_OK", body.get("worker_id"), "cli=", caps.get("cli"))

        snapshot = await client.get("/v1/panel/snapshot", headers={"Authorization": "Bearer smoke-token-http"})
        assert snapshot.status_code == 200, await snapshot.get_data(as_text=True)
        worker_body = (await snapshot.get_json()).get("worker", {})
        agents = worker_body.get("agents", [])
        assert isinstance(agents, list), agents
        assert not any(agent.get("id") == "chaco-native" for agent in agents), agents
        assert "allow_master_cli" in worker_body, worker_body
        print("PANEL_AGENTS_OK", [agent.get("id") for agent in agents])

        # The panel selects a default executor and can grant master-issued CLI
        # work; both are Worker-owned plain config next to Worker data.
        with patch("chaco_worker.app.local_cli.is_executor_available", return_value=True):
            chosen = await client.post(
                "/v1/panel/executors/default",
                headers={"Authorization": "Bearer smoke-token-http"},
                json={"cli_id": "dsh"},
            )
        assert chosen.status_code == 200, await chosen.get_data(as_text=True)
        assert (await chosen.get_json()).get("default_cli") == "deepseek_harness"
        granted = await client.post(
            "/v1/panel/executors/master-cli",
            headers={"Authorization": "Bearer smoke-token-http"},
            json={"enabled": True},
        )
        assert granted.status_code == 200, await granted.get_data(as_text=True)
        assert (await granted.get_json()).get("allow_master_cli") is True
        refreshed = await client.get("/v1/panel/snapshot", headers={"Authorization": "Bearer smoke-token-http"})
        refreshed_worker = (await refreshed.get_json()).get("worker", {})
        assert refreshed_worker.get("default_cli") == "deepseek_harness", refreshed_worker
        print("EXECUTOR_SETTINGS_OK")

        # The endpoint resolves the binary itself; mock the terminal spawn.
        with patch("chaco_worker.app.local_cli.open_terminal", return_value=(True, "dsh.cmd")) as open_terminal:
            launched = await client.post(
                "/v1/panel/executors/terminal",
                headers={"Authorization": "Bearer smoke-token-http"},
                json={"cli_id": "dsh"},
            )
        assert launched.status_code == 200, await launched.get_data(as_text=True)
        assert (await launched.get_json()).get("success") is True
        open_terminal.assert_called_once_with("deepseek_harness")
        print("EXECUTOR_TERMINAL_OK")

        # A panel-started local task is an ordinary run record with origin
        # local_panel and the chosen CLI, executed in the background.
        fake_cli_result = {
            "success": True,
            "cli_id": "deepseek_harness",
            "text": "panel task done",
            "error": "",
            "returncode": 0,
            "duration_ms": 5,
            "command": ["dsh"],
        }
        # Keep the CLI stub patched until the background job has finished:
        # the worker runs the task on its own thread after the response.
        with patch("chaco_worker.app.local_cli.is_executor_available", return_value=True), patch(
            "chaco_worker.app.local_cli.run_task", return_value=fake_cli_result
        ):
            started = await client.post(
                "/v1/panel/agents/run",
                headers={"Authorization": "Bearer smoke-token-http"},
                json={"cli_id": "dsh", "goal": "panel local task"},
            )
            assert started.status_code == 200, await started.get_data(as_text=True)
            started_body = await started.get_json()
            assert started_body.get("accepted") is True, started_body
            local_run_id = started_body["run"]["run_id"]
            for _ in range(100):
                current = await client.get(
                    f"/v1/runs/{local_run_id}",
                    headers={"Authorization": "Bearer smoke-token-http"},
                )
                current_body = await current.get_json()
                if current_body.get("run", {}).get("status") in {"succeeded", "failed"}:
                    break
                await asyncio.sleep(0.05)
        assert current_body["run"]["status"] == "succeeded", current_body
        assert current_body["run"]["meta"].get("origin") == "local_panel", current_body
        assert current_body["run"]["meta"].get("cli_id") == "deepseek_harness", current_body
        print("PANEL_RUN_OK", local_run_id)

        run = await client.post(
            "/v1/runs",
            headers={"Authorization": "Bearer smoke-token-http"},
            json={"goal": "http smoke", "dry_run": True, "sync": True},
        )
        assert run.status_code == 200, await run.get_data(as_text=True)
        payload = await run.get_json()
        assert payload.get("success"), payload
        run_id = payload["run"]["run_id"]
        print("RUN_OK", run_id, payload["run"]["status"])

        out = Path(payload["run"]["meta"]["run_root"]) / "out" / "hello.txt"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("hello-worker", encoding="utf-8")
        store = RunStore(cfg.runs_dir)
        store.update(run_id, artifacts=[{"path": "hello.txt", "name": "hello.txt", "size": 12}])

        listed = await client.get(
            f"/v1/runs/{run_id}/artifacts",
            headers={"Authorization": "Bearer smoke-token-http"},
        )
        assert listed.status_code == 200, await listed.get_data(as_text=True)
        dl = await client.get(
            f"/v1/runs/{run_id}/artifacts/hello.txt",
            headers={"Authorization": "Bearer smoke-token-http"},
        )
        assert dl.status_code == 200, await dl.get_data(as_text=True)
        assert await dl.get_data() == b"hello-worker"
        print("ARTIFACT_OK")

        # Master-side children client against in-process worker is awkward without HTTP server;
        # validate registry helpers + that probe URL shape is correct.
        children_api = _load_children_module(tmp_path)
        children_api.upsert_child(
            {
                "child_id": "child-http-smoke",
                "name": "http-smoke",
                "host": "127.0.0.1",
                "port": 17111,
                "token": "smoke-token-http",
            }
        )
        child = children_api.get_child("child-http-smoke")
        assert child and child["transport"]["base_url"].endswith(":17111")
        # Model settings are owned by the main system. The paired Worker gets
        # a task-time-only profile; the panel snapshot itself never contains
        # the profile or API key.
        with patch.dict(
            os.environ,
            {
                "AGENT_TOOLKIT_LLM_API_KEY": "worker-profile-test-key",
                "AGENT_TOOLKIT_LLM_BASE_URL": "https://model.test/v1",
                "AGENT_TOOLKIT_LLM_MODEL_NAME": "worker-profile-test-model",
            },
            clear=False,
        ):
            profile_result = children_api.build_child_agent_runtime_profile("child-http-smoke")
        assert profile_result.get("success") is True, profile_result
        profile = profile_result.get("profile") or {}
        assert {
            "api_key": profile.get("api_key"),
            "base_url": profile.get("base_url"),
            "model_name": profile.get("model_name"),
        } == {
            "api_key": "worker-profile-test-key",
            "base_url": "https://model.test/v1",
            "model_name": "worker-profile-test-model",
        }, profile
        # The Worker now also receives an optional one-session vision profile
        # for local screenshot questions; it remains process-only and is never
        # part of a panel snapshot.
        assert isinstance(profile.get("vision"), dict), profile

        paired_cfg = WorkerConfig(
            shared_token="smoke-token-http",
            worker_id="runtime-profile-smoke",
            data_root=tmp_path / "runtime-profile-worker",
            master_base_url="http://master.test",
            master_child_id="child-http-smoke",
            master_token="smoke-token-http",
        )
        paired_app = create_worker_app(paired_cfg)
        _ = paired_app
        fake_response = Mock(status_code=200, content=b"profile")
        fake_response.json.return_value = profile_result
        with patch("chaco_worker.app._WORKER_HTTP.get", return_value=fake_response) as get_profile:
            fetched = paired_cfg.master_runtime_profile_fetcher() if paired_cfg.master_runtime_profile_fetcher else {}
        assert fetched.get("profile") == profile, fetched
        assert get_profile.call_args.args[0].endswith("/api/agent/children/child-http-smoke/panel/runtime-profile")
        assert "profile" not in (await snapshot.get_json()).get("master", {})
        print("MASTER_RUNTIME_PROFILE_OK")

        # The Worker desktop's manual transfer entry streams the selected
        # file to the paired master's authenticated warehouse-review route.
        paired_client = paired_app.test_client()
        upload_response = Mock(status_code=200, content=b"uploaded")
        upload_response.json.return_value = {
            "success": True,
            "host_temp_rel": "temp/worker_uploads/child-http-smoke/manual.txt",
            "review_status": "pending_review",
        }
        with patch("chaco_worker.app._WORKER_HTTP.post", return_value=upload_response) as post_upload:
            uploaded = await paired_client.post(
                "/v1/panel/upload",
                headers={"Authorization": "Bearer smoke-token-http"},
                files={"file": FileStorage(stream=io.BytesIO(b"manual-upload"), filename="manual.txt")},
            )
        uploaded_body = await uploaded.get_json()
        assert uploaded.status_code == 200 and uploaded_body.get("review_status") == "pending_review", uploaded_body
        assert post_upload.call_args.args[0].endswith("/api/agent/children/child-http-smoke/panel/upload")
        assert post_upload.call_args.kwargs["files"]["file"][0] == "manual.txt"
        print("WORKER_PANEL_UPLOAD_PROXY_OK")

        exchange_response = Mock(status_code=200, content=b"")
        exchange_response.raw = Mock()
        exchange_response.raw.read.side_effect = [b"exchange-download", b""]
        exchange_response.close = Mock()
        with patch("chaco_worker.app._WORKER_HTTP.post", return_value=exchange_response) as post_download:
            downloaded = await paired_client.post(
                "/v1/panel/exchange/download",
                headers={"Authorization": "Bearer smoke-token-http"},
                json={"path": "temp/exchange/from-master.txt", "password": "login-password"},
            )
        downloaded_body = await downloaded.get_json()
        assert downloaded.status_code == 200 and downloaded_body.get("success") is True, downloaded_body
        assert Path(downloaded_body["path"]).read_bytes() == b"exchange-download"
        assert post_download.call_args.kwargs["json"] == {
            "path": "temp/exchange/from-master.txt",
            "password": "login-password",
        }
        print("WORKER_EXCHANGE_PASSWORD_DOWNLOAD_OK")

        inbox = children_api.receive_worker_panel_upload_stream(
            "child-http-smoke",
            filename="shared.txt",
            source=io.BytesIO(b"shared-from-worker"),
        )
        assert inbox["success"] is True, inbox
        assert "temp/worker_uploads/child-http-smoke/shared.txt" == inbox["host_temp_rel"]
        assert inbox["source"]["worker_id"] == "child-http-smoke"
        assert inbox["retention_days"] >= 1
        assert Path(inbox["saved_path"]).read_bytes() == b"shared-from-worker"
        reception = children_api.list_worker_upload_inbox()
        matching = [item for item in reception["files"] if item.get("host_temp_rel") == inbox["host_temp_rel"]]
        assert matching, reception
        assert matching[0]["source_label"] == "来自 http-smoke Worker"
        children_api.delete_child("child-http-smoke")
        print("CHILDREN_REGISTRY_OK", child["transport"]["base_url"], inbox["host_temp_rel"])
        print("ALL_HTTP_OK")
        return 0


def main() -> int:
    return asyncio.run(_async_main())


if __name__ == "__main__":
    raise SystemExit(main())
