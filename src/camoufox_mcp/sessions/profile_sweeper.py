"""The background task deleting profile directories past their retention.

Agents name a fresh profile for almost every task and each one grows with its cache: on
1 machine the disk filled 3 times in a month before 472 stale profiles were deleted by
hand. A sibling of the idle reaper rather than a pass inside it, because the reaper is
not started at all when the idle close is off, and retention must not depend on it.
"""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from camoufox_mcp.sessions.manager import SessionManager

logger = logging.getLogger(__name__)

# Retention counts in days; an hour between passes keeps a crashed process's stamps at
# most an hour stale and costs 1 directory listing.
SWEEP_INTERVAL_S = 3600.0


async def sweep_profiles(
    sessions: SessionManager,
    *,
    interval_s: float = SWEEP_INTERVAL_S,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Sweep once now, then every ``interval_s``. Never returns.

    The first pass runs inside this task, after the server has started serving, so a
    data dir holding hundreds of profiles never delays startup. A failing pass is
    logged and the next one runs.
    """
    while True:
        try:
            await sessions.sweep_profiles()
        except Exception:
            logger.warning("Profile retention sweep failed", exc_info=True)
        await sleep(interval_s)
