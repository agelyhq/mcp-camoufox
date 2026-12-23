"""Several tabs in 1 session: which one a call acts on, and what an index names."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from tests.helpers import PROFILE, evaluate, open_page, tool_text

if TYPE_CHECKING:
    from fastmcp import Client

_TAB = re.compile(r"^\[(?P<index>\d+)\](?P<active>[* ]) .*  (?P<url>\S+)$")


async def _call(client: Client, tool: str, **args: object) -> str:
    return tool_text(await client.call_tool(tool, {"profile": PROFILE, **args}))


async def _tabs(client: Client) -> dict[int, tuple[str, bool]]:
    """``{index: (url, active)}`` as ``list_pages`` renders it."""
    tabs = {}
    for line in (await _call(client, "list_pages")).splitlines():
        match = _TAB.match(line)
        assert match, line
        tabs[int(match["index"])] = (match["url"], match["active"] == "*")
    return tabs


async def _where(client: Client) -> str:
    return await evaluate(client, PROFILE, "location.pathname")


async def _three_tabs(client: Client, base: str) -> None:
    await open_page(client, f"{base}/click")
    await _call(client, "new_page", url=f"{base}/fill")
    await _call(client, "new_page", url=f"{base}/scroll")


async def test_select_page_moves_every_later_call_to_that_tab(
    client: Client, flask_server: str
) -> None:
    await _three_tabs(client, flask_server)
    assert await _where(client) == '"/scroll"', "a new tab is the active one"

    selected = await _call(client, "select_page", page_idx=0)
    assert selected.startswith(f"Selected tab [0]: Click Test ({flask_server}/click)"), selected
    assert await _where(client) == '"/click"'
    assert (await _call(client, "click", selector="#btn-single")).startswith("Clicked <button>")
    assert await _tabs(client) == {
        0: (f"{flask_server}/click", True),
        1: (f"{flask_server}/fill", False),
        2: (f"{flask_server}/scroll", False),
    }

    # A navigation moves the selected tab and no other.
    await open_page(client, f"{flask_server}/dialog")
    await _call(client, "select_page", page_idx=1)
    assert await _where(client) == '"/fill"'
    assert (await _tabs(client))[0] == (f"{flask_server}/dialog", False)


async def test_close_page_keeps_the_other_tabs_their_index_and_an_active_one(
    client: Client, flask_server: str
) -> None:
    await _three_tabs(client, flask_server)

    closed = await _call(client, "close_page", page_idx=1)
    assert closed.startswith("Closed tab [1] (2 remaining)"), closed
    assert await _where(client) == '"/scroll"', "closing another tab moved the active one"

    # The active one goes: another takes over, under the index it always had.
    closed = await _call(client, "close_page", page_idx=2)
    assert closed.startswith("Closed tab [2] (1 remaining)"), closed
    assert await _tabs(client) == {0: (f"{flask_server}/click", True)}
    assert await _where(client) == '"/click"'

    # A freed index is never given to another tab.
    await _call(client, "new_page", url=f"{flask_server}/fill")
    assert sorted(await _tabs(client)) == [0, 3]


async def test_an_index_naming_no_tab_is_refused_and_changes_nothing(
    client: Client, flask_server: str
) -> None:
    await _three_tabs(client, flask_server)
    await _call(client, "close_page", page_idx=1)
    before = await _tabs(client)

    for tool in ("select_page", "close_page"):
        for index in (1, 99, -1):
            result = await _call(client, tool, page_idx=index)
            expected = f"Error: UnknownPageIndexError: no page at index {index}"
            assert result == expected, (tool, index, result)
    assert await _tabs(client) == before


async def test_closing_the_last_tab_leaves_a_blank_one_to_work_in(
    client: Client, flask_server: str
) -> None:
    """The browser opens no tab once its last one is gone, so the session keeps one."""
    await open_page(client, f"{flask_server}/click")
    closed = await _call(client, "close_page", page_idx=0)
    assert closed.startswith("Closed tab [0], the last one; a blank tab [1] replaces it"), closed
    assert await _tabs(client) == {1: ("about:blank", True)}

    await open_page(client, f"{flask_server}/fill")
    assert await _where(client) == '"/fill"'
    opened = await _call(client, "new_page", url=f"{flask_server}/scroll")
    assert opened.startswith("Opened tab [2]"), opened
    assert await _where(client) == '"/scroll"'
