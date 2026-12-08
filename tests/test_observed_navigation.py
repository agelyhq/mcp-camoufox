"""What ``observe`` returns when the action it follows navigates the tab.

An observation exists so the next call can act without paying for a fresh snapshot.
A tree of a document that has already been replaced is therefore worse than no tree:
every uid in it fails immediately, the result carries 2 contradictory ``[page]``
lines, and nothing in it tells the agent which one to believe.

The old regression test clicked ``#btn-single``, which cannot navigate, so it
reported coverage of this that it did not have.

Which document an observation describes depends on when the browser announces the
navigation, a race the product bounds and does not promise to win:
``test_observation_interleavings.py`` holds the measurements, and each order of events
as a fixture. So every attempt here is held to what is true at any speed, a result that
never describes 1 page while naming another, and the action is repeated until the
browser announces its navigation in time, which is the outcome these tests are about.
The repeats are capped (``tests/waits.py:LOST_ATTEMPTS_ALLOWED``): a product that
never waits loses nearly every attempt, and must not pass on the 1 it happens to win.
The scripted tests pin where the product waits; these pin that it does, in a browser.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from camoufox_mcp.tools._page_line import TITLE_UNAVAILABLE
from camoufox_mcp.tools._settled_observation import KEPT_MOVING
from tests.helpers import (
    OBSERVATION_SNAPSHOT_MARK,
    OBSERVATION_TEXT_MARK,
    PROFILE,
    evaluate,
    extract_uid,
    tool_text,
)
from tests.waits import ANNOUNCED_TIMEOUT_S, until_announced

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from fastmcp import Client

    # Holds 1 result to its contract and says whether it describes the page led to.
    Check = Callable[[Client, str, str, str], Awaitable[bool]]

# Every test here repeats its action until the browser announces the navigation in time.
pytestmark = pytest.mark.timeout(ANNOUNCED_TIMEOUT_S)

INDEX_TITLE = "MCP Tool Test Pages"
# Text only 1 of the 2 pages carries: all the text mode has to tell them apart.
INDEX_ONLY = "Each page is designed to exercise"
CLICK_ONLY = "Double-click me"
# How much later than its change event the jump menu navigates: past the moment fill
# returns, well inside the evidence window the product waits for a request in.
JUMP_DELAY_MS = 50
# What a result carries in place of an observation when the tab could not be described:
# it moved under both reads, or the read lost its document to the navigation. The
# product bounds its wait for a commit, so a slow enough browser gets either one.
NOT_DESCRIBED = (KEPT_MOVING, "\n\n[observation failed: ")


def _observed_tree(result: str) -> str:
    """The snapshot block an observed action appended, header included."""
    assert OBSERVATION_SNAPSHOT_MARK in result, result
    return result.split(OBSERVATION_SNAPSHOT_MARK, 1)[1]


async def _centre_of(client: Client, selector: str) -> tuple[float, float]:
    """Viewport centre of the first match, for the tool that takes raw coordinates."""
    raw = await evaluate(
        client,
        PROFILE,
        "(() => { const r = document.querySelector("
        f"{selector!r}"
        ").getBoundingClientRect();"
        " return Math.round(r.left + r.width / 2) + ',' + Math.round(r.top + r.height / 2); })()",
    )
    x, y = raw.strip().strip('"').split(",")
    return float(x), float(y)


def _page_lines(result: str) -> list[str]:
    return [line for line in result.splitlines() if line.startswith("[page] ")]


def _url_named(page_line: str) -> str:
    return page_line.rsplit(" | ", 1)[1]


def _lines_naming(index: str) -> tuple[str, str]:
    """The page line for the index, and the one a title read out of its budget gives."""
    return f"[page] {INDEX_TITLE} | {index}", f"[page] {TITLE_UNAVAILABLE} | {index}"


def _first_label(tree: str) -> str:
    """The text of the first named element in a rendered tree, whatever page it is."""
    for line in tree.splitlines():
        stripped = line.strip()
        if not stripped.startswith("[") or "]" not in stripped:
            continue
        head, _, text = stripped.partition("] ")
        if " e" in head and text.strip():
            return text.split("(")[0].strip()
    raise AssertionError(f"no named element in the observation:\n{tree}")


async def _tree_is_of_1_page(client: Client, result: str, here: str, there: str) -> bool:
    """Hold a snapshot observation to its contract; say whether it is of ``there``.

    Exactly 1 page line, the tree's own header: a second one is the defect, a tree of
    the page being left under a line naming the page it led to. A tree of ``there``
    must also be live, so a uid taken from it still resolves.
    """
    if OBSERVATION_SNAPSHOT_MARK not in result:
        # No tree, so nothing to contradict: the result has to say so.
        assert any(note in result for note in NOT_DESCRIBED), result
        return False
    lines = _page_lines(result)
    assert len(lines) == 1, f"the result names {len(lines)} pages: it contradicts itself\n{result}"
    tree = _observed_tree(result)
    assert tree.strip().splitlines()[0] == lines[0], result
    if _url_named(lines[0]) == here:
        return False
    assert _url_named(lines[0]) == there, result
    # Named and empty is a document read before it was ready, which the wait forbids.
    uid = extract_uid(tree, _first_label(tree))
    read = tool_text(
        await client.call_tool("get_element", {"profile": PROFILE, "uid": uid, "prop": "text"})
    )
    assert not read.startswith(("Error:", "Timeout:")), (
        f"uid {uid} came from the observation and no longer resolves, so the tree "
        f"belongs to a document that is gone: {read}"
    )
    return True


async def _text_is_of_1_page(client: Client, result: str, here: str, there: str) -> bool:
    """Hold a text observation to its contract; say whether it is the whole of ``there``.

    The text carries no header of its own, so only its content betrays it: under a
    line naming ``there``, it holds nothing of the page left. With no line at all the
    result names no page, and there is nothing for the text to contradict.
    """
    if OBSERVATION_TEXT_MARK not in result:
        assert any(note in result for note in NOT_DESCRIBED), result
        return False
    lines = _page_lines(result)
    body = result.split(OBSERVATION_TEXT_MARK, 1)[1]
    if not lines:
        return False
    assert lines == [result.splitlines()[-1]], result
    assert lines[0] in _lines_naming(there), result
    assert CLICK_ONLY not in body, result
    return INDEX_ONLY in body


async def _observed_there(
    client: Client, here: str, there: str, act: Callable[[], Awaitable[str]], check: Check
) -> str:
    """Repeat an action on ``here`` until its observation is of ``there``, the page it led to.

    Each result is held to ``check`` whatever it describes; the one returned is the
    first that describes ``there``.
    """
    return await until_announced(
        client, here, there, act, lambda result: check(client, result, here, there)
    )


async def test_observed_click_that_navigates_describes_the_live_page(
    client: Client, flask_server: str
) -> None:
    """The tree must be the one the click led to, named by 1 page line."""
    here, there = f"{flask_server}/click", f"{flask_server}/"

    async def click() -> str:
        return tool_text(
            await client.call_tool(
                "click", {"profile": PROFILE, "selector": ".nav a", "observe": "snapshot"}
            )
        )

    result = await _observed_there(client, here, there, click, _tree_is_of_1_page)

    assert result.startswith("Clicked <a>"), result
    assert f"[page] {INDEX_TITLE} | {there}" in result, result
    assert here not in result, result


async def test_observed_click_at_that_navigates_describes_the_live_page(
    client: Client, flask_server: str
) -> None:
    """click_at pays the same confirmation window, so it owes the same coherence.

    The snapshot first is what an agent really does, and it is load bearing here: it
    creates the element store in the document that is about to die, which is the
    state in which the observation used to read the departed document.
    """
    here, there = f"{flask_server}/click", f"{flask_server}/"

    async def click_at() -> str:
        await client.call_tool("snapshot", {"profile": PROFILE})
        x, y = await _centre_of(client, ".nav a")
        return tool_text(
            await client.call_tool(
                "click_at", {"profile": PROFILE, "x": x, "y": y, "observe": "snapshot"}
            )
        )

    result = await _observed_there(client, here, there, click_at, _tree_is_of_1_page)

    assert result.startswith("Clicked at"), result
    assert f"[page] {INDEX_TITLE} | {there}" in result, result
    assert here not in result, result


async def test_observed_fill_that_navigates_describes_the_live_page(
    client: Client, flask_server: str
) -> None:
    """A select whose change handler navigates: the jump menu plenty of sites ship.

    The handler navigates on a later task, as a jump menu that first records the
    choice does. Navigating inside the handler let the browser commit before fill
    returned on an idle machine: an attempt then needed no wait to show the new page,
    and a product that never waited passed this test.
    """
    here, there = f"{flask_server}/fill", f"{flask_server}/"

    async def pick() -> str:
        await evaluate(
            client,
            PROFILE,
            "document.getElementById('select-input').addEventListener('change', () => {"
            f" setTimeout(() => {{ window.location.href = '/'; }}, {JUMP_DELAY_MS}); }})"
            " || 'armed'",
        )
        return tool_text(
            await client.call_tool(
                "fill",
                {
                    "profile": PROFILE,
                    "selector": "#select-input",
                    "value": "banana",
                    "observe": "snapshot",
                },
            )
        )

    result = await _observed_there(client, here, there, pick, _tree_is_of_1_page)

    assert f"[page] {INDEX_TITLE} | {there}" in result, result


async def test_observed_text_of_a_navigating_click_is_the_new_page(
    client: Client, flask_server: str
) -> None:
    """The text mode carries no header of its own, so only its content betrays it."""
    here, there = f"{flask_server}/click", f"{flask_server}/"

    async def click() -> str:
        return tool_text(
            await client.call_tool(
                "click", {"profile": PROFILE, "selector": ".nav a", "observe": "text"}
            )
        )

    result = await _observed_there(client, here, there, click, _text_is_of_1_page)

    assert result.count("[page] ") == 1, result
    assert result.splitlines()[-1] in _lines_naming(there), result
    body = result.split(OBSERVATION_TEXT_MARK, 1)[1]
    assert INDEX_ONLY in body, result
    assert CLICK_ONLY not in body, result
