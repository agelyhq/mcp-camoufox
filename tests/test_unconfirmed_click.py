"""A click the browser never acknowledges returns promptly, and says so.

The hang this covers does not reproduce in the test browser. In production the
driver's click stayed pending for 119 s and 549 s while a native Windows security-key
prompt, opened by ``navigator.credentials.get``, held the content process's
acknowledgement back. That prompt is an OS window: headless Firefox never shows one,
and even headful it appeared on this machine only for a foreground window and then
did not wedge input. So the bounded wait is driven at its smallest public seams, the
ones every clicking tool and the "[page]" line go through, with a driver that never
answers.
"""

from __future__ import annotations

import asyncio

from camoufox_mcp.dom import click_point, unconfirmed_click_note
from camoufox_mcp.sessions.network import NetworkMonitor
from camoufox_mcp.tools._page_line import TITLE_UNAVAILABLE, page_context_suffix
from tests.helpers import OBSERVATION_SNAPSHOT_MARK

# Small enough that an expiry costs the suite nothing, large enough that an answering
# driver is never mistaken for a silent one.
BUDGET = 0.2


class SilentMouse:
    """A driver mouse whose click never comes back, like one held by a native dialog."""

    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.cancelled = False

    async def click(self, x: float, y: float, click_count: int = 1) -> None:
        self.started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.cancelled = True
            raise


class AnsweringMouse:
    def __init__(self) -> None:
        self.clicks: list[tuple[float, float, int]] = []

    async def click(self, x: float, y: float, click_count: int = 1) -> None:
        self.clicks.append((x, y, click_count))


class _Raw:
    def __init__(self, mouse: object) -> None:
        self.mouse = mouse


class MouseTab:
    def __init__(self, mouse: object) -> None:
        self.raw = _Raw(mouse)


class SilentTitleTab:
    """A tab that has navigated, whose document never answers a title read."""

    def __init__(self) -> None:
        self.shown_url: str | None = "http://tab.test/before"
        self.doc_mark: int | None = 0
        self.network = NetworkMonitor()
        self.title_cancelled = False

    @property
    def url(self) -> str:
        return "http://tab.test/webauthn/verify"

    async def title(self) -> str:
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.title_cancelled = True
            raise
        return "unreachable"


async def test_an_unacknowledged_click_returns_unconfirmed_and_cancels_the_call() -> None:
    mouse = SilentMouse()

    confirmed = await asyncio.wait_for(
        click_point(MouseTab(mouse), 10, 20, timeout=BUDGET), timeout=BUDGET * 25
    )

    assert mouse.started.is_set()
    assert confirmed is False
    # The pending protocol call is cancelled, so a late acknowledgement is discarded.
    assert mouse.cancelled is True
    note = unconfirmed_click_note(BUDGET)
    assert "click unconfirmed" in note
    assert "0.2s" in note
    assert "screenshot or snapshot" in note


async def test_an_acknowledged_click_is_confirmed_and_keeps_its_count() -> None:
    mouse = AnsweringMouse()

    assert await click_point(MouseTab(mouse), 10, 20, click_count=2, timeout=BUDGET) is True
    assert mouse.clicks == [(10, 20, 2)]


async def test_the_page_line_survives_a_title_the_page_never_answers() -> None:
    tab = SilentTitleTab()

    suffix = await asyncio.wait_for(
        page_context_suffix(  # type: ignore[arg-type]
            tab, "click", "Clicked <button> at (1, 2)", title_budget=BUDGET
        ),
        timeout=BUDGET * 25,
    )

    assert suffix == f"\n[page] {TITLE_UNAVAILABLE} | http://tab.test/webauthn/verify"
    assert tab.title_cancelled is True
    assert tab.shown_url == "http://tab.test/webauthn/verify"


async def test_a_result_naming_the_page_already_gets_no_second_line() -> None:
    """An observation's own header names the page, so no title is read to say it again.

    Read all the same, a title the page did not answer in time came back as a second
    line for the same page under another title, and that read ran out of its 3 s on 2
    of 21 clicks under 3 busy loops per core.
    """
    tab = SilentTitleTab()
    observed = (
        f"Clicked <a> at (1, 2)\n\n{OBSERVATION_SNAPSHOT_MARK}\n"
        "[page] Verify | http://tab.test/webauthn/verify\n  [button e1] Continue"
    )

    suffix = await asyncio.wait_for(
        page_context_suffix(tab, "click", observed, title_budget=BUDGET),  # type: ignore[arg-type]
        timeout=BUDGET * 25,
    )

    assert suffix == ""
    assert tab.title_cancelled is False, "the title was read for a page the result names"
    assert tab.shown_url == "http://tab.test/webauthn/verify"
