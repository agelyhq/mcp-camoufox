"""The world a caller's script runs in: the page's own, whichever one the driver has.

From the 159 build Camoufox gives the driver a JavaScript world of its own, a sandbox
over the page's window. That is where everything of ours runs, and it is the wrong
place for a script a caller wrote: the page's variables are not there, without an
error to say so. ``evaluate``, with or without uids, and both ``wait_for`` expressions
are therefore run in the page's world, and what this module pins is that they behave
there as they did when the driver had no world of its own. Real Camoufox and Flask.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from tests.evaluate_helpers import evaluate_uids, uids_for_labels
from tests.helpers import (
    PROFILE,
    evaluate,
    extract_uid,
    open_and_snapshot,
    tool_text,
)
from tests.server_policy import OWN_EVAL_ATTRIBUTE, OWN_FUNCTION_ATTRIBUTE

if TYPE_CHECKING:
    from fastmcp import Client

# What zone.js does on every Angular site, reduced to its effect: ``then`` on a native
# promise answers a thenable that is not one, and so does that thenable's own ``then``.
_REPLACE_THEN_JS = (
    "(() => { const native = Promise.prototype.then;"
    " const wrap = (p) => ({ then: (a, b) => wrap(native.call(p, a, b)) });"
    " Promise.prototype.then = function (a, b) { return wrap(native.call(this, a, b)); };"
    " return 'replaced'; })()"
)


async def test_a_callers_script_reads_the_pages_own_variables(
    client: Client, flask_server: str
) -> None:
    """Both forms of ``evaluate`` and both ``wait_for`` expressions see what the page's
    own script declared.

    In the driver's world a global the page defined reads ``undefined`` without an
    error, its top-level ``const`` is a ReferenceError, and a predicate on either never
    turns truthy. A script opening with ``function`` is the form the driver
    parenthesises by its first word, and the 2 forms share the page's state.
    """
    button = extract_uid(await open_and_snapshot(client, f"{flask_server}/evaluate"), "Increment")

    config = await evaluate(client, PROFILE, "window.testConfig")
    lexical = await evaluate(client, PROFILE, "pageScopeOnly")
    declared_first = await evaluate(client, PROFILE, "const n = testConfig.features.length; n")
    bare_function = await evaluate(client, PROFILE, "function () { return testConfig.version; }")
    with_uid = await evaluate_uids(
        client,
        "(el) => { window._counter += 5; return pageScopeOnly + ' | ' + el.textContent.trim(); }",
        [button],
    )
    waited = tool_text(
        await client.call_tool(
            "wait_for",
            {
                "profile": PROFILE,
                "condition": "predicate",
                "expression": "window._counter === 5",
                "return_expression": "pageScopeOnly",
                "timeout": 5000,
            },
        )
    )

    assert json.loads(config)["appName"] == "MCP Test Server", config
    assert json.loads(lexical) == "declared by the page", lexical
    assert declared_first == "4", declared_first
    assert json.loads(bare_function) == "1.0.0", bare_function
    assert json.loads(with_uid) == "declared by the page | Increment", with_uid
    assert waited == 'Condition met: predicate => "declared by the page"', waited


async def test_a_promise_is_awaited_where_the_page_replaced_then(
    client: Client, flask_server: str
) -> None:
    """A script's promise settles into its value whatever the page did to ``then``.

    The browser's own route into the page's world waits only for a native promise and
    reaches it through the value's ``then``: measured on 159.0-beta.43 with this
    replacement, the async form came back as the serialized thenable and the rejection
    as no error at all. With uids the promise is the page's and it is awaited from the
    driver's world, which has to adopt a thenable it did not make.
    """
    button = extract_uid(await open_and_snapshot(client, f"{flask_server}/evaluate"), "Increment")
    replaced = await evaluate(client, PROFILE, _REPLACE_THEN_JS)

    resolved = await evaluate(client, PROFILE, "(async () => testConfig.appName)()")
    chained = await evaluate(client, PROFILE, "Promise.resolve(41).then((n) => n + 1)")
    rejected = await evaluate(client, PROFILE, "Promise.reject(new Error('refused by the page'))")
    resolved_uid = await evaluate_uids(client, "async (el) => el.textContent.trim()", [button])
    chained_uid = await evaluate_uids(
        client, "(el) => Promise.resolve(el.tagName).then((tag) => tag + '!')", [button]
    )
    rejected_uid = await evaluate_uids(
        client, "async (el) => { throw new Error('refused for ' + el.tagName); }", [button]
    )

    assert replaced == '"replaced"', replaced
    assert resolved == '"MCP Test Server"', resolved
    assert chained == "42", chained
    assert rejected.startswith("Error:"), rejected
    assert "refused by the page" in rejected, rejected
    assert resolved_uid == '"Increment"', resolved_uid
    assert chained_uid == '"BUTTON!"', chained_uid
    assert rejected_uid == "Error: ValueError: script threw: refused for BUTTON", rejected_uid


async def test_a_dom_object_a_uids_script_returns_is_named_where_it_sits(
    client: Client, flask_server: str
) -> None:
    """Both forms of ``evaluate`` refuse a DOM object alike, nested or not.

    With uids the caller's function runs in the page's world while the driver serializes
    its result in its own, where an object of the page's passes no ``instanceof``:
    measured on 159.0-beta.43, a returned node came back as ``{}``, the window as a
    circular structure and the document as a dump of itself.
    """
    (uid,) = await uids_for_labels(client, flask_server, "Click me")

    node = await evaluate_uids(client, "(el) => el", [uid])
    nested = await evaluate_uids(client, "(el) => [el.id, {parent: el.parentElement}]", [uid])
    window = await evaluate_uids(client, "(el) => window", [uid])
    document = await evaluate_uids(client, "(el) => document", [uid])
    cyclic = await evaluate_uids(
        client, "(el) => { const a = {id: el.id}; a.a = a; return a; }", [uid]
    )

    assert node.startswith("Error: ValueError: script returned a DOM node, which cannot be"), node
    assert "script returned a DOM node at result[1].parent" in nested, nested
    assert "script returned the window, which cannot be" in window, window
    assert "script returned the document, which cannot be" in document, document
    assert "script returned a circular structure" in cyclic, cyclic


async def test_a_policy_refusing_eval_binds_the_page_and_not_the_callers_script(
    client: Client, flask_server: str
) -> None:
    """Under ``script-src 'nonce-...'`` both forms and ``wait_for`` still read the page.

    A caller's script reaches the page's world by being evaluated there, which is what
    such a policy forbids the page itself, and most sites an agent signs in to carry
    one. The control comes first and from the page: it asked for its own ``eval`` and
    ``Function`` and was refused both, so the policy is in force when the 3 routes are
    tried. Measured on 159.0-beta.43: the driver lifts the page's policy for the length
    of its own call, on the prefixed route and on the element store's alike.
    """
    signed = extract_uid(await open_and_snapshot(client, f"{flask_server}/strict-csp"), "Signed")
    own = await evaluate(
        client,
        PROFILE,
        f"[{OWN_EVAL_ATTRIBUTE!r}, {OWN_FUNCTION_ATTRIBUTE!r}]"
        ".map((name) => document.documentElement.getAttribute(name))",
    )
    assert json.loads(own) == ["refused", "refused"], f"the policy is not in force: {own}"

    plain = await evaluate(client, PROFILE, "policyScopeOnly + ' | ' + policyState.ready")
    with_uid = await evaluate_uids(
        client, "(el) => policyScopeOnly + ' | ' + el.textContent.trim()", [signed]
    )
    waited = tool_text(
        await client.call_tool(
            "wait_for",
            {
                "profile": PROFILE,
                "condition": "predicate",
                "expression": "window.policyState.ready === true",
                "return_expression": "policyScopeOnly",
                "timeout": 5000,
            },
        )
    )

    assert json.loads(plain) == "declared under the policy | true", plain
    assert json.loads(with_uid) == "declared under the policy | Signed button", with_uid
    assert waited == 'Condition met: predicate => "declared under the policy"', waited
