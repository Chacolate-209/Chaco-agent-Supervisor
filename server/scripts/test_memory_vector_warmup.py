from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.core.main_manager.memory_vector_warmup import (
    MemoryVectorWarmupService,
)


def main() -> None:
    completed = threading.Event()
    calls = []

    def slow_warmup() -> bool:
        calls.append(time.time())
        time.sleep(0.2)
        completed.set()
        return True

    previous = os.environ.get("CHACO_MEMORY_VECTOR_WARMUP")
    os.environ["CHACO_MEMORY_VECTOR_WARMUP"] = "1"
    try:
        service = MemoryVectorWarmupService(warmup=slow_warmup)
        started = time.perf_counter()
        assert service.start() is True
        call_duration = time.perf_counter() - started
        assert call_duration < 0.1, call_duration
        assert service.start() is False
        assert service.start(force=True) is True
        assert service.get_status()["state"] == "running"
        assert completed.wait(timeout=2)
        deadline = time.time() + 2
        while (service.get_status()["state"] == "running" or len(calls) < 2) and time.time() < deadline:
            time.sleep(0.01)
        status = service.get_status()
        assert status["state"] == "ready", status
        assert status["duration_ms"] >= 150, status
        assert len(calls) == 2, calls
        print("memory vector warmup passed")
    finally:
        if previous is None:
            os.environ.pop("CHACO_MEMORY_VECTOR_WARMUP", None)
        else:
            os.environ["CHACO_MEMORY_VECTOR_WARMUP"] = previous


if __name__ == "__main__":
    main()
