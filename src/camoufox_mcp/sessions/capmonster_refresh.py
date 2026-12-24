"""The 24h-throttled background refresh of the CapMonster cache.

The parent side, mirroring the browser updater's ``schedule_refresh``: a background task
the lifespan owns and cancels on shutdown. Throttled by a stamp only a completed refresh
writes, so a failed AMO query stays due and the next start retries it. Fail-open and
non-blocking: nothing here is on the launch critical path.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import TYPE_CHECKING

from camoufox_mcp.sessions.capmonster_cache import (
    DEFAULT_DOWNLOAD,
    DEFAULT_QUERY,
    AMOQuery,
    Downloader,
    refresh_cache,
)
from camoufox_mcp.sessions.capmonster_patches import PatchError

if TYPE_CHECKING:
    from pathlib import Path

    from camoufox_mcp.config import ServerConfig

logger = logging.getLogger(__name__)

CHECK_INTERVAL_S = 24 * 3600
STAMP_NAME = ".capmonster_check"


def schedule_capmonster_refresh(
    config: ServerConfig,
    *,
    query: AMOQuery = DEFAULT_QUERY,
    download: Downloader = DEFAULT_DOWNLOAD,
) -> asyncio.Task[None] | None:
    """Start a background cache refresh if the feature is on and a check is due, else ``None``.

    Returns ``None`` when no client key is configured (the feature is off) or the 24h
    throttle has not elapsed. Otherwise the task runs the refresh off the critical path and
    writes the stamp only on success; the caller owns it and cancels it on shutdown.
    """
    if config.capmonster_key is None:
        return None
    if not is_due(config):
        return None
    return asyncio.create_task(_refresh(config, query, download))


async def _refresh(config: ServerConfig, query: AMOQuery, download: Downloader) -> None:
    try:
        changed = await asyncio.to_thread(refresh_cache, config, query=query, download=download)
        write_stamp(config)
        logger.info("CapMonster cache checked%s", " and updated" if changed else "")
    except asyncio.CancelledError:
        raise
    except PatchError as exc:
        # Refused for good (``refresh_cache`` recorded it), so the check is complete.
        write_stamp(config)
        logger.warning("New CapMonster extension refused, keeping the cached one: %s", exc)
    except Exception as exc:
        logger.warning("Background CapMonster refresh failed; keeping cached bundle: %s", exc)


def _stamp_path(config: ServerConfig) -> Path:
    return config.data_dir / STAMP_NAME


def is_due(config: ServerConfig) -> bool:
    try:
        age = time.time() - _stamp_path(config).stat().st_mtime
    except OSError:
        return True
    return age > CHECK_INTERVAL_S


def write_stamp(config: ServerConfig) -> None:
    # The throttle reads only the file's mtime (see ``is_due``), so the stamp is an empty
    # touch: its freshness lives in the mtime the write sets, and no written timestamp can
    # drift from it or masquerade as a value anyone parses back.
    stamp = _stamp_path(config)
    try:
        stamp.parent.mkdir(parents=True, exist_ok=True)
        stamp.write_text("", encoding="utf-8")
    except OSError:
        logger.debug("Could not write CapMonster check stamp", exc_info=True)
