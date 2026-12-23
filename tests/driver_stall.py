"""A driver that stalls between the press of a key and its release, on demand.

The browser repeats a key that stays down 500 ms. Both halves of a press leave this
server together, but the driver is a process of its own and writes them to the browser
one after the other, so a machine that suspends it between the 2 writes lets the browser
repeat the key. That happens at random on a loaded machine; here it happens on a chosen
key. The stall is real (the driver's only thread sleeps), and the server and the browser
are untouched.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pytest

_PRELOAD = Path(__file__).with_name("driver_stall.js")
# Past the browser's 500 ms, with room for a repeat to be sent before the release is.
STALL_MS = 600


def stall_on_key(monkeypatch: pytest.MonkeyPatch, key: str, times: int = 1) -> None:
    """Stall the release of ``key`` its first ``times`` presses, in browsers launched next."""
    monkeypatch.setenv("NODE_OPTIONS", f"--require {_PRELOAD}")
    monkeypatch.setenv(
        "TEST_DRIVER_STALL", json.dumps({"key": key, "times": times, "ms": STALL_MS})
    )
