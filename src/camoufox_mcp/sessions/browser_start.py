"""Starting a Camoufox browser and the driver behind it, or leaving neither."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from camoufox_mcp.sessions.quiet import quiet_stdio
from camoufox_mcp.sessions.teardown import stop_driver

if TYPE_CHECKING:
    from playwright.async_api import BrowserContext, Playwright


async def start_browser(kwargs: dict[str, Any]) -> tuple[Playwright, BrowserContext]:
    """Launch a browser with ``kwargs``; a launch that fails takes its driver with it.

    Only ever reached from a tool call: :func:`quiet_stdio` swaps the process streams, which
    is safe only once the transport holds its own handle on them.
    """
    from camoufox.async_api import AsyncNewBrowser
    from playwright.async_api import async_playwright

    pw = await async_playwright().start()
    try:
        # The one call that prints: on a first launch camoufox fetches the browser
        # build and the GeoIP database and reports progress on stdout. The silence
        # covers it alone, because it swaps the process streams: everything else
        # here logs to a file, and anything running concurrently would have had its
        # own output swallowed too.
        with quiet_stdio():
            return pw, await AsyncNewBrowser(pw, **kwargs)
    except BaseException:
        await stop_driver(pw)
        raise
