from __future__ import annotations

from typing import TYPE_CHECKING

from camoufox_mcp.sessions.addons import prepare_addons
from camoufox_mcp.sessions.addons_root import AddonsRoot
from camoufox_mcp.sessions.browser_start import start_browser
from camoufox_mcp.sessions.capmonster_addon import append_capmonster
from camoufox_mcp.sessions.launch import build_launch_kwargs
from camoufox_mcp.sessions.page import Page
from camoufox_mcp.sessions.page_book import PageBook
from camoufox_mcp.sessions.teardown import (
    CONTEXT_CLOSE_TIMEOUT,
    TAB_CLOSE_TIMEOUT,
    quietly,
    stop_driver,
)

if TYPE_CHECKING:
    from playwright.async_api import BrowserContext, Playwright

    from camoufox_mcp.config import ServerConfig
    from camoufox_mcp.sessions.init_options import SessionInitOptions
    from camoufox_mcp.sessions.page_book import PageInfo


class Session:
    """One live Camoufox browser bound to a persistent profile.

    Owns the Playwright ``BrowserContext``, its multi-tab bookkeeping and the
    per-tab network/console monitors. The cross-process filelock lifecycle is
    owned by :class:`SessionManager`, not by this object.
    """

    def __init__(
        self,
        *,
        profile: str,
        playwright: Playwright,
        context: BrowserContext,
        addons_root: AddonsRoot,
        init_options: SessionInitOptions,
        solver_problem: str | None = None,
    ) -> None:
        self.profile = profile
        # Why this browser has no captcha solver although one was wanted; None otherwise.
        self.solver_problem = solver_problem
        # What this browser was launched with, frozen with it. Read by the idle close
        # (``keep_alive``, and the options a relaunch it causes must reuse).
        self.init_options = init_options
        self._pw = playwright
        self._context = context
        self._addons_root = addons_root
        self._pages = PageBook()

    @classmethod
    async def create(
        cls,
        *,
        config: ServerConfig,
        profile: str,
        opts: SessionInitOptions,
    ) -> Session:
        user_data_dir = config.ensure_profile_dir(profile)
        # Whatever ends this launch, a cancellation included, takes the extracted addons (and
        # the client key in the CapMonster copy) with it.
        addons_root = AddonsRoot()
        try:
            addon_dirs = await prepare_addons(
                config.addon_urls, cache_dir=config.ensure_addons_dir(), root=addons_root
            )
            # Appends nothing unless a key is configured and the session opted in.
            solver_problem = await append_capmonster(config, opts, addon_dirs, addons_root)
            kwargs = build_launch_kwargs(config, opts, user_data_dir, addon_dirs)
            pw, context = await start_browser(kwargs)
        except BaseException:
            addons_root.remove()
            raise

        session = cls(
            profile=profile,
            playwright=pw,
            context=context,
            addons_root=addons_root,
            init_options=opts,
            solver_problem=solver_problem,
        )
        try:
            await session._open_initial_page()
        except BaseException:
            # The browser is already running at this point, and only this object knows
            # how to stop it. Left to the caller, which holds nothing but the profile
            # filelock, the Camoufox process would outlive the failure and keep the
            # profile directory for itself.
            await session.close()
            raise
        return session

    @property
    def active_page(self) -> Page:
        return self._pages.active

    @property
    def page_count(self) -> int:
        return self._pages.count

    def list_pages(self) -> list[PageInfo]:
        return self._pages.items()

    async def new_page(self, url: str | None = None) -> int:
        pw_page = await self._context.new_page()
        page = Page(pw_page)
        index = self._pages.add(page)
        if url:
            await page.goto(url)
        return index

    async def close_page(self, index: int) -> int | None:
        """Close a tab; the index of the blank one opened in its place, if it was the last.

        The browser drops its window with its last tab and can then open no other
        (``Browser.newPage`` fails on a null window), which left the session unusable
        until it was closed. So the replacement comes first.
        """
        replacement = None
        if self._pages.count == 1 and index in self._pages:
            replacement = await self.new_page()
        page = self._pages.remove(index)
        await page.close()
        return replacement

    def select_page(self, index: int) -> None:
        self._pages.select(index)

    async def close(self) -> None:
        """Stop the browser and the driver behind it. Bounded, and never raises."""
        try:
            for page in self._pages.all_pages():
                await quietly("Page close", page.close(), TAB_CLOSE_TIMEOUT)
            await quietly("Context close", self._context.close(), CONTEXT_CLOSE_TIMEOUT)
        finally:
            try:
                await stop_driver(self._pw)
            finally:
                self._addons_root.remove()

    async def _open_initial_page(self) -> None:
        """Adopt the context's pages (or open one). Never sets a viewport size.

        The requested size already reached Camoufox as ``window=(w, h)``, which pins
        the real window AND the spoofed ``window.outer*``. Forcing the viewport on top
        of that overrides ``innerHeight`` to the outer height, so the page reports a
        window with zero browser chrome (measured: 900x700 outer, 900x700 inner
        instead of 900x649), an impossible geometry, and exactly the kind of tell
        Camoufox 0.5's ``clamp_window_dimensions``/``fix_screen_no_taskbar`` remove.
        It also re-enters the unbounded Juggler resize handshake that
        ``no_viewport`` exists to avoid (daijro/camoufox#666).
        """
        existing = self._context.pages
        if existing:
            for pw_page in existing:
                self._pages.add(Page(pw_page))
        else:
            await self.new_page()
