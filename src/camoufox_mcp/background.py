"""The server's background tasks over its sessions: the idle reaper and the profile sweeper.

Both are started from the lifespan, which FastMCP runs once per process in both modes
(the stdio server and the daemon's HTTP app), so each ``SessionManager`` gets exactly 1
of each. The daemon's proxy owns no ``SessionManager`` and starts neither.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from typing import TYPE_CHECKING

from camoufox_mcp.daemon.suspend import SuspendDetector
from camoufox_mcp.deadlines import bounded
from camoufox_mcp.sessions.idle_reaper import reap_idle_sessions, reaper_interval
from camoufox_mcp.sessions.profile_sweeper import sweep_profiles

if TYPE_CHECKING:
    from camoufox_mcp.config import ServerConfig
    from camoufox_mcp.sessions import SessionManager

# A task cancelled mid-close or mid-deletion still finishes that step's bounded work first.
TASK_STOP_DEADLINE_S = 15.0
# The name the sweeper task carries, so whoever audits a process's tasks can find it.
PROFILE_SWEEPER_TASK = "camoufox-profile-sweeper"


def start_idle_reaper(config: ServerConfig, sessions: SessionManager) -> asyncio.Task[None] | None:
    """Start the task closing idle profiles; ``None`` when ``CAMOUFOX_SESSION_IDLE_TTL=0``.

    The suspend detector reads ``time.monotonic``, the manager's default activity clock.
    """
    ttl = config.session_idle_ttl_seconds
    if ttl == 0:
        return None
    interval = reaper_interval(ttl)
    suspend = SuspendDetector(interval, mono=time.monotonic, wall=time.time)
    return asyncio.create_task(
        reap_idle_sessions(sessions, ttl, suspend=suspend, interval_s=interval)
    )


def start_profile_sweeper(sessions: SessionManager) -> asyncio.Task[None]:
    """Start the task deleting profiles past their retention, whatever the server default.

    Started even when ``CAMOUFOX_PROFILE_RETENTION_DAYS=-1``: a profile may still have
    chosen ``0`` or ``N`` through ``navigate``. Its first pass runs once the task is
    scheduled, never before this returns.
    """
    return asyncio.create_task(sweep_profiles(sessions), name=PROFILE_SWEEPER_TASK)


async def stop_task(task: asyncio.Task[None] | None) -> None:
    """Cancel ``task`` and wait for it, under :data:`TASK_STOP_DEADLINE_S`."""
    if task is None:
        return
    task.cancel()
    with contextlib.suppress(TimeoutError):
        await bounded(_settled(task), TASK_STOP_DEADLINE_S)


async def _settled(task: asyncio.Task[None]) -> None:
    with contextlib.suppress(asyncio.CancelledError):
        await task
