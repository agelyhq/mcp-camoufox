"""The JSON endpoints the test pages call, as a blueprint ``tests.server`` mounts.

They are what the AJAX and network tests read through ``list_network_requests`` and
``get_network_request``: a paged listing, an echo, a sign-in that answers with a cookie,
a fixed payload, a slow answer, an upload and a form.
"""

from __future__ import annotations

import json
import time
from typing import TYPE_CHECKING

from flask import Blueprint, Response, jsonify, request

if TYPE_CHECKING:
    from collections.abc import Iterator

api_endpoints = Blueprint("api_endpoints", __name__)

# How often the slow answer sends a byte, well inside the 5 s a browser allows a
# connection to stay silent after a network change.
_KEEPALIVE_S = 1.0

CATEGORIES = ["tech", "science", "health", "travel", "food"]
TOTAL_ITEMS = 50


@api_endpoints.route("/api/items")
def api_items():
    page = int(request.args.get("page", 0))
    per_page = int(request.args.get("per_page", 10))
    start = page * per_page
    end = min(start + per_page, TOTAL_ITEMS)
    items = [
        {
            "id": i + 1,
            "title": f"Item #{i + 1}",
            "body": f"This is the description for item {i + 1}. It belongs to the {CATEGORIES[i % len(CATEGORIES)]} category.",
            "category": CATEGORIES[i % len(CATEGORIES)],
        }
        for i in range(start, end)
    ]
    return jsonify(
        {"items": items, "has_more": end < TOTAL_ITEMS, "page": page, "total": TOTAL_ITEMS}
    )


@api_endpoints.route("/api/echo", methods=["POST"])
def api_echo():
    data = request.get_json(silent=True) or {}
    return jsonify({"echo": data, "timestamp": time.time()})


@api_endpoints.route("/api/login", methods=["POST"])
def api_login():
    """A sign-in shaped endpoint: it takes credentials and hands back a session.

    Deliberately NOT an echo. The credential has to travel in the request headers and in
    the request body, which is what ``get_network_request`` renders and what must come
    back elided; a route repeating it in its response would make that assertion pass or
    fail on the response body instead.
    """
    data = request.get_json(silent=True) or {}
    answer = jsonify({"ok": bool(data.get("username")), "authenticated": True})
    answer.set_cookie("session", "s3cr3t-session-value")
    return answer


@api_endpoints.route("/api/data")
def api_data():
    return jsonify(
        {
            "items": [
                {"id": 1, "name": "Alpha"},
                {"id": 2, "name": "Beta"},
                {"id": 3, "name": "Gamma"},
            ],
            "total": 3,
        }
    )


@api_endpoints.route("/api/slow")
def api_slow():
    """An answer that takes ``seconds`` to complete and is never silent while it does.

    A space a second, then the JSON: valid in front of the value, and enough to keep the
    connection in use. Firefox closes one that carried nothing for 5 s after a network
    change (``network.http.network-changed.timeout``), and a container starting or
    stopping anywhere on the host is such a change. Measured while another session ran
    containers: 5 of 28 navigations to a silent 10 s answer ended in ``NS_ERROR_ABORT``,
    each within seconds of a link event, and the tests that hold a call open on this
    route are about the daemon's watchdog, not about the host's network.
    """
    delay = float(request.args.get("seconds", 2))

    def answer() -> Iterator[str]:
        end = time.monotonic() + delay
        while (left := end - time.monotonic()) > 0:
            yield " "
            time.sleep(min(_KEEPALIVE_S, left))
        yield json.dumps({"waited": delay})

    return Response(answer(), mimetype="application/json")


@api_endpoints.route("/api/upload", methods=["POST"])
def api_upload():
    f = request.files.get("file")
    if not f:
        return jsonify({"error": "no file"}), 400
    return jsonify(
        {
            "filename": f.filename,
            "content_type": f.content_type,
            "size": len(f.read()),
        }
    )


@api_endpoints.route("/api/form", methods=["POST"])
def api_form():
    data = {k: v for k, v in request.form.items()}
    return jsonify({"received": data})
