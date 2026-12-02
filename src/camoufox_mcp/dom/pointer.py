"""A pointer click whose wait for the browser's acknowledgement is bounded.

The driver's click returns only once the content process reports each event handled.
When the page has opened a native OS window, a WebAuthn security-key prompt above all,
that report can be held back for as long as the window stays open, so an unbounded
click blocked a tool for 549 s. The click is therefore bounded here, and an expired
budget is reported as an unconfirmed click rather than raised: the events may well
have landed, and calling it a failure would invite a second click on top of the first.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from camoufox_mcp.deadlines import bounded
from camoufox_mcp.dom.waiting import CLICK_CONFIRM_TIMEOUT, render_deadline

if TYPE_CHECKING:
    from camoufox_mcp.dom.page_protocol import ActionablePage

# Appended to an action's result when its click went unacknowledged. Nothing on the
# page can answer a native window, and nothing here can tell whether one is open, so
# the note says what is known and points at the reads that show the rest.
UNCONFIRMED_CLICK = (
    "\n[click unconfirmed: the browser did not acknowledge it within {budget}, so it "
    "may or may not have landed. A native window the page opened (security key, "
    "passkey, print, file picker) can hold input back; it cannot be answered from "
    "here. Take a screenshot or snapshot before acting again]"
)


def unconfirmed_click_note(timeout: float = CLICK_CONFIRM_TIMEOUT) -> str:
    """The note an action appends when :func:`click_point` returned ``False``."""
    return UNCONFIRMED_CLICK.format(budget=render_deadline(timeout))


async def click_point(
    page: ActionablePage,
    x: float,
    y: float,
    *,
    click_count: int = 1,
    timeout: float = CLICK_CONFIRM_TIMEOUT,
) -> bool:
    """Click viewport point (``x``, ``y``); ``False`` when the browser did not confirm it.

    ``timeout`` bounds the whole click, press and release included. On expiry the
    pending call is cancelled through :func:`bounded`, so a late acknowledgement is
    discarded by the driver instead of surfacing as an unretrieved exception.
    """
    try:
        await bounded(page.raw.mouse.click(x, y, click_count=click_count), timeout)
    except TimeoutError:
        return False
    return True
