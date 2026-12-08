"""Shared request pacing for Juhuomai API calls."""

from __future__ import annotations

import threading
import time


_REQUEST_INTERVAL_SECONDS = 2.0
_LOCK = threading.Lock()
_LAST_REQUEST_AT = 0.0


def wait_for_juhuomai_request() -> None:
    """Keep consecutive Juhuomai requests at least two seconds apart."""
    global _LAST_REQUEST_AT

    with _LOCK:
        now = time.monotonic()
        wait_seconds = _REQUEST_INTERVAL_SECONDS - (now - _LAST_REQUEST_AT)
        if wait_seconds > 0:
            time.sleep(wait_seconds)
        _LAST_REQUEST_AT = time.monotonic()
