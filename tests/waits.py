"""Every wait in the suite, driven by a condition rather than by a duration.

A test depends on an appearance or on a fixed result, never on a nap. One primitive
polls a probe until an answer is accepted and takes a deadline only as a guardrail: a
slow runner then costs extra polls instead of producing a false green (the condition
was asserted before it could hold) or a false red (the machine was slower than a
hard-coded sleep).

Three kinds of observable, three entry points on top of that primitive:

* page-side conditions (a counter, a scroll position, a rendered node, a status text)
  go through the product's own ``wait_for(condition='predicate')``, which polls at 50 ms
  and reports the predicate's last value on expiry;
* monitor-side conditions (console messages, network entries) must poll the listing
  tool itself, because those buffers are fed by asynchronous protocol events that a
  page-side wait cannot observe;
* process-side conditions (a daemon that must be gone, an advert that must be
  unlinked) are synchronous, and use :func:`poll_until_sync`.

Two tool pollers, because expiry means two different things. ``poll_tool_until`` owns
the verdict and raises with the last output as its diagnostic; ``poll_tool_or_last``
hands the last output back so the caller's own assertion stays the verdict.
"""

from __future__ import annotations

import asyncio
import re
import time
from typing import TYPE_CHECKING, TypeVar

from tests.helpers import PROFILE, tool_text

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from fastmcp import Client

T = TypeVar("T")

# Generous on purpose: it bounds a hung tool, it does not encode how fast the runner is.
DEADLINE_S = 15.0
INTERVAL_S = 0.25
# For until_announced: how long an action is repeated until the browser announces its
# navigation in time, and how long 1 navigation back to the starting page may take. Each
# repeat costs a real navigation and a real action, so expiry means a product that no
# longer sees the navigation, not a slow runner: with 3 busy loops per core the browser
# was measured holding 1 request for 34.6 s, past navigate's own 30 s budget.
ANNOUNCED_DEADLINE_S = 150.0
LANDED_DEADLINE_S = 60.0
# How many attempts in a row until_announced may lose before it fails, by what the
# result has to show. The repeats must absorb a browser that announced the navigation
# late, and never find a product that stopped waiting the 1 lucky attempt it needs:
# with the waits removed, 290 attempts out of 290 lost. An observation waits up to
# 10 s for the commit, and its 4 tests won their first attempt 16 times in 16 with 3
# busy loops per core. The bare "[page]" line gives a commit 1.5 s, which a cold
# session on a loaded machine often misses: with 3 busy loops per core its test lost
# 21 attempts of 40 over 19 runs, 7 in a row once, and at most 2 in a row in 20 runs
# on an unloaded share of the machine.
OBSERVATION_LOST_ALLOWED = 5
PAGE_LINE_LOST_ALLOWED = 15
# The limit of a test built on until_announced, in place of the suite's 180 s: the
# repeats, then the navigation and the action the last of them may still be in.
ANNOUNCED_TIMEOUT_S = 300

# "[3] GET 200 fetch http://127.0.0.1:5610/api/data"
_ENTRY = re.compile(
    r"^\[(?P<reqid>\d+)\] (?P<method>\S+) (?P<status>\S+) (?P<type>\S+) (?P<url>\S+)$"
)


async def poll_until(
    probe: Callable[[], Awaitable[T]],
    accept: Callable[[T], bool],
    *,
    deadline: float = DEADLINE_S,
    interval: float = INTERVAL_S,
) -> tuple[T, bool]:
    """Call ``probe`` until ``accept`` takes its answer; return that answer and whether
    it was accepted.

    The condition is the test and the deadline is only the guardrail, so expiry is
    reported rather than raised on: a caller that owns the verdict raises on the
    ``False``, and a caller whose own assertion is the verdict simply uses the value.
    """
    end = time.monotonic() + deadline
    while True:
        answer = await probe()
        if accept(answer):
            return answer, True
        if time.monotonic() >= end:
            return answer, False
        await asyncio.sleep(interval)


def poll_until_sync(
    condition: Callable[[], bool], *, deadline: float, interval: float = 0.1
) -> bool:
    """Synchronous :func:`poll_until`, for process-side conditions off the event loop."""
    end = time.monotonic() + deadline
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(interval)
    return condition()


async def poll_tool_until(
    client: Client,
    name: str,
    args: dict[str, object],
    accept: Callable[[str], bool],
    *,
    describe: str,
    deadline: float = DEADLINE_S,
    interval: float = INTERVAL_S,
) -> str:
    """Call ``name`` until ``accept`` takes its output, then return that output.

    On expiry the last output is part of the failure, because it is the diagnostic a
    blind sleep destroys.
    """
    text, accepted = await poll_until(
        lambda: _call(client, name, args), accept, deadline=deadline, interval=interval
    )
    if not accepted:
        msg = f"{describe} within {deadline:g}s. Last {name} output:\n{text}"
        raise AssertionError(msg)
    return text


async def poll_tool_or_last(
    client: Client,
    name: str,
    args: dict[str, object],
    accept: Callable[[str], bool],
    *,
    deadline: float = DEADLINE_S,
    interval: float = INTERVAL_S,
) -> str:
    """Call ``name`` until ``accept`` takes its output, then return that output.

    On expiry the last text is returned rather than raised on, so the caller's own
    assertion is what fails, with the full tool output as its message.
    """
    text, _ = await poll_until(
        lambda: _call(client, name, args), accept, deadline=deadline, interval=interval
    )
    return text


async def poll_tool_text(
    client: Client,
    name: str,
    args: dict[str, object],
    needle: str,
    *,
    deadline: float = DEADLINE_S,
) -> str:
    """Call a tool until ``needle`` appears in its text, then return that text."""
    return await poll_tool_or_last(
        client, name, args, lambda text: needle in text, deadline=deadline
    )


async def wait_predicate(
    client: Client, profile: str, expression: str, *, timeout_ms: int = 15000
) -> None:
    """Wait for a page predicate through the product's own ``wait_for`` tool.

    The success string is asserted here, so an expiry fails the calling test with
    ``wait_for``'s own diagnostic (the predicate's last value), which is exactly what a
    fixed sleep destroys.
    """
    result = tool_text(
        await client.call_tool(
            "wait_for",
            {
                "profile": profile,
                "condition": "predicate",
                "expression": expression,
                "timeout": timeout_ms,
            },
        )
    )
    assert result == "Condition met: predicate", result


async def open_until_landed(client: Client, url: str) -> None:
    """Navigate the test profile's tab to ``url`` until a navigation lands there.

    For a scenario that starts over from a page: a navigate that ran out of its budget
    left the click that followed on a page that was not there yet.
    """

    def landed(text: str) -> bool:
        first = text.partition("\n")[0]
        return first.startswith("Navigated to: ") and first.endswith(f"({url})")

    await poll_tool_until(
        client,
        "navigate",
        {"url": url, "profile": PROFILE},
        landed,
        describe=f"no navigation landed on {url}",
        deadline=LANDED_DEADLINE_S,
    )


async def until_announced(
    client: Client,
    here: str,
    there: str,
    act: Callable[[], Awaitable[str]],
    shows_it: Callable[[str], Awaitable[bool]],
    *,
    lost_allowed: int = OBSERVATION_LOST_ALLOWED,
) -> str:
    """Repeat an action navigating from ``here`` to ``there`` until its result shows it.

    Whether the result of an action shows the navigation it started is a race the
    product bounds and does not promise to win (``docs/decisions.md``, "No wait for a
    navigation the browser has not announced"). So a test about that result repeats the
    action until the browser announces the navigation in time, and ``shows_it`` holds
    every result, the lost ones included, to what is true at any speed: it asserts
    that, and says whether this result is the one waited for.

    An attempt that lost the race has a navigation in flight. It is given the usual
    guardrail to land, so the next attempt seldom starts on a tab about to be moved
    under it, and it is not asserted on: how late a browser announces a request is
    what no test here may depend on. Starting over replaces it either way.

    More than ``lost_allowed`` lost attempts in a row fail the test: the repeats absorb
    a browser that announced late, not a product that stopped waiting.

    A test built on this takes ``pytest.mark.timeout(ANNOUNCED_TIMEOUT_S)``.
    """

    lost = 0

    async def attempt() -> tuple[str, bool]:
        nonlocal lost
        await open_until_landed(client, here)
        result = await act()
        shown = await shows_it(result)
        if not shown:
            lost += 1
            assert lost <= lost_allowed, (
                f"{lost} attempts in a row did not show the navigation to {there}, more "
                f"than a product that waits for it was ever measured losing. The last "
                f"result:\n{result}"
            )
            await poll_tool_or_last(
                client,
                "snapshot",
                {"profile": PROFILE},
                lambda text: text.partition("\n")[0].endswith(f" | {there}"),
            )
        return result, shown

    (result, shown), _ = await poll_until(
        attempt, lambda outcome: outcome[1], deadline=ANNOUNCED_DEADLINE_S
    )
    assert shown, f"no attempt showed the navigation to {there}. The last result:\n{result}"
    return result


def completed_entry(listing: str, url_fragment: str) -> str | None:
    """The listing line whose URL contains ``url_fragment`` and already has a status.

    ``None`` while the request is absent or still "pending", which is the condition a
    test asserting on a status code has to wait for.
    """
    for line in listing.splitlines():
        match = _ENTRY.match(line.strip())
        if match and url_fragment in match["url"] and match["status"] != "pending":
            return line
    return None


def reqid_for(listing: str, url_fragment: str) -> int:
    """The reqid of the completed request whose URL contains ``url_fragment``.

    Aiming detail assertions at "the first bracketed id in the listing" pointed them at
    whatever request happened to land first on the tab (a favicon probe, an asset added
    to the page later), which silently retargets the whole test.
    """
    line = completed_entry(listing, url_fragment)
    if line is None:
        msg = f"no completed request matching {url_fragment!r} in listing:\n{listing}"
        raise AssertionError(msg)
    match = _ENTRY.match(line.strip())
    assert match is not None
    return int(match["reqid"])


async def _call(client: Client, name: str, args: dict[str, object]) -> str:
    return tool_text(await client.call_tool(name, args))
