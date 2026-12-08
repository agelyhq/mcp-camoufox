"""Typing a value one key at a time, each key bound to the field that was checked.

A key goes wherever focus is when it lands, and the page runs between any 2 protocol
round trips: a check made once before the first key binds nothing. So before every key
(the clearing ``Delete`` or ``End`` included) one synchronous page turn asks whether the
field still holds focus and reads the document's URL, and typing stops at the first
answer that is not the field, the document, or a URL ``url_ok`` accepts. A check after
the last key covers the final one.

A key is 1 keydown and never more: its release is sent with it (``dom/keys.py``), or
the 159 build would repeat a key the page is slow to handle, into whatever holds focus
by then, with no check in between.

What this cannot close: a page that moves focus away and back between a check and the
key it guards catches that 1 key, and a page's own key handler sees every key typed
into its own field, as it would a human's. What it does close is the common shapes: a
focus handler redirecting the first key, a widget advancing focus to the next box, an
<iframe> taking focus, a navigation committing mid-typing.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from camoufox_mcp.dom.errors import FocusLostError, PageMovedError, raise_for, stale_uid
from camoufox_mcp.dom.identity import element_call
from camoufox_mcp.dom.keys import tap_key, type_text

if TYPE_CHECKING:
    from collections.abc import Callable

    from camoufox_mcp.dom.page_protocol import ActionablePage

FOCUS_LOST = "focus left the field while typing"
PAGE_MOVED = "page changed while typing"
_OP = "focusHeld"


async def type_guarded(
    page: ActionablePage,
    uid: str,
    value: str,
    first_key: str | None,
    url_ok: Callable[[str], bool] | None,
) -> None:
    """Press ``first_key`` (if any), then type ``value`` 1 character at a time.

    Raises :class:`FocusLostError` or :class:`PageMovedError` before the first key that
    would no longer reach the checked field; neither message names the value.
    """
    if first_key is not None:
        await _hold(page, uid, url_ok)
        await tap_key(page.raw.keyboard, first_key)
    for char in value:
        await _hold(page, uid, url_ok)
        await type_text(page.raw.keyboard, char)
    await _hold(page, uid, url_ok)


async def _hold(page: ActionablePage, uid: str, url_ok: Callable[[str], bool] | None) -> None:
    try:
        info = await element_call(page, _OP, uid, {})
        raise_for(info, uid, op=_OP)
    except ValueError as exc:
        # The store went with its document, or the element left it: a navigation or a
        # re-render committed while typing, which is a moved page, not a stale request.
        if str(exc) == stale_uid(uid):
            raise PageMovedError(PAGE_MOVED) from None
        raise
    if info.get("held") is not True:
        raise FocusLostError(FOCUS_LOST)
    if url_ok is not None and not url_ok(str(info.get("href", ""))):
        raise PageMovedError(PAGE_MOVED)
