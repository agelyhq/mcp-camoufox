"""Which document an ``observe`` block describes, per order of the browser's own events.

A pointer or form action returns when the browser acknowledges the event, which is
before anything says whether it navigated. The tab's document request is the first
evidence that it did, announced by the browser's HTTP layer; the commit comes later
still, from the content process. Neither is ordered against the acknowledgement, and
the driver's public surface has nothing earlier: it is told when a navigation starts,
and uses that only inside its own selector actions, which write to the page.

So an observation waits ``EVIDENCE_WINDOW_S`` for the request, and that wait is a
clock. Issue #37 is the clock losing: 5 of 160 runs of 1 navigating click in a cold
session, on a machine busy with other browsers, returned the page being left. In a run
instrumented end to end, the window closed 210 ms after the click was acknowledged on
a tab that had asked for nothing, the read took 66 ms, and the request for the new
document was announced 411 ms after the acknowledgement: 44 ms after the result was
built. Over 240 such clicks the request came 23 ms after the acknowledgement at the
median and 3450 ms at worst (``docs/decisions.md`` has the rest).

No budget outlasts a browser that has not spoken yet, so which document wins is not a
promise. What is one is asserted here, with the order of events as the fixture rather
than a race for it in a browser, since a test that has to win a race reports coverage
it does not have: a navigation announced before the read starts is waited for, however
late it was announced and however late it commits, one announced while the page is
being read costs that read, one announced after it is reported by the next call, and a
tab that never settles is named instead of described.

The first of those did not hold when this issue was opened: a request announced between
the window and the read was folded into the position the read is compared with, and the
tab was read through a navigation that was known.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any, cast

from camoufox_mcp.sessions.page import Page
from camoufox_mcp.tools import _settled_observation
from camoufox_mcp.tools._page_line import note_page, page_context_suffix
from tests.fakes import EventTab, RestlessTab
from tests.helpers import OBSERVATION_SNAPSHOT_MARK, OBSERVATION_TEXT_MARK

if TYPE_CHECKING:
    from collections.abc import Callable

    import pytest

    from tests.fakes import FakeRequest

CLICK = "http://tab.test/click"
INDEX = "http://tab.test/"
TEXT = {CLICK: "the page the click was made on", INDEX: "the page the click led to"}
TITLE = {CLICK: "Click Test", INDEX: "Index"}


class _Tab(EventTab):
    """A tab holding 1 document at a time, replaced when the test commits another.

    It answers the 3 calls an observation makes of the driver and records which
    document each read saw, so a test asserts on what was read, never on how long
    anything took.
    """

    def __init__(self) -> None:
        super().__init__()
        self.url = CLICK
        self.reads: list[str] = []
        self.during_read: list[Callable[[], object]] = []
        self.read = asyncio.Event()
        self.readiness_asked = asyncio.Event()
        self.readiness_checks = 0
        self.at_readiness_check: dict[int, Callable[[], object]] = {}

    def commit(self, url: str) -> None:
        """Replace the document, as the content process announces it."""
        self.url = url
        self.navigated()

    async def evaluate(self, expression: str, arg: Any = None) -> str:
        """The text of the document that was there when the read started."""
        seen = self.url
        self.reads.append(seen)
        if self.during_read:
            self.during_read.pop(0)()
        self.read.set()
        return TEXT[seen]

    async def title(self) -> str:
        return TITLE[self.url]

    async def wait_for_load_state(self, state: str, timeout: float | None = None) -> None:
        """A local document is ready at once; the call is the cue that it was asked."""
        self.readiness_checks += 1
        self.at_readiness_check.get(self.readiness_checks, lambda: None)()
        self.readiness_asked.set()


def _clicked() -> tuple[_Tab, Page]:
    """A tab on the click page, wired as a session wires one, as a click leaves it.

    ``note_page`` is what the tool wrapper runs before the body: it records where the
    agent was last shown the tab, and the newest document request the tab had issued.
    """
    tab = _Tab()
    page = Page(cast("Any", tab))
    note_page(page, "click")
    return tab, page


def _observed(url: str) -> str:
    return f"\n\n{OBSERVATION_TEXT_MARK}\n{TEXT[url]}"


async def test_an_announced_navigation_is_waited_for_until_it_commits() -> None:
    """Announced in time, committed late: the read waits for the new document.

    The page line gives up on a commit after its own budget, a trade made for actions
    nobody asked to observe. The first readiness check is the cue that it just did,
    and an observation reading the tab at that point returned the page being left.
    """
    tab, page = _clicked()
    request = tab.request(INDEX, "document")

    observing = asyncio.ensure_future(
        _settled_observation.settled_observation(page, "click", "text")
    )
    await tab.readiness_asked.wait()
    assert tab.reads == [], "the tab was read while its navigation was still to commit"

    tab.respond(request)
    tab.commit(INDEX)

    assert await observing == _observed(INDEX)
    assert tab.reads == [INDEX], tab.reads


async def test_a_navigation_announced_just_before_the_read_is_waited_for() -> None:
    """Announced after the window and before the read: known, so not read through.

    Every wait between the window and the read hands control back to the event loop.
    A request announced in the last of them used to be folded into the position the
    read is compared with, so nothing waited for its commit and the page being left
    was returned with the evidence in hand. Which wait is the last one is counted on
    a tab that stays put, so the fixture follows the code instead of naming a call.
    """
    still, page = _clicked()
    await _settled_observation.settled_observation(page, "click", "text")
    last_check = still.readiness_checks

    tab, page = _clicked()
    announced: list[FakeRequest] = []
    in_flight = asyncio.Event()

    def announce() -> None:
        announced.append(tab.request(INDEX, "document"))
        in_flight.set()

    tab.at_readiness_check[last_check] = announce

    observing = asyncio.ensure_future(
        _settled_observation.settled_observation(page, "click", "text")
    )
    await in_flight.wait()
    tab.respond(announced[0])
    tab.commit(INDEX)

    assert await observing == _observed(INDEX)
    assert tab.reads == [INDEX], tab.reads


async def test_a_navigation_announced_during_the_read_is_read_again() -> None:
    """Announced while the page was being read: that read is of a page being left."""
    tab, page = _clicked()
    announced: list[FakeRequest] = []
    tab.during_read.append(lambda: announced.append(tab.request(INDEX, "document")))

    observing = asyncio.ensure_future(
        _settled_observation.settled_observation(page, "click", "text")
    )
    await tab.read.wait()
    tab.respond(announced[0])
    tab.commit(INDEX)

    assert await observing == _observed(INDEX)
    assert tab.reads == [CLICK, INDEX], tab.reads


async def test_a_navigation_announced_after_the_read_is_reported_by_the_next_call() -> None:
    """Issue #37's order of events: nothing the tool could wait for existed yet.

    The result is then the page as it stood, described once and named by nothing that
    contradicts it. The move is not lost: the next call on the tab reports it.
    """
    tab, page = _clicked()

    observed = await _settled_observation.settled_observation(page, "click", "text")

    assert observed == _observed(CLICK)
    assert tab.reads == [CLICK], tab.reads
    assert await page_context_suffix(page, "click", f"Clicked <a>{observed}") == ""

    tab.respond(tab.request(INDEX, "document"))
    tab.commit(INDEX)

    note_page(page, "click")
    reported = await page_context_suffix(page, "click", "Clicked <button>")
    assert reported == f"\n[page] {TITLE[INDEX]} | {INDEX}", reported


async def _capture(page: Any, mode: str) -> str:
    page.captures += 1
    return f"\n\n{OBSERVATION_SNAPSHOT_MARK}\n[page] whatever it was"


async def test_a_tab_that_will_not_settle_is_named_not_described(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Handing back no tree is defensible. Handing it back in silence is not."""
    tab = RestlessTab()
    monkeypatch.setattr(_settled_observation, "observe_suffix", _capture)

    result = await _settled_observation.settled_observation(tab, "click", "snapshot")

    assert result == _settled_observation.KEPT_MOVING, result
    assert "observation skipped" in result, result
    assert "call snapshot" in result, result
    # Tried twice, then gave up: a tab in a redirect loop must not be read forever.
    assert tab.captures == 2, tab.captures


async def test_observe_none_starts_no_wait_and_no_capture(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The default must stay free: no capture, and nothing appended."""
    tab = RestlessTab()
    monkeypatch.setattr(_settled_observation, "observe_suffix", _capture)

    assert await _settled_observation.settled_observation(tab, "click", "none") == ""
    assert tab.captures == 0, tab.captures
