#!/usr/bin/env python3
"""Submit files to the Chaco shared exchange zone (temp/exchange).

This script intentionally uses only the Python standard library so every CLI
agent can run it regardless of the provider, virtualenv or shell.

Usage:
  python .chaco/bin/chaco_submit.py <file-or-directory> [...]
  python .chaco/bin/chaco_submit.py --note "reviewed report" report.pdf

The server URL is read from CHACO_MASTER_URL or CHACO_SERVER_URL; default:
http://127.0.0.1:7000
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import os
import sys
import tempfile
import urllib.error
import urllib.request
import uuid
import zipfile
from pathlib import Path


def _quote(value: str) -> str:
    return str(value).replace("\\", "\\\\").replace('"', '\\"')


def _zip_directory(path: Path) -> Path:
    handle = tempfile.NamedTemporaryFile(
        prefix=f"{path.name}-", suffix=".zip", delete=False
    )
    handle.close()
    target = Path(handle.name)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for child in path.rglob("*"):
            if child.is_file():
                archive.write(child, child.relative_to(path).as_posix())
    return target


def _multipart(files, note: str, source: str):
    boundary = f"----chaco{uuid.uuid4().hex}"
    chunks = []

    def field(name: str, value: str):
        chunks.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n"
            f"{value}\r\n".encode("utf-8")
        )

    field("note", note)
    field("source", source)
    for path in files:
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        chunks.append(
            (
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"files\"; "
                f"filename=\"{_quote(path.name)}\"\r\nContent-Type: {mime}\r\n\r\n"
            ).encode("utf-8")
        )
        chunks.append(path.read_bytes())
        chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), boundary


def main() -> int:
    parser = argparse.ArgumentParser(description="Submit files to the Chaco exchange zone")
    parser.add_argument("paths", nargs="+", help="files or directories to submit")
    parser.add_argument("--note", default="", help="short note shown with the submission")
    parser.add_argument("--source", default="role-cli", help="producer label")
    parser.add_argument(
        "--server",
        default=os.environ.get("CHACO_MASTER_URL")
        or os.environ.get("CHACO_SERVER_URL")
        or "http://127.0.0.1:7000",
        help="Chaco server base URL",
    )
    args = parser.parse_args()

    files = []
    cleanup = []
    for raw in args.paths:
        path = Path(raw).expanduser().resolve()
        if path.is_dir():
            files.append(_zip_directory(path))
            cleanup.append(files[-1])
        elif path.is_file():
            files.append(path)
        else:
            print(f"skip missing path: {raw}", file=sys.stderr)
    if not files:
        print("no files to submit", file=sys.stderr)
        return 2

    body, boundary = _multipart(files, args.note, args.source)
    url = args.server.rstrip("/") + "/api/workspace/exchange/upload"
    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Content-Length": str(len(body)),
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            payload = json.loads(response.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        print(f"exchange submit failed ({exc.code}): {detail}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"exchange submit failed: {exc}", file=sys.stderr)
        return 1
    finally:
        for path in cleanup:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass

    print(json.dumps(payload, ensure_ascii=False, indent=2))
    if not payload.get("success"):
        return 1
    for item in payload.get("files") or []:
        print(f"submitted: {item.get('path')}")
    print(f"batch: {payload.get('batch_id')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
