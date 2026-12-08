"""The page-visible artifacts this server cannot prevent, pinned on purpose.

:mod:`tests.test_no_markers` claims our own footprint is empty. That claim has a
driver-level boundary, and this module measures where it sits instead of assuming it.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from tests.helpers import PROFILE, evaluate, open_page
from tests.probes import probe_server
from tests.realm_probes import (
    ARM_BRANDED_COUNTER_JS,
    SELFTEST_EVENT,
    branded_checks_after_a_swap,
    page_runs,
    page_tally_after_the_leak_window,
    swap_until_answered,
    swap_until_branded,
)

if TYPE_CHECKING:
    from fastmcp import Client, FastMCP

SRC = Path(__file__).resolve().parent.parent / "src" / "camoufox_mcp"
FILE_CHOOSER_EVENT = "filechooser"
# The driver's other doors onto the chooser, method names with no string literal to key
# on: each one subscribes to the event for the duration of its context.
FILE_CHOOSER_METHODS = frozenset({"expect_file_chooser", "wait_for_file_chooser"})
# What a tool may reach through ``Page.raw`` (CLAUDE.md, "Nothing we do is written to
# the page"): the input devices, the capture, and the two navigation waits.
RAW_ALLOWED = frozenset({"mouse", "keyboard", "screenshot", "goto", "wait_for_load_state"})
# Driver calls that resolve an element through a handle (CLAUDE.md, "Banned repo-wide"),
# plus the ElementHandle-only actions. ``get_by_*`` is matched by prefix in the test.
ELEMENT_HANDLE_CALLS = frozenset(
    {
        "locator",
        "frame_locator",
        "query_selector",
        "query_selector_all",
        "eval_on_selector",
        "eval_on_selector_all",
        "wait_for_selector",
        "wait_for_function",
        "as_element",
        "bounding_box",
        "content_frame",
        "owner_frame",
        "scroll_into_view_if_needed",
        "select_text",
        "set_checked",
        "set_input_files",
        "wait_for_element_state",
        "dispatch_event",
        "select_option",
        "input_value",
        "inner_html",
        "inner_text",
        "text_content",
        "get_attribute",
    }
)
EVALUATE_HANDLE_MODULES = frozenset({"dom/registry.py", "sessions/page.py"})


def _modules() -> list[tuple[Path, ast.Module]]:
    return [
        (path, ast.parse(path.read_text(encoding="utf-8"))) for path in sorted(SRC.rglob("*.py"))
    ]


def _attribute_hits(accept: object) -> list[str]:
    """Every ``x.attr`` under src that ``accept`` takes, as ``file:line``."""
    return [
        f"{path.relative_to(SRC)}:{node.lineno}"
        for path, module in _modules()
        for node in ast.walk(module)
        if isinstance(node, ast.Attribute) and accept(node)
    ]


@pytest.fixture
def mcp_server(data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> FastMCP:
    return probe_server(monkeypatch, data_dir)


async def test_a_page_logged_node_leaves_the_page_one_branded_event(
    client: Client, flask_server: str
) -> None:
    """A page that logs a DOM node gets the driver's injected script, 1 event of it.

    When page code logs a node, the Firefox driver builds an element handle for that
    argument inside its own console handler (coreBundle.js:43472 ``_onConsole`` -> :42843
    ``createHandle3`` -> :16039 the ``ElementHandle`` constructor), and the constructor
    evaluates the driver's injected script, which adds its branded listener set to
    window and builds a ``MutationObserver``. The handles are built while calling
    ``addConsoleMessage``, which only afterwards checks whether anyone subscribed, so
    dropping this server's console capture changes nothing, and there is no supported
    client-side switch for it.

    Up to the 152 build that script ran in the page's own realm, where a page hooking
    ``addEventListener`` read the whole set: 13 listeners and 1 observer. On the 159
    build the driver evaluates in an isolated world (juggler ``FrameTree.js``
    ``_createIsolatedContext``), and this pins both halves of what that changed, as the
    page itself tallies them:

    * the page's own hooks see none of the script: no listener, no observer;
    * the script is still built on the same trigger, and it still writes to the page.
      Its listeners sit on the real window, and it answers a new root element by
      dispatching its branded event there (``_setupGlobalListenersRemovalDetection``),
      which any listener the page registered receives. So a page still detects the
      driver in 3 lines: log a node, swap the root, listen.

    Each half has its control on the same page: the page first feeds every instrument
    itself, a logged string builds nothing, and a root swap before the node is logged
    dispatches nothing. The script is built some time after the log, with nothing on the
    page to wait for, so the swap is repeated until it is answered: exactly 1 event
    then says both that the script exists and that 1 swap gets 1 event.

    If the page-realm half ever fails, isolation regressed. If no swap is answered, the
    branded event stopped reaching the page: that is the signal to tighten the invariant
    in CLAUDE.md and the wording in docs/anti-bot.md.
    """
    await open_page(client, f"{flask_server}/realm-probe")
    baseline = await page_runs(client, "selftest", 1)
    assert baseline["listeners"] == [SELFTEST_EVENT], baseline
    assert (baseline["mo"], baseline["checks"]) == (1, 1), baseline

    await page_runs(client, "string", 2)
    await page_runs(client, "swap", 3)
    page = await page_tally_after_the_leak_window(client)
    assert page["swaps"] == 1, page
    assert page["checks"] == 1, f"a root swap alone dispatched the branded event: {page}"
    assert (page["listeners"], page["mo"]) == ([SELFTEST_EVENT], 1), page

    await page_runs(client, "node", 4)
    answered = await swap_until_answered(client, first_step=5, checks=2)
    assert answered["checks"] == 2, (
        "the page no longer receives the driver's branded event after logging a node "
        f"and swapping its root: tighten the invariant and the docs. Got {answered}"
    )
    page = await page_tally_after_the_leak_window(client)
    assert page["checks"] == 2, f"1 root swap was answered by more than 1 event: {page}"
    assert (page["listeners"], page["mo"]) == ([SELFTEST_EVENT], 1), (
        f"the driver's injected script is visible from the page's realm again: {page}"
    )


async def test_a_screenshot_leaves_the_page_one_branded_event(
    client: Client, flask_server: str
) -> None:
    """A screenshot builds the driver's injected script too, on a page that logs nothing.

    Before it captures, the driver reads the viewport size, the scroll offset or the full
    page's size through ``waitForFunctionValueInUtility``, which instantiates the injected
    script in its utility world before it evaluates anything (coreBundle.js
    ``_originalViewportSize``, ``_fullPageSize``, and the Firefox ``takeScreenshot`` ->
    ``waitForFunctionExpression`` -> ``injectedScript()``). Measured on 159.0-beta.43:
    before the capture a root swap is unanswered, after it the page receives the branded
    event. Every capture path makes 1 of those reads and none can be turned off through
    the API, so it is pinned here rather than refused: the day a swap after a screenshot
    goes unanswered, docs/anti-bot.md can tighten.
    """
    await open_page(client, f"{flask_server}/probe")
    assert await evaluate(client, PROFILE, ARM_BRANDED_COUNTER_JS) == "1"
    assert await branded_checks_after_a_swap(client) == 0, "a swap was answered before any capture"

    await client.call_tool("screenshot", {"profile": PROFILE})

    assert await swap_until_branded(client, checks=1) == 1, (
        "a root swap after a screenshot is no longer answered: tighten docs/anti-bot.md"
    )


def test_nothing_under_src_subscribes_to_the_file_chooser() -> None:
    """The one driver event this server refuses on purpose, kept refused by reading the source.

    A ``filechooser`` subscription makes the driver build an element handle for the
    input behind the dialog, and that constructor instantiates the injected script: the
    same footprint the test above pins for a logged node, branded event included, paid
    on every chooser a site opens. The decision is recorded in docs/decisions.md;
    this walks every module's AST for the event name so a listener cannot come back
    under any spelling of ``page.on(...)``, and a comment naming the event is not a hit.
    """
    hits = [
        f"{path.relative_to(SRC)}:{node.lineno}"
        for path, module in _modules()
        for node in ast.walk(module)
        if isinstance(node, ast.Constant) and node.value == FILE_CHOOSER_EVENT
    ]
    assert hits == [], f"a filechooser subscription is back: {hits}"
    methods = _attribute_hits(lambda node: node.attr in FILE_CHOOSER_METHODS)
    assert methods == [], f"a filechooser wait is back: {methods}"


def test_page_raw_reaches_only_the_allowed_driver_surface() -> None:
    """``Page.raw`` is the one door onto the driver, and this pins what goes through it.

    The test above keys on the event's name; a ``page.raw.expect_file_chooser()`` names
    no event, and neither does any other driver method that addresses an element or
    writes to the page. So every ``<x>.raw.<attr>`` under src is read from the AST and
    ``attr`` must be one of the five the invariant lists; a new need is a change to the
    allowlist here and in CLAUDE.md, never a quiet sixth.
    """
    hits = _attribute_hits(
        lambda node: (
            isinstance(node.value, ast.Attribute)
            and node.value.attr == "raw"
            and node.attr not in RAW_ALLOWED
        )
    )
    assert hits == [], f"page.raw reaches outside {sorted(RAW_ALLOWED)}: {hits}"
    used = _attribute_hits(
        lambda node: (
            isinstance(node.value, ast.Attribute)
            and node.value.attr == "raw"
            and node.attr in RAW_ALLOWED
        )
    )
    assert used, "no page.raw access found under src: the walk is not seeing the code"


def test_nothing_under_src_reaches_an_element_handle_api() -> None:
    """The banned driver calls, refused by name wherever they are reached from.

    Each of these builds or acts through an element handle, whose construction
    instantiates the driver's injected script: on 159 that script lives in the driver's
    isolated world, so the page's hooks never see it and only the branded event of a
    root swap gives it away (:mod:`tests.test_no_markers`). The rule is CLAUDE.md's
    "Banned repo-wide" list, read from every module's AST so it holds on the wrapped
    Playwright page too, not only behind ``Page.raw``. ``evaluate_handle`` is the
    exception that builds the element store, and it is pinned to the 2 modules that do
    that: the registry, and the ``Page`` method the registry calls it through.
    """
    hits = _attribute_hits(
        lambda node: node.attr in ELEMENT_HANDLE_CALLS or node.attr.startswith("get_by_")
    )
    assert hits == [], f"an element-handle call is under src: {hits}"
    handle_sites = {hit.split(":")[0] for hit in _attribute_hits(_is_evaluate_handle)}
    assert handle_sites == EVALUATE_HANDLE_MODULES, handle_sites


def _is_evaluate_handle(node: ast.Attribute) -> bool:
    return node.attr == "evaluate_handle"
