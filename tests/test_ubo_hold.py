"""The product default, uBlock Origin on, across its list-loading hold.

The rest of the suite launches its browsers without any extension
(``tests/helpers.py:isolate_camoufox_env``), so this is where the configuration users run
by default is driven through a session's first calls: a first ``navigate``, then a link
click. On browser 159 the bundled extension suspends every request while it loads its
filter lists, soon enough after the launch to catch that click, and nothing in the client
says when the hold begins or ends. So a destination is waited for by appearance, with a
deadline as guardrail only, and the next ``navigate`` is given that same guardrail as its
timeout, since it absorbs a hold that begins under it. What is pinned is that the session
works through the hold: the click lands, the ``navigate`` reports the page it loaded, and
a link click on it lands too. Real Camoufox and Flask.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from tests.helpers import PROFILE, evaluate, open_page, tool_text
from tests.waits import poll_until

if TYPE_CHECKING:
    from pathlib import Path

    from fastmcp import Client, FastMCP

# Past the longest hold measured (33 s on a new profile, under a load average above 57):
# a guardrail on the appearance waited for, never a duration waited out.
HOLD_DEADLINE_S = 120.0


@pytest.fixture
def mcp_server(data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> FastMCP:
    from tests.helpers import server_for

    return server_for(monkeypatch, data_dir, CAMOUFOX_BUNDLED_ADDONS="true")


async def _pathname(client: Client) -> str:
    try:
        return json.loads(await evaluate(client, PROFILE, "location.pathname"))
    except json.JSONDecodeError:
        return ""


async def _click_lands(client: Client, selector: str, path: str) -> None:
    clicked = tool_text(await client.call_tool("click", {"profile": PROFILE, "selector": selector}))
    assert not clicked.startswith(("Error", "Timeout")), clicked
    landed, ok = await poll_until(
        lambda: _pathname(client), lambda now: now == path, deadline=HOLD_DEADLINE_S
    )
    assert ok, f"the click on {selector} never landed on {path}: still on {landed!r}"


async def test_a_session_works_through_the_hold_after_its_first_navigate(
    client: Client, flask_server: str
) -> None:
    await open_page(client, f"{flask_server}/")
    await _click_lands(client, "a[href='/click']", "/click")

    navigated = tool_text(
        await client.call_tool(
            "navigate",
            {
                "profile": PROFILE,
                "url": f"{flask_server}/fill",
                "timeout": int(HOLD_DEADLINE_S * 1000),
            },
        )
    )
    assert navigated.startswith("Navigated to: "), navigated
    assert f"({flask_server}/fill)" in navigated, navigated

    await _click_lands(client, ".nav a", "/")
