"""The launch seam: the per-launch, keyed copy of a CapMonster bundle proven safe.

The shared cache is keyless. Here the newest cached bundle proven to keep its key
(:mod:`.capmonster_check`) is copied into the session's addons folder and the client key is
written INTO THAT COPY ONLY, so the key is deleted with the folder when the browser closes,
or, if the server was killed, when the next one starts (:mod:`.addons_root`). The key never reaches the shared cache, a
log or telemetry: it is config, carried into the file the extension's background script
reads and nowhere else.

A browser with no solver is a visible state, never a silent one: the reason is returned
to the caller, and ``navigate`` and ``list_sessions`` print it.
"""

from __future__ import annotations

import asyncio
import logging
from functools import partial
from typing import TYPE_CHECKING

from camoufox_mcp.sessions.capmonster_cache import (
    SolverUnavailableError,
    cache_root,
    cached_versions,
    drop_older,
    ensure_cache,
    refuse,
)
from camoufox_mcp.sessions.capmonster_check import check_bundle
from camoufox_mcp.sessions.capmonster_settings import write_keyed_copy
from camoufox_mcp.sessions.capmonster_verdicts import (
    Outcome,
    Verdict,
    read_verdict,
    write_verdict,
)
from camoufox_mcp.updater.builds import launch_build

if TYPE_CHECKING:
    from pathlib import Path

    from camoufox_mcp.config import ServerConfig
    from camoufox_mcp.sessions.addons_root import AddonsRoot
    from camoufox_mcp.sessions.init_options import SessionInitOptions

logger = logging.getLogger(__name__)


async def append_capmonster(
    config: ServerConfig,
    opts: SessionInitOptions,
    addon_dirs: list[str],
    root: AddonsRoot,
) -> str | None:
    """Append the keyed CapMonster dir to ``addon_dirs`` when enabled.

    Returns why a wanted solver is not loaded, ``None`` otherwise. Enabled iff a client key
    is configured AND the session opted in (``captcha_solver``). Fail-open for the browser,
    fail-closed for the key: any failure launches without the addon.
    """
    if config.capmonster_key is None or not opts.captcha_solver:
        return None
    try:
        bundle = await _proven_bundle(config)
        keyed = await root.write(partial(_write_keyed, bundle, config.capmonster_key))
    except SolverUnavailableError as exc:
        logger.warning("Launching without the captcha solver: %s", exc)
        return str(exc)
    except Exception:
        logger.warning("Launching without the captcha solver", exc_info=True)
        return "its extension could not be prepared"
    addon_dirs.append(str(keyed))
    return None


def _write_keyed(bundle: Path, key: str, root: Path) -> Path:
    return write_keyed_copy(bundle, root / "capmonster", key)


async def _proven_bundle(config: ServerConfig) -> Path:
    """The newest cached bundle proven to keep its key, checking those not checked yet."""
    await asyncio.to_thread(ensure_cache, config)
    reasons = []
    for version in cached_versions(config):
        verdict = await _verdict(config, version)
        if verdict.outcome is Outcome.SAFE:
            if reasons:
                logger.warning("Using CapMonster %s instead: %s", version, "; ".join(reasons))
            return cache_root(config) / version
        reasons.append(verdict.reason)
    raise SolverUnavailableError(reasons[0] if reasons else "it has no usable extension")


async def _verdict(config: ServerConfig, version: str) -> Verdict:
    """The verdict on ``version`` for the browser this launch uses, reached now if needed."""
    root = cache_root(config)
    browser = config.camoufox_binary or await asyncio.to_thread(launch_build, config) or ""
    known = read_verdict(root, version)
    if known is not None and known.stands_for(browser):
        return known
    logger.info("Checking that CapMonster %s keeps its key from pages", version)
    verdict = await check_bundle(config, root / version, browser)
    if verdict.outcome is Outcome.REFUSED:
        logger.warning("CapMonster %s refused: %s", version, verdict.reason)
        await asyncio.to_thread(refuse, config, version, verdict.reason)
        return verdict
    write_verdict(root, version, verdict)
    if verdict.outcome is Outcome.SAFE:
        await asyncio.to_thread(drop_older, config, version)
    return verdict
