"""A key is typed once, however long the page takes to handle it.

From the 159 build the browser repeats a key that stays down, as an operating system
does: 500 ms after the press, then about every 30 ms, until the release. The driver's
own press sends the release only once the page has handled the press, so on a page whose
keydown handler is slow, or on a busy machine, the key was typed again before its
release had been sent. Measured on 159.0-beta.43 with the driver's own press and a
handler busy for 700 ms: 8 presses of 8 arrived twice, the second flagged ``repeat``.

``/slow-keys`` is that page. It counts what its field receives and publishes how long
its handler really kept each key, which is the control: a page that was not slow enough
to make the browser repeat would let this pass for nothing. Real Camoufox and Flask.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import TYPE_CHECKING

from tests.helpers import PROFILE, evaluate, extract_uid, open_and_snapshot, tool_text

if TYPE_CHECKING:
    from fastmcp import Client

SRC = Path(__file__).resolve().parent.parent / "src" / "camoufox_mcp"
# The driver's 2 calls that release a key only once the page has handled its press.
DRIVER_PRESSES = frozenset({"press", "type"})

# How long the browser lets a key stay down before it repeats it, on every identity
# (juggler ``PageHandler.js``, ``kOsInput``).
REPEAT_DELAY_MS = 500

TALLY_JS = "JSON.parse(document.documentElement.getAttribute('data-keys'))"
VALUE_JS = "document.getElementById('slow').value"


async def test_a_key_the_page_is_slow_to_handle_is_typed_once(
    client: Client, flask_server: str
) -> None:
    """``fill`` and ``press_key`` each land 1 keydown per key on a page that holds it.

    The 2 tools are the 2 doors a key goes through outside a vault fill, whose own door
    is pinned in :mod:`tests.test_credentials_hostile`.
    """
    uid = extract_uid(await open_and_snapshot(client, f"{flask_server}/slow-keys"), "Slow field")

    filled = tool_text(
        await client.call_tool("fill", {"profile": PROFILE, "uid": uid, "value": "ab"})
    )
    after_fill = await evaluate(client, PROFILE, VALUE_JS)
    pressed = tool_text(await client.call_tool("press_key", {"profile": PROFILE, "key": "x"}))
    after_press = await evaluate(client, PROFILE, VALUE_JS)
    tally = json.loads(await evaluate(client, PROFILE, TALLY_JS))

    assert tally["shortest_busy_ms"] >= REPEAT_DELAY_MS, (
        f"the page did not hold its keys long enough for the browser to repeat one: {tally}"
    )
    assert filled.startswith("Filled <input> with 2 chars"), filled
    assert json.loads(after_fill) == "ab", after_fill
    assert pressed.startswith("Pressed x"), pressed
    assert json.loads(after_press) == "abx", after_press
    assert (tally["keydowns"], tally["repeats"], tally["keyups"]) == (3, 0, 3), tally


def test_no_key_under_src_goes_through_the_drivers_own_press() -> None:
    """``keyboard.press`` and ``keyboard.type`` stay out of src, read off the AST.

    Either one brings the repeat back for whichever tool calls it, and only on a slow
    page, which is where no ordinary test would see it: ``dom/keys.py`` is the 1 door.
    """
    hits = [
        f"{path.relative_to(SRC)}:{node.lineno}"
        for path in sorted(SRC.rglob("*.py"))
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Attribute)
        and node.attr in DRIVER_PRESSES
        and isinstance(node.value, ast.Attribute)
        and node.value.attr == "keyboard"
    ]
    assert hits == [], f"a key is pressed without its release: {hits}"
