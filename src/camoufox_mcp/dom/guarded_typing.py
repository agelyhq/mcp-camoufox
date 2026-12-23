"""Typing a value one key at a time, each key bound to the field that was checked.

A key goes wherever focus is when it lands, and the page runs between any 2 protocol
round trips: a check made once before the first key binds nothing. So before every key
(the clearing ``Delete`` or ``End`` included) one synchronous page turn asks whether the
field still holds focus and reads the document's URL, and typing stops at the first
answer that is not the field, the document, or a URL ``url_ok`` accepts. A check after
the last key covers the final one.

A key's release is sent with it (``dom/keys.py``), or the 159 build would repeat a key the
page is slow to handle, into whatever holds focus by then, with no check in between. A
driver suspended between the 2 can still let it: after a key that took that long, the
check also reads how many characters the field holds, and more than were typed means
clearing it and typing the value again. Never which characters: the secret itself is not
sent to a script to be compared.

What this cannot close: a page that moves focus away and back between a check and the
key it guards catches that 1 key, and a page's own key handler sees every key typed
into its own field, as it would a human's. What it does close is the common shapes: a
focus handler redirecting the first key, a widget advancing focus to the next box, an
<iframe> taking focus, a navigation committing mid-typing.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from camoufox_mcp.dom.errors import (
    FocusLostError,
    KeyRepeatedError,
    PageMovedError,
    raise_for,
    stale_uid,
)
from camoufox_mcp.dom.identity import element_call
from camoufox_mcp.dom.keys import MAX_ATTEMPTS, tap_key, type_text, typed_length

if TYPE_CHECKING:
    from collections.abc import Callable

    from camoufox_mcp.dom.page_protocol import ActionablePage

FOCUS_LOST = "focus left the field while typing"
PAGE_MOVED = "page changed while typing"
KEY_REPEATED = "a key may have been typed twice; the field may hold a wrong value"
_OP = "focusHeld"
# ``prepareFill`` again on the same field: focus it, select what it holds, keep its mark.
_RETAKE = {"clear": True, "vault": True}


async def type_guarded(
    page: ActionablePage,
    uid: str,
    value: str,
    first_key: str | None,
    url_ok: Callable[[str], bool] | None,
) -> None:
    """Press ``first_key`` (if any), then type ``value`` 1 character at a time.

    Raises :class:`FocusLostError` or :class:`PageMovedError` before the first key that
    would no longer reach the checked field, and :class:`KeyRepeatedError` when the browser
    repeated a key on every attempt; no message names the value.
    """
    if first_key is not None:
        await _hold(page, uid, url_ok)
        await tap_key(page.raw.keyboard, first_key)
    for attempt in range(MAX_ATTEMPTS):
        if attempt:
            again = await element_call(page, "prepareFill", uid, _RETAKE)
            raise_for(again, uid, op="prepareFill")
            await _hold(page, uid, url_ok)
            await tap_key(page.raw.keyboard, "Delete")
        if await _type_once(page, uid, value, url_ok):
            await _hold(page, uid, url_ok)
            return
    raise KeyRepeatedError(KEY_REPEATED)


async def _type_once(
    page: ActionablePage, uid: str, value: str, url_ok: Callable[[str], bool] | None
) -> bool:
    """Type ``value`` into the empty field; ``False`` at a key it received more than once.

    A page that adds characters of its own AND is slow enough to raise the doubt reads the
    same, and is refused: calling a wrong password typed would be worse.
    """
    for index, char in enumerate(value):
        await _hold(page, uid, url_ok)
        if await type_text(page.raw.keyboard, char):
            held = await _hold(page, uid, url_ok, measure=True)
            if held > typed_length(value[: index + 1]):
                return False
    return True


async def _hold(
    page: ActionablePage,
    uid: str,
    url_ok: Callable[[str], bool] | None,
    *,
    measure: bool = False,
) -> int:
    """Refuse unless the field and the URL still hold; how much it holds, if measured."""
    try:
        info = await element_call(page, _OP, uid, {"measure": measure})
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
    return int(info.get("length") or 0)
