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

What this cannot close: the 2 halves are still 2 driver calls, each preceded by the
driver's own bookkeeping, and nothing reaches the browser as 1 message. A stall of more
than 500 ms between them, anywhere along the way, still lets the browser repeat the key.
Observed once, on a machine with its swap nearly full and a load average above 60: 1
character of a vault fill came out 5 times in the same field.

Typing a text is the driver's own loop, restated because it has to press each key this
way: a character of the US layout is a key press, any other one is inserted as text.
"""

from __future__ import annotations

import asyncio
from typing import Any

# The characters the driver types as key presses: printable ASCII, plus the 2 line
# breaks it reads as Enter. Everything else has no key and is inserted as text.
_FIRST_KEY_CHAR = " "
_LAST_KEY_CHAR = "~"
_ENTER_CHARS = "\n\r"
_COMBINATION_SEPARATOR = "+"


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


async def type_text(keyboard: Any, text: str) -> None:
    """Type ``text`` 1 character at a time, each key released as it is pressed."""
    for char in text:
        if _FIRST_KEY_CHAR <= char <= _LAST_KEY_CHAR or char in _ENTER_CHARS:
            await _press_and_release(keyboard, char)
        else:
            await keyboard.insert_text(char)


async def _press_and_release(keyboard: Any, key: str) -> None:
    # Both are awaited to the end before either error is raised: a release left in
    # flight would answer after the caller had moved on.
    outcomes = await asyncio.gather(keyboard.down(key), keyboard.up(key), return_exceptions=True)
    for outcome in outcomes:
        if isinstance(outcome, BaseException):
            raise outcome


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
