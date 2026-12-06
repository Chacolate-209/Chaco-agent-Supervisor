from __future__ import annotations

"""Bound external requests at both the header and body stages."""

from queue import Empty, Queue
from threading import Thread
from typing import Any

import requests


def bounded_get(
    session: requests.Session,
    url: str,
    *,
    total_timeout_sec: int,
    **kwargs: Any,
) -> requests.Response:
    """Return headers within a wall-clock budget or raise a timeout.

    ``requests`` read timeouts only cover idle socket reads.  A proxy that
    keeps a connection alive before delivering response headers can otherwise
    hold an entire background refresh indefinitely.  The worker is daemonized
    because an underlying socket call cannot be safely cancelled in-process;
    the caller is nevertheless released at the configured deadline.
    """
    queue: Queue[tuple[requests.Response | None, BaseException | None]] = Queue(maxsize=1)

    def request() -> None:
        try:
            queue.put((session.get(url, **kwargs), None))
        except BaseException as exc:  # propagate requests errors verbatim
            queue.put((None, exc))

    worker = Thread(target=request, name="topic-http-header", daemon=True)
    worker.start()
    worker.join(timeout=max(1, int(total_timeout_sec)))
    if worker.is_alive():
        raise requests.Timeout(f"response headers exceeded {total_timeout_sec}s total budget")
    try:
        response, error = queue.get_nowait()
    except Empty as exc:
        raise requests.Timeout("request completed without a response") from exc
    if error is not None:
        raise error
    if response is None:
        raise requests.Timeout("request returned no response")
    return response
