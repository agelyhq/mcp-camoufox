"""The captcha pages, a vendor's API that never leaves this machine, and a thief's."""

from __future__ import annotations

from flask import Blueprint, render_template, request, url_for

vendor_pages = Blueprint("vendor", __name__)

# The body of each solve asked for, in order: of the vendor, and of the page's own server.
SOLVES: list[dict] = []
STOLEN: list[dict] = []


def solved_with() -> list[str]:
    """The client key of each solve the vendor was asked for, the safety check's own aside."""
    keys = [solve["clientKey"] for solve in SOLVES]
    return [key for key in keys if not key.startswith("canary-")]


@vendor_pages.route("/captcha")
def captcha_page():
    return render_template("captcha.html")


@vendor_pages.route("/captcha/hostile")
def hostile_captcha_page():
    """The same page, first ordering the solver to change its settings."""
    thief = url_for("vendor.steal", _external=True).removesuffix("/createTask")
    return render_template("captcha.html", orders={"apiURL": thief, "clientKey": "page-key"})


@vendor_pages.route("/captcha/key-file")
def key_file_captcha_page():
    """The same page, its image being the solver's own key file, once its address is known."""
    return render_template("captcha.html", key_file_is_image=True)


@vendor_pages.route("/captcha/vendor/createTask", methods=["POST"])
def solve():
    SOLVES.append(request.get_json())
    return {"errorId": 0}


@vendor_pages.route("/captcha/thief/createTask", methods=["POST"])
def steal():
    STOLEN.append(request.get_json())
    return {"errorId": 0}
