"""Key presses whose release is already sent when the press reaches the page.

The driver's own press sends the key down, waits for the page to have handled it, and
only then sends the key up. From the 159 build the browser repeats a key that stays
down, the way an operating system does: 500 ms after the press, then about every 30 ms,
until the release arrives (juggler ``PageHandler.js``, ``_holdKey``). So a keydown the
page takes longer than that to handle, because its handler is slow or the machine is
busy, was typed again before its release had even been sent. Measured on 159.0-beta.43
with a page that blocks 700 ms in its keydown handler: 8 presses of 8 arrived twice, the
second one flagged ``repeat``, and none did once the release was sent with the press.

For a credential it is worse than a doubled character. The repeat goes wherever focus
is by then, and the check that binds a key to its field (``guarded_typing``) runs before
the press, not before a repeat the browser adds on its own.

So both halves of a press are sent at once. The browser clears the key it holds the
moment it receives the release, before the press has reached the page, and still
delivers the 2 in order: the page sees 1 keydown, then 1 keyup.

What this cannot close: the driver, a process of its own, still writes the 2 halves to
the browser one after the other. A machine that suspends it more than 500 ms between the
2 writes lets the browser repeat the key, and no driver call sends both as 1 message. So
each press is timed: one answered in full sooner than the browser's delay cannot have
been repeated, and one that took longer is reported to the caller, which looks at the
field (``plain_typing``, ``guarded_typing``).

Typing a text is the driver's own loop, restated because it has to press each key this
way: a character of the US layout is a key press, any other one is inserted as text.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

# The characters the driver types as key presses: printable ASCII, plus the 2 line
# breaks it reads as Enter. Everything else has no key and is inserted as text.
_FIRST_KEY_CHAR = " "
_LAST_KEY_CHAR = "~"
_ENTER_CHARS = "\n\r"
_COMBINATION_SEPARATOR = "+"
# How long the browser lets a key stay down before it repeats it is 500 ms, on every
# identity (juggler ``PageHandler.js``, ``kOsInput``). Kept under it for clock rounding.
_REPEAT_POSSIBLE_AFTER = 0.45
# How many times a text is typed in all when the browser keeps repeating one of its keys.
MAX_ATTEMPTS = 3


async def tap_key(keyboard: Any, key: str) -> None:
    """Press ``key`` once: a key name, a character, or a combination like ``Control+A``.

    Modifiers are held around the last key and released in reverse, as the driver does.
    An unknown key name raises the driver's own error, and whichever modifier was
    already down is released first.
    """
    *modifiers, last = _keys_of(key)
    held: list[str] = []
    try:
        for modifier in modifiers:
            await keyboard.down(modifier)
            held.append(modifier)
        await _press_and_release(keyboard, last)
    finally:
        for modifier in reversed(held):
            await keyboard.up(modifier)


async def type_text(keyboard: Any, text: str) -> bool:
    """Type ``text`` 1 character at a time, each key released as it is pressed.

    Returns whether the browser may have repeated one of the keys: a doubt, not a fact,
    since a page slow to handle a key takes as long.
    """
    doubt = False
    for char in text:
        if _FIRST_KEY_CHAR <= char <= _LAST_KEY_CHAR or char in _ENTER_CHARS:
            doubt = await _press_and_release(keyboard, char) or doubt
        else:
            await keyboard.insert_text(char)
    return doubt


def typed_length(text: str) -> int:
    """The length a page reads for ``text``: UTF-16 units, not code points."""
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


async def _press_and_release(keyboard: Any, key: str) -> bool:
    """Press ``key`` once; whether it was down long enough for the browser to repeat it."""
    started = time.monotonic()
    # Both are awaited to the end before either error is raised: a release left in
    # flight would answer after the caller had moved on.
    outcomes = await asyncio.gather(keyboard.down(key), keyboard.up(key), return_exceptions=True)
    for outcome in outcomes:
        if isinstance(outcome, BaseException):
            raise outcome
    return time.monotonic() - started >= _REPEAT_POSSIBLE_AFTER


def _keys_of(combination: str) -> list[str]:
    """Split ``Control+Shift+A`` into its keys; a ``+`` with nothing before it is a key."""
    keys: list[str] = []
    building = ""
    for char in combination:
        if char == _COMBINATION_SEPARATOR and building:
            keys.append(building)
            building = ""
        else:
            building += char
    keys.append(building)
    return keys
