"""The background task closing a profile's browser once nobody has used it for a while.

Each Camoufox costs about 1 GiB, agents routinely forget ``close_session``, and in
daemon mode a forgotten profile otherwise lives as long as the daemon. A closed profile
relaunches transparently on its next call: its directory, cookies included, is on disk.
"""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from camoufox_mcp.sessions.manager import SessionManager

logger = logging.getLogger(__name__)

_MAX_CHECK_INTERVAL_S = 15.0
_MIN_CHECK_INTERVAL_S = 0.5


class SuspendCheck(Protocol):
    """Anything answering whether the process was frozen since its previous tick."""

    def tick(self) -> bool: ...

    def reset(self) -> None: ...


def reaper_interval(ttl_s: int) -> float:
    """Seconds between 2 passes: a quarter of the TTL, within [0.5, 15]."""
    return max(_MIN_CHECK_INTERVAL_S, min(_MAX_CHECK_INTERVAL_S, ttl_s / 4))


async def reap_idle_sessions(
    sessions: SessionManager,
    ttl_s: int,
    *,
    suspend: SuspendCheck,
    interval_s: float,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Every ``interval_s``, close each profile idle for more than ``ttl_s``. Never returns.

    ``suspend`` must read the same monotonic clock as ``sessions``' activity. After a
    suspend the pass is skipped and every profile counts as used at the wake, exactly as
    the daemon's watchdog restarts its leases: a laptop lid closed for a night is not a
    night of idleness, and on platforms whose monotonic clock counts the suspend it
    would otherwise read as one. The detector is re-anchored after each pass, so it
    measures the sleep alone: a pass slow to close its browsers would otherwise read as
    a suspend and grant every other profile a whole extra TTL. The price is that a
    suspend landing inside a pass, usually milliseconds long, goes unseen.

    A failing pass is logged and the next one runs: the reaper is what keeps memory
    bounded, so 1 bad close must not stop every later one.
    """
    while True:
        await sleep(interval_s)
        if suspend.tick():
            logger.info("Resumed from a suspend; every profile's idle time restarts now")
            sessions.forgive_suspend()
            continue
        try:
            await sessions.close_idle(ttl_s)
        except Exception:
            logger.warning("Idle session pass failed", exc_info=True)
        finally:
            suspend.reset()
