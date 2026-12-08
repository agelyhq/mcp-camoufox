"""A page under a Content-Security-Policy that refuses ``eval``, as a blueprint.

Most sites an agent signs in to are served this way, and a caller's script reaches the
page's own JavaScript world through evaluation: ``/strict-csp`` is where
:mod:`tests.test_evaluate_page_world` checks that the policy binds the page and not the
caller. The page asks for its own ``eval`` and ``Function`` and publishes both answers in
the DOM, which is the control: without it a test could not tell a policy in force from a
header the browser ignored.
"""

from __future__ import annotations

from flask import Blueprint, make_response, render_template

policy_pages = Blueprint("policy_pages", __name__)

# A fixed nonce is enough here: nothing on this page is an attacker's, and the policy is
# only asked to tell a signed script from an evaluated string.
_NONCE = "c3RyaWN0LWNzcA"
STRICT_POLICY = f"script-src 'nonce-{_NONCE}'"

# What the page publishes about its own attempts, on <html>: "refused" or "allowed".
OWN_EVAL_ATTRIBUTE = "data-own-eval"
OWN_FUNCTION_ATTRIBUTE = "data-own-function"


@policy_pages.route("/strict-csp")
def strict_csp_page():
    answer = make_response(render_template("strict_csp.html", nonce=_NONCE))
    answer.headers["Content-Security-Policy"] = STRICT_POLICY
    return answer
