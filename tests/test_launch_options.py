"""What ``navigate``'s launch options and ``CAMOUFOX_HUMANIZE`` do to the browser.

Read off the browser and the site, never off the launch arguments, and each against the
same page opened without the option: an assertion the default satisfies proves nothing.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest
from fastmcp import Client

from tests.helpers import evaluate, server_for, tool_text
from tests.server_launch import IMAGE_PATH, REQUESTED, SCRIPT_PATH

if TYPE_CHECKING:
    from pathlib import Path

SIZES_JS = "[window.outerWidth, window.outerHeight, window.innerWidth, window.innerHeight]"
IMAGE_JS = "document.getElementById('image').naturalWidth"
MOVES_JS = "Number(document.documentElement.getAttribute('data-moves') || 0)"
# A real connection gathering candidates, or why there is none.
WEBRTC_JS = """
(() => {
  if (typeof RTCPeerConnection === 'undefined') return 'absent';
  const connection = new RTCPeerConnection();
  connection.createDataChannel('probe');
  const state = connection.signalingState;
  connection.close();
  return state;
})()
"""


async def _open(client: Client, base: str, profile: str, **options: object) -> str:
    args = {"profile": profile, "url": f"{base}/launch-options", **options}
    return tool_text(await client.call_tool("navigate", args))


async def _read(client: Client, profile: str, expression: str) -> Any:
    return json.loads(await evaluate(client, profile, expression))


async def test_the_viewport_options_size_the_window(client: Client, flask_server: str) -> None:
    """2 sizes, so neither can be the window the browser would have picked anyway.

    Both fit the smallest screen an identity draws (1366x768, 720 of it free): the browser
    trims a window to its identity's screen, which a height of 820 met 11 times in 45.
    """
    for width, height in ((1000, 600), (1200, 660)):
        profile = f"window-{width}"
        await _open(client, flask_server, profile, viewport_width=width, viewport_height=height)
        sizes = await _read(client, profile, SIZES_JS)
        assert sizes[:2] == [width, height], sizes
        assert 0 < sizes[2] <= width and 0 < sizes[3] < height, sizes

    # Fixed at the launch: a later call says it changed nothing, and changed nothing.
    again = await _open(
        client, flask_server, "window-1000", viewport_width=1200, viewport_height=660
    )
    assert "options ignored: viewport_height, viewport_width" in again, again
    assert (await _read(client, "window-1000", SIZES_JS))[:2] == [1000, 600]


async def test_half_a_viewport_is_refused_and_opens_no_browser(
    client: Client, flask_server: str
) -> None:
    for half in ({"viewport_width": 1000}, {"viewport_height": 700}):
        refused = await _open(client, flask_server, "half", **half)
        assert refused == (
            "Error: ValueError: viewport_width and viewport_height must be supplied together; "
            "a window size needs both"
        ), refused
    assert tool_text(await client.call_tool("list_sessions", {})) == "No active sessions."


async def test_the_server_wide_viewport_is_the_default_of_every_launch(
    monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    async with Client(server_for(monkeypatch, data_dir, CAMOUFOX_VIEWPORT="1100x640")) as client:
        await _open(client, flask_server, "default")
        assert (await _read(client, "default", SIZES_JS))[:2] == [1100, 640]


async def test_block_images_requests_no_image_and_still_runs_the_page(
    client: Client, flask_server: str
) -> None:
    REQUESTED.clear()
    await _open(client, flask_server, "images")
    assert await _read(client, "images", IMAGE_JS) == 1
    assert dict(REQUESTED) == {IMAGE_PATH: 1, SCRIPT_PATH: 1}

    REQUESTED.clear()
    await _open(client, flask_server, "no-images", block_images=True)
    assert await _read(client, "no-images", IMAGE_JS) == 0
    assert dict(REQUESTED) == {SCRIPT_PATH: 1}


async def test_block_webrtc_leaves_the_page_no_peer_connection(
    client: Client, flask_server: str
) -> None:
    await _open(client, flask_server, "webrtc")
    assert await _read(client, "webrtc", WEBRTC_JS) == "stable"

    await _open(client, flask_server, "no-webrtc", block_webrtc=True)
    assert await _read(client, "no-webrtc", WEBRTC_JS) == "absent"


# Strict: the day a pinned build honours the setting again, this turns red and the mark goes.
_IGNORED_BY_THE_PIN = pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="Camoufox 159.0-beta.43 ignores humanize: 1 move per click, where 158 draws a path",
)


@pytest.mark.parametrize(
    ("humanize", "travels"),
    [("false", False), pytest.param("1.0", True, marks=_IGNORED_BY_THE_PIN)],
)
async def test_humanize_moves_the_pointer_along_a_path(
    monkeypatch: pytest.MonkeyPatch,
    data_dir: Path,
    flask_server: str,
    humanize: str,
    travels: bool,
) -> None:
    """The page sees 1 move per click without it, and a trail of them with it."""
    server = server_for(monkeypatch, data_dir, CAMOUFOX_HUMANIZE=humanize)
    async with Client(server) as client:
        await _open(client, flask_server, "pointer", viewport_width=1200, viewport_height=900)
        await client.call_tool("click_at", {"profile": "pointer", "x": 60, "y": 200})
        before = await _read(client, "pointer", MOVES_JS)
        clicked = tool_text(
            await client.call_tool("click_at", {"profile": "pointer", "x": 700, "y": 450})
        )
        moves = await _read(client, "pointer", MOVES_JS) - before

    assert "unconfirmed" not in clicked, clicked
    assert (moves > 5) if travels else (moves == 1), moves
