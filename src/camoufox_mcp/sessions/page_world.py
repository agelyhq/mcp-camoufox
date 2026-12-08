"""Addressing a caller's script to the page's own JavaScript world.

Camoufox evaluates what the driver sends in a world of its own: a sandbox over the
page's window, reading the DOM through Xray vision. Nothing evaluated there can be
reached by the page, and nothing the page did to its own JavaScript shows from there:
no global it defined, no top-level ``const``, no prototype it replaced, no property it
set on an element. Measured on 159.0-beta.43 with a page declaring ``const pw`` and
``window.pageVar`` and replacing ``Document.prototype.activeElement``: ``typeof pw``
and ``typeof window.pageVar`` both read ``"undefined"``, and ``document.activeElement``
returned the native answer.

That is what every read of ours wants, which is why :meth:`Page.evaluate` and the
element store stay there. It is the opposite of what a caller's script wants: an
expression such as ``window.__appReady === true`` or ``window.__NEXT_DATA__`` is about
the page's state, and in the driver's world it is ``undefined`` without an error.

Camoufox's way in is a launch option plus a prefix. With ``main_world_eval`` set (see
``sessions/launch.py``), a script starting with ``mw:`` is evaluated in the page's own
global, values in and values out, never a handle, which is why a function taking
elements goes another way (``pageFunction`` in ``dom/js/70_ops.js``). A page's
Content-Security-Policy does not stop it: measured under ``script-src 'nonce-...'``
without ``'unsafe-eval'``.

The prefix alone is not enough. Camoufox waits for what the script returns only when
that is a native promise, and it gets there by calling the value's own ``then``: on a
page that replaced ``Promise.prototype.then``, as zone.js does on every Angular site,
an async script came back as the serialized wrapper object instead of its value, and a
rejection as no error at all. So the caller's script is run by :data:`_RUNNER`, which
hands back a thenable of ours whose ``then`` answers with the promise of an async
function: native by construction, and settled by ``await``, which adopts any thenable
without reading a ``then`` the page can replace.

The 152.0.4-beta.28 build predates the isolation: its driver evaluates in the page's
world and does not know the prefix, which there parses as a JavaScript label. The
runner is the same expression either way, and all 20 script shapes measured (values,
statements, promises, thenables, DOM nodes, every error) answer alike on both builds.
"""

from __future__ import annotations

import json
import re

# The caller's script is a string literal handed to the page's own ``eval``, so it is
# data in this expression: its syntax error is the page's to report and can never
# break the runner around it. A lone function is invoked once, as the driver does.
# ``fail`` is the driver's own rejection callback where it passes one (152); Camoufox
# passes ``done`` alone and reads the rejection off the promise returned.
_RUNNER = (
    "mw:(() => {{ let v = (0, eval)({script}); if (typeof v === 'function') v = v();"
    " return {{ then: (done, fail) => (async () => {{ let out;"
    " try {{ out = await v; }} catch (e) {{ if (fail) return fail(e); throw e; }}"
    " return done(out); }})() }}; }})()"
)

# The driver parenthesises a script that opens with ``function`` so that it evaluates
# to a value rather than declares a name (``normalizeEvaluationExpression``,
# coreBundle.js:15655 at playwright 1.60). It tests the start of what it is handed,
# which is the runner now, so the same test is applied to the script here.
_BARE_FUNCTION = re.compile(r"^(async)?\s*function(\s|\()")


def in_page_world(script: str) -> str:
    """The expression that runs ``script`` in the page's world and waits for its value."""
    body = script.strip()
    if _BARE_FUNCTION.match(body):
        body = f"({body})"
    return _RUNNER.format(script=json.dumps(body))
