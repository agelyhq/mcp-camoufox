"""The sign-in page the credential tests fill, as a blueprint ``tests.server`` mounts.

``POST /login`` keeps the last submitted form in :data:`SUBMISSIONS`, which the tests
read from Python (``/hostile`` and ``/get-login`` are the pages that misbehave): what the site received is checked without going through a tool, so
the assertion cannot be satisfied by the very redaction it is meant to look past.
"""

from __future__ import annotations

from flask import Blueprint, render_template, request

login_pages = Blueprint("login_pages", __name__)

# Every POSTed form, oldest first. ``list.append`` is atomic across Flask's request
# threads, and a test reads only once it has waited for its own submission to land.
SUBMISSIONS: list[dict[str, str]] = []


@login_pages.route("/login", methods=["GET", "POST"])
def login_page():
    if request.method == "GET":
        return render_template("login.html", submitted=None)
    form = {key: value for key, value in request.form.items()}
    SUBMISSIONS.append(form)
    return render_template("login.html", submitted=form)


@login_pages.route("/hostile")
def hostile_page():
    """A sign-in page whose script tries to redirect typed keys (``?mode=``)."""
    return render_template("hostile.html", mode=request.args.get("mode", "plain"))


@login_pages.route("/hostile/frame")
def hostile_frame():
    return render_template("hostile_frame.html")


@login_pages.route("/get-login")
def get_login_page():
    """A sign-in form the browser submits by GET, so its fields land in the URL."""
    return render_template("get_login.html", submitted=bool(request.args))
