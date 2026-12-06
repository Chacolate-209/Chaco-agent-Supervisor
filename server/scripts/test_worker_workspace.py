#!/usr/bin/env python3
"""Worker persistent workspace + host import dest helpers."""
from __future__ import annotations

import asyncio
import io
import importlib.util
import sys
import tempfile
import types
from pathlib import Path

from werkzeug.datastructures import FileStorage

ROOT = Path(__file__).resolve().parents[2]
WORKER_PROJECT = ROOT / "chaco_worker"
for p in (str(WORKER_PROJECT), str(ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)


def _load_children(tmp: Path):
    gp = types.ModuleType("server.app.core_tool.core.global_params")
    gp.DATA_PATH = str(tmp)
    gp.PROJECT_ROOT = str(ROOT)
    gp.CHACO_DATA_PATH = str(tmp / "chaco")
    gp.CHACO_TEMP_DIR = str(tmp / "chaco" / "temp")
    sys.modules["server.app.core_tool.core.global_params"] = gp
    mod_path = ROOT / "server/app/core_tool/delegate_agent/children.py"
    spec = importlib.util.spec_from_file_location("chaco_children_ws", mod_path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    mod.children_registry_path = lambda: (tmp / "remote_devices" / "workers.json").resolve()
    return mod


async def _http_workspace() -> None:
    from chaco_worker.app import create_worker_app
    from chaco_worker.config import WorkerConfig
    from chaco_worker.workspace import list_files, write_file

    with tempfile.TemporaryDirectory(prefix="ws-http-") as tmp:
        tmp_path = Path(tmp)
        cfg = WorkerConfig(
            host="127.0.0.1",
            port=17301,
            shared_token="ws-token",
            worker_id="ws-worker",
            display_name="ws",
            data_root=tmp_path / "worker",
            dry_run_default=True,
        )
        saved = write_file(cfg.data_root, "storage", "notes/hello.txt", b"hello-storage")
        assert saved["path"] == "notes/hello.txt"
        listing = list_files(cfg.data_root, "storage")
        assert any(item["path"] == "notes/hello.txt" for item in listing["items"])

        app = create_worker_app(cfg)
        client = app.test_client()
        headers = {"Authorization": "Bearer ws-token"}

        info = await client.get("/v1/node-info", headers=headers)
        body = await info.get_json()
        assert info.status_code == 200
        assert body["caps"]["workspace"] is True
        assert "storage" in body["caps"]["workspace_zones"]

        listed = await client.get("/v1/workspace/files", headers=headers, query_string={"zone": "storage"})
        listed_body = await listed.get_json()
        assert listed.status_code == 200
        assert any(item["path"] == "notes/hello.txt" for item in listed_body["items"])

        uploaded = await client.post(
            "/v1/workspace/files",
            headers=headers,
            json={"zone": "storage", "path": "notes/from-host.txt", "content": "from-host"},
        )
        up_body = await uploaded.get_json()
        assert uploaded.status_code == 200, up_body
        assert up_body["success"] is True

        # Multipart uploads follow the large-file streaming path rather than
        # materialising the body as JSON content.
        streamed = await client.post(
            "/v1/workspace/files",
            headers=headers,
            form={"zone": "storage", "path": "notes/streamed.bin"},
            files={"file": FileStorage(stream=io.BytesIO(b"streamed-data"), filename="streamed.bin")},
        )
        streamed_body = await streamed.get_json()
        assert streamed.status_code == 200 and streamed_body["file"]["size"] == len(b"streamed-data"), streamed_body
        assert (cfg.data_root / "workspace" / "storage" / "notes" / "streamed.bin").read_bytes() == b"streamed-data"

        downloaded = await client.get(
            "/v1/workspace/file",
            headers=headers,
            query_string={"zone": "storage", "path": "notes/hello.txt"},
        )
        assert downloaded.status_code == 200
        raw = await downloaded.get_data()
        assert raw == b"hello-storage"

        run = await client.post(
            "/v1/runs",
            headers=headers,
            json={"goal": "workspace dry-run", "dry_run": True, "sync": True},
        )
        run_body = await run.get_json()
        assert run.status_code == 200 and run_body["success"]
        temp_listing = list_files(cfg.data_root, "temp")
        assert any("dry_run" in item["path"] or "runs/" in item["path"] for item in temp_listing["items"])
        print("WORKER_WORKSPACE_HTTP_OK")


def _host_dest() -> None:
    with tempfile.TemporaryDirectory(prefix="ws-host-") as tmp:
        children = _load_children(Path(tmp))
        dest = children.host_workspace_import_dir("child-a", "storage", "docs/a.txt")
        assert dest.as_posix().endswith("chaco/temp/worker_uploads/child-a/pulled/storage/docs/a.txt")
        print("HOST_IMPORT_DEST_OK", dest)


def main() -> int:
    _host_dest()
    asyncio.run(_http_workspace())
    print("ALL_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
