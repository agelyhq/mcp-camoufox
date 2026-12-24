"""Proving, on a real browser, that a patched CapMonster bundle keeps its client key.

The patches say what is removed; only a page can say that nothing else leaks. So before a
version is ever given the real key, it is loaded once with a made-up one, in a throwaway
headless profile that can reach nothing but :mod:`.capmonster_probe`'s page, and the page
tells what it learned, after ordering the extension to send its solves to it and showing it a
captcha. Hearing the made-up key, or the settings around it, refuses the version. An extension
that did not show up, or tried no solve, proves nothing: it is not trusted either.

This runs at the first launch after an install, not in the background refresh: starting a
browser swaps the process streams, which only a tool call may do (``quiet.py``).
"""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
import shutil
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from camoufox_mcp.deadlines import bounded
from camoufox_mcp.session_defaults import SessionDefaults
from camoufox_mcp.sessions.browser_start import start_browser
from camoufox_mcp.sessions.capmonster_patches import KEY_FILE, SETTINGS_FILE
from camoufox_mcp.sessions.capmonster_probe import ProbePage
from camoufox_mcp.sessions.capmonster_settings import PAGE_KEY, write_keyed_copy
from camoufox_mcp.sessions.capmonster_verdicts import Outcome, Verdict
from camoufox_mcp.sessions.init_options import SessionInitOptions
from camoufox_mcp.sessions.launch import build_launch_kwargs
from camoufox_mcp.sessions.teardown import CONTEXT_CLOSE_TIMEOUT, quietly, stop_driver

if TYPE_CHECKING:
    from camoufox_mcp.config import ServerConfig

logger = logging.getLogger(__name__)

# The browser's start included: 5 to 10 s measured, several times that on a loaded machine.
CHECK_TIMEOUT = 60.0

_CUSTOM_EVENT = re.compile(r"new CustomEvent\(\s*[\"']([^\"']+)[\"']")


async def check_bundle(config: ServerConfig, bundle: Path, browser: str) -> Verdict:
    """Whether a page can learn the client key given to ``bundle``. Never raises."""
    work = Path(tempfile.mkdtemp(prefix="camoufox-capmonster-check-"))
    canary = f"canary-{secrets.token_hex(16)}"
    try:
        keyed = await asyncio.to_thread(write_keyed_copy, bundle, work / "capmonster", canary)
        heard = await bounded(_listen(config, keyed, work / "profile"), CHECK_TIMEOUT)
    except Exception:
        logger.warning("CapMonster %s could not be checked", bundle.name, exc_info=True)
        return Verdict(Outcome.UNPROVEN, "its extension could not be checked in time", browser)
    finally:
        await asyncio.to_thread(shutil.rmtree, work, ignore_errors=True)
    if canary in heard or PAGE_KEY in heard:
        return Verdict(Outcome.REFUSED, "its extension gives its settings to pages", browser)
    return Verdict(Outcome.SAFE, browser=browser)


async def _listen(config: ServerConfig, keyed: Path, profile_dir: Path) -> str:
    """Everything the probe page got out of the ``keyed`` extension loaded beside it."""
    events = await asyncio.to_thread(_event_names, keyed)
    with ProbePage(events=events, files=(SETTINGS_FILE, KEY_FILE)) as probe:
        alone = replace(config, headless=True, proxy=None, bundled_addons=False, humanize=None)
        opts = SessionInitOptions.resolve(SessionDefaults())
        kwargs = build_launch_kwargs(alone, opts, profile_dir, [str(keyed)])
        kwargs["firefox_user_prefs"] = probe.refusing_proxy_prefs
        pw, context = await start_browser(kwargs)
        try:
            page = context.pages[0] if context.pages else await context.new_page()
            await page.goto(probe.url)
            return await probe.heard()
        finally:
            await quietly("Check browser close", context.close(), CONTEXT_CLOSE_TIMEOUT)
            await stop_driver(pw)


def _event_names(bundle: Path) -> set[str]:
    """Every event the bundle's scripts can dispatch, by the names written in them."""
    names: set[str] = set()
    for script in bundle.rglob("*.js"):
        names.update(_CUSTOM_EVENT.findall(script.read_text(encoding="utf-8", errors="replace")))
    return names
