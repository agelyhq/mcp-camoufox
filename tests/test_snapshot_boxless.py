"""A ``display: contents`` wrapper has no box of its own, and the walk passes through it.

Measured on the OVHcloud sign-in page: its inputs and Login button sit in a ``<form>``
styled ``display: contents``, whose rect is 0x0, so the walk pruned the whole form and
the snapshot showed none of them while ``find`` returned all 3. The page here mimics that
structure; an ``aria-hidden`` boxless wrapper still hides what it holds.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from tests.helpers import evaluate, open_page, snapshot_text

if TYPE_CHECKING:
    from fastmcp import Client

SIGN_IN_JS = (
    "(() => { document.body.innerHTML = "
    '\'<div class="panel" style="display:flex;flex-direction:column">'
    '<form id="login-form" style="display:contents">'
    '<div><div class="field"><input id="account" type="text" aria-label="Account ID"></div></div>'
    '<div><div class="field"><input id="password" type="password" aria-label="Password"></div></div>'
    '<div style="display:flex"><button id="login-submit" type="submit">Login</button></div>'
    "</form>"
    '<div style="display:contents" aria-hidden="true"><button>Hidden helper</button></div>'
    '<button type="button">Forgot password?</button></div>\';'
    " return document.getElementById('login-form').getBoundingClientRect().width; })()"
)


async def test_controls_inside_a_display_contents_form_are_in_the_snapshot(
    client: Client, flask_server: str
) -> None:
    await open_page(client, f"{flask_server}/")
    width = await evaluate(client, "test", SIGN_IN_JS)

    snap = await snapshot_text(client)

    assert width == "0", "the fixture must reproduce the boxless form"
    assert "Account ID" in snap, snap
    assert "Password" in snap, snap
    assert "Login" in snap, snap
    assert "Forgot password?" in snap, snap
    assert "Hidden helper" not in snap, snap
