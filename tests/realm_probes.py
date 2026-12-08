"""What a site sees of the driver, tallied by the page itself.

:mod:`tests.probes` arms its instruments through ``evaluate``, after the load, which is
the right way to watch what THIS server writes to a page that has no script. It is not
how a site watches: a site's own script runs first, in the page's realm, and that is
where ``/realm-probe`` keeps its tally. The page publishes it in a DOM attribute and the
tests read it back from there, so nothing a test evaluates takes part in the count.

The driver's own world is deliberately not instrumented. From the 159 build the driver
evaluates in a world no script of a caller's reaches (``evaluate`` runs a caller's
script in the page's), so its side is read by its 1 effect on the page: the branded
event below, which a root swap provokes once the injected script exists and never
before.

The page is driven by fragment changes, a same-document navigation the page answers
with ``hashchange``: no click is involved, so nothing under test moves the pointer.
"""

from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING

from tests.helpers import PROFILE, evaluate
from tests.probes import LEAK_WINDOW_S, PROBE_DEADLINE_S, PROBE_INTERVAL_S
from tests.waits import poll_until

if TYPE_CHECKING:
    from collections.abc import Callable

    from fastmcp import Client

# The event the driver's injected script dispatches on window to find out whether its
# listeners survived a new root element. It is the script's one write to the page.
BRANDED_EVENT = "__playwright_global_listeners_check__"
# What the page's ``selftest`` command adds to its own tally (see realm_probe.html).
SELFTEST_EVENT = "realm-probe-selftest"

READ_PAGE_TALLY_JS = "JSON.parse(document.documentElement.getAttribute('data-realm-probe'))"


async def page_tally(client: Client) -> dict:
    return json.loads(await evaluate(client, PROFILE, READ_PAGE_TALLY_JS))


async def page_tally_after_the_leak_window(client: Client) -> dict:
    """The page's tally, read once the detection window has fully elapsed.

    For the claims that nothing arrived, which have no appearance to wait for: see
    ``LEAK_WINDOW_S`` in :mod:`tests.probes` for why that is a window and not a nap.
    """
    await asyncio.sleep(LEAK_WINDOW_S)
    return await page_tally(client)


async def page_runs(client: Client, command: str, step: int) -> dict:
    """Make the page run ``command`` in its own realm; return its tally once it has.

    ``step`` only makes the fragment new, so a command can run twice. The page appends
    the command's name to ``ran`` after running it, which is the appearance waited for,
    and the assertion here is the verdict if it never comes.
    """
    await evaluate(client, PROFILE, f"location.hash = '{command}-{step}'")
    tally = await tally_when(lambda: page_tally(client), lambda t: len(t["ran"]) == step)
    assert tally["ran"][-1:] == [command] and len(tally["ran"]) == step, (
        f"the page never ran '{command}' as its command {step}: {tally['ran']}"
    )
    return tally


async def tally_when(read: Callable, accept: Callable[[dict], bool]) -> dict:
    """Re-read a tally until ``accept`` holds or the deadline runs out.

    Expiry is not an error: every caller asserts the effect it waited for on the value
    returned, so the assertion keeps its own message as the diagnostic.
    """
    tally, _ = await poll_until(read, accept, deadline=PROBE_DEADLINE_S, interval=PROBE_INTERVAL_S)
    return tally


async def swap_until_answered(client: Client, first_step: int, checks: int) -> dict:
    """Swap the root element until the page has counted ``checks`` branded events.

    The driver builds its injected script some time after the page logged a node, and
    nothing on the page says when: the script's only effect there is the event a swap
    provokes. So the swap is repeated, each one given the whole detection window to be
    answered, until one is or the deadline runs out. Every swap after the script exists
    is answered, so the first answer ends the loop and the tally is returned as it
    stands then; expiry is not an error, the caller's assertion is the verdict.
    """
    rounds = int(PROBE_DEADLINE_S / LEAK_WINDOW_S)
    tally = await page_tally(client)
    for step in range(first_step, first_step + rounds):
        await page_runs(client, "swap", step)
        tally, _ = await poll_until(
            lambda: page_tally(client),
            lambda t: t["checks"] >= checks,
            deadline=LEAK_WINDOW_S,
            interval=PROBE_INTERVAL_S,
        )
        if tally["checks"] >= checks:
            break
    return tally


# The same branded-event reading on a page that carries no script of its own, armed and
# driven through ``evaluate``, which runs a caller's script in the page's world: the
# world a site's listener lives in. For :mod:`tests.test_no_markers`, whose other probes
# watch the page's hooks and so cannot see an injected script built in the driver's
# isolated world (159): that script's 1 effect on the page is this event.
ARM_BRANDED_COUNTER_JS = (
    "(() => { window.brandedChecks = 0;"
    f" window.addEventListener('{BRANDED_EVENT}', () => {{ window.brandedChecks++; }});"
    " return 1; })()"
)
SWAP_ROOT_JS = (
    "(() => { const root = document.documentElement;"
    " document.removeChild(root); document.appendChild(root); return 1; })()"
)
# What builds the injected script on a page that logs: the driver's element handle for
# the logged node (see tests.test_driver_footprint).
LOG_NODE_JS = "(() => { console.log(document.body); return 1; })()"
_READ_BRANDED_JS = "window.brandedChecks"


async def branded_checks(client: Client) -> int:
    return int(await evaluate(client, PROFILE, _READ_BRANDED_JS))


async def branded_checks_after_a_swap(client: Client) -> int:
    """Swap the root once; return the page's count once the detection window has elapsed."""
    await evaluate(client, PROFILE, SWAP_ROOT_JS)
    await asyncio.sleep(LEAK_WINDOW_S)
    return await branded_checks(client)


async def swap_until_branded(client: Client, checks: int) -> int:
    """:func:`swap_until_answered` for the ``evaluate``-armed counter: swap until it holds
    ``checks`` events or the deadline runs out, and return the count as it stands."""
    count = await branded_checks(client)
    for _ in range(int(PROBE_DEADLINE_S / LEAK_WINDOW_S)):
        await evaluate(client, PROFILE, SWAP_ROOT_JS)
        count, _ = await poll_until(
            lambda: branded_checks(client),
            lambda c: c >= checks,
            deadline=LEAK_WINDOW_S,
            interval=PROBE_INTERVAL_S,
        )
        if count >= checks:
            break
    return count
