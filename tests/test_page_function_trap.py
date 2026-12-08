"""A page accessor on ``window.Function`` sees nothing of ours, and stops nothing of ours.

The element store's boot table once read the page's own ``Function`` through the Xray
waiver on every boot, so a getter defined there counted the first read, click or fill
of every document (a page read it never made, a 3-line detector of this server), and a
getter that threw took the whole store down: every uid and selector tool failed on that
page. The page's ``Function`` is now read only by ``evaluate`` with uids, the 1 call
that compiles a caller's function in the page's world, which is what both pages below
check, through the public tools, on real Camoufox and Flask.
"""

from __future__ import annotations

import urllib.parse
from typing import TYPE_CHECKING

from tests.evaluate_helpers import evaluate_uids
from tests.helpers import PROFILE, evaluate, extract_uid, open_and_snapshot, tool_text

if TYPE_CHECKING:
    from fastmcp import Client

_BODY = "<button id=b>Hi</button><input id=f aria-label=Field>"
_READS_ATTRIBUTE = "data-function-reads"
_READ_COUNT_JS = f"document.documentElement.getAttribute('{_READS_ATTRIBUTE}')"

# The page counts every read of its global `Function` in a DOM attribute, so the tally
# is the page's own and nothing a test evaluates takes part in it.
_COUNTING_PAGE = f"""<!DOCTYPE html><html><body>{_BODY}<script>
const real = Function;
const root = document.documentElement;
root.setAttribute('{_READS_ATTRIBUTE}', '0');
Object.defineProperty(window, 'Function', {{configurable: true, get() {{
  root.setAttribute('{_READS_ATTRIBUTE}',
    String(Number(root.getAttribute('{_READS_ATTRIBUTE}')) + 1));
  return real;
}}}});
</script></body></html>"""

_THROWING_PAGE = f"""<!DOCTYPE html><html><body>{_BODY}<script>
Object.defineProperty(window, 'Function', {{configurable: true,
  get() {{ throw new Error('function trap'); }}}});
</script></body></html>"""


def _page_url(html: str) -> str:
    return "data:text/html," + urllib.parse.quote(html)


async def _drive_every_store_path(client: Client) -> str:
    """Snapshot, click, fill and find on the open page; return the snapshot."""
    snapshot = await open_and_snapshot(client, _page_url(_COUNTING_PAGE))
    outcomes = [
        tool_text(await client.call_tool("click", {"profile": PROFILE, "selector": "#b"})),
        tool_text(
            await client.call_tool(
                "fill", {"profile": PROFILE, "uid": extract_uid(snapshot, "Field"), "value": "x"}
            )
        ),
        tool_text(await client.call_tool("find", {"profile": PROFILE, "text": "Hi"})),
    ]
    for outcome in outcomes:
        assert not outcome.startswith(("Error", "Timeout")), outcome
    return snapshot


async def test_the_store_never_reads_the_pages_function(client: Client) -> None:
    """Every store path leaves the page's count at 0; only ``evaluate`` with uids reads it.

    The last step is the control: the counter does fire, and on the 1 call that opts
    into the page's world, so a 0 above is a measurement and not a getter never wired.
    """
    snapshot = await _drive_every_store_path(client)

    assert await evaluate(client, PROFILE, _READ_COUNT_JS) == '"0"'

    read = await evaluate_uids(client, "(el) => el.id", [extract_uid(snapshot, "Hi")])
    assert read == '"b"', read
    assert await evaluate(client, PROFILE, _READ_COUNT_JS) == '"1"'


async def test_a_throwing_function_getter_breaks_only_evaluate_with_uids(
    client: Client,
) -> None:
    """Snapshot, click, fill and find all work; ``evaluate`` with uids names the trap."""
    snapshot = await open_and_snapshot(client, _page_url(_THROWING_PAGE))
    button = extract_uid(snapshot, "Hi")
    field = extract_uid(snapshot, "Field")

    clicked = tool_text(await client.call_tool("click", {"profile": PROFILE, "selector": "#b"}))
    filled = tool_text(
        await client.call_tool("fill", {"profile": PROFILE, "uid": field, "value": "x"})
    )
    found = tool_text(await client.call_tool("find", {"profile": PROFILE, "text": "Hi"}))
    for outcome in (clicked, filled, found):
        assert not outcome.startswith(("Error", "Timeout")), outcome
    assert await evaluate(client, PROFILE, "document.getElementById('f').value") == '"x"'

    refused = await evaluate_uids(client, "(el) => el.id", [button])
    assert refused.startswith("Error: "), refused
    assert "the page's own Function could not be read: function trap" in refused, refused
