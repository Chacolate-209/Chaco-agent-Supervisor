from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path


def _bootstrap() -> None:
    # Layout: <repo>/chaco_worker/chaco_worker/__main__.py
    # The Worker no longer imports the main system's agent toolkit, so the only
    # import path it needs is the directory that holds the `chaco_worker`
    # package itself.
    pkg_project = Path(__file__).resolve().parents[1]
    pkg_s = str(pkg_project)
    if pkg_s not in sys.path:
        sys.path.insert(0, pkg_s)


def main(argv: list[str] | None = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)
    _bootstrap()

    parser = argparse.ArgumentParser(description="Chaco lightweight helper worker")
    parser.add_argument("--host", default=None, help="Bind host (default CHACO_WORKER_HOST or 0.0.0.0)")
    parser.add_argument("--port", type=int, default=None, help="Bind port (default CHACO_WORKER_PORT or 7100)")
    parser.add_argument("--token", default=None, help="Shared bearer token")
    parser.add_argument("--dry-run", action="store_true", help="Default dry_run for runs without explicit flag")
    args = parser.parse_args(args_list)

    if args.host:
        os.environ["CHACO_WORKER_HOST"] = str(args.host)
    if args.port:
        os.environ["CHACO_WORKER_PORT"] = str(args.port)
    if args.token:
        os.environ["CHACO_WORKER_SHARED_TOKEN"] = str(args.token)
    if args.dry_run:
        os.environ["CHACO_WORKER_DRY_RUN"] = "1"

    from chaco_worker.app import create_worker_app
    from chaco_worker.config import WorkerConfig

    config = WorkerConfig.from_env()
    if not str(config.shared_token or "").strip():
        allow_empty = str(os.getenv("CHACO_WORKER_ALLOW_EMPTY_TOKEN", "")).strip().lower() in {
            "1",
            "true",
            "yes",
        }
        if not allow_empty:
            print(
                "[chaco-worker] refuse to start: set CHACO_WORKER_SHARED_TOKEN "
                "(or --token). Empty token is only allowed with CHACO_WORKER_ALLOW_EMPTY_TOKEN=1.",
                file=sys.stderr,
            )
            return 2
    app = create_worker_app(config)
    print(
        f"[chaco-worker] protocol ready on http://{config.host}:{config.port} "
        f"id={config.worker_id} data={config.data_root}",
        flush=True,
    )
    app.run(host=config.host, port=config.port, debug=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
