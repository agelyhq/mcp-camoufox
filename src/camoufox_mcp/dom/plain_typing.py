"""Typing an ordinary value, and making good a key the browser typed twice.

A driver suspended more than 500 ms between the press of a key and its release lets the
browser repeat that key (``dom/keys.py``). The value is then wrong and nothing says so: a
password one character too long is a failed login. So when a key took long enough for it
to be possible, and only then, the field is compared with the text, and a field that does
not hold it is cleared and typed again.

A field can differ for reasons of its own (a mask, a ``maxlength``). Typing again changes
nothing there, and an attempt no key of which was slow is taken as it is, so such a page
only ever costs the retries, and a note. A text holding an Enter is never typed again: the
page may have sent it, and an emptied chat box would then send the same message twice.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from camoufox_mcp.dom.errors import raise_for, stale_uid
from camoufox_mcp.dom.identity import element_call
from camoufox_mcp.dom.keys import ENTER_CHARS, MAX_ATTEMPTS, tap_key, type_text

if TYPE_CHECKING:
    from camoufox_mcp.dom.page_protocol import ActionablePage

UNSURE_TYPING = (
    " (typing stalled and the browser may have repeated a key: the field does not hold "
    "exactly this text, check it)"
)


async def type_plain(
    page: ActionablePage, uid: str, text: str, clear_first: bool, before: int
) -> bool:
    """Type ``text`` into the focused field ``uid``; whether nothing suggests a repeated key.

    ``before`` is how many characters the field keeps in front of the text. A field that
    kept some is not typed again: what to clear would be a guess.
    """
    repeatable = clear_first and not any(char in ENTER_CHARS for char in text)
    for attempt in range(1, MAX_ATTEMPTS + 1):
        if not await type_text(page.raw.keyboard, text):
            return True
        exact, focused = await _holds(page, uid, text, before)
        if exact:
            return True
        if attempt == MAX_ATTEMPTS or not (repeatable and focused):
            return False
        info = await element_call(page, "prepareFill", uid, {"clear": True})
        raise_for(info, uid, op="prepareFill")
        if info.get("had"):
            await tap_key(page.raw.keyboard, "Delete")
    return False


async def _holds(page: ActionablePage, uid: str, text: str, before: int) -> tuple[bool, bool]:
    """Whether the field holds ``text``, and whether it still has focus."""
    try:
        info = await element_call(page, "holdsTyped", uid, {"text": text, "before": before})
        raise_for(info, uid, op="holdsTyped")
    except ValueError as exc:
        # The text's own Enter, or its last character, took the page elsewhere. The typing
        # happened, so this is a doubt to report and not a failed call.
        if str(exc) == stale_uid(uid):
            return False, False
        raise
    return info.get("exact") is True, info.get("held") is True
