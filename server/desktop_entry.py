from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from hypercorn.asyncio import serve
from hypercorn.config import Config

from server import create_server_app


async def main() -> None:
    app = create_server_app()
    # Listening on all interfaces is what makes a Worker on another machine
    # able to reach this instance; Tailscale keeps the surface private.
    host = os.getenv("CHACO_SERVER_HOST", "0.0.0.0")
    port = int(os.getenv("CHACO_SERVER_PORT", "7000"))

    config = Config()
    config.bind = [f"{host}:{port}"]
    config.use_reloader = False
    config.accesslog = "-"
    config.errorlog = "-"

    await serve(app, config)


if __name__ == "__main__":
    asyncio.run(main())
