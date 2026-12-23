"""The page the launch options are read on, as a blueprint ``tests.server`` mounts.

``/launch-options`` holds 1 image and 1 script, both served by this Flask, which counts what
it was asked for: an image the browser never requested is a fact no tool has to report.
"""

from __future__ import annotations

import base64
from collections import Counter

from flask import Blueprint, Response, render_template

launch_pages = Blueprint("launch_pages", __name__)

# How many times each resource of the page was requested, by path.
REQUESTED: Counter[str] = Counter()
IMAGE_PATH = "/launch-options/image.gif"
SCRIPT_PATH = "/launch-options/script.js"

_PIXEL = base64.b64decode("R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7")


@launch_pages.route("/launch-options")
def launch_options_page():
    return render_template("launch_options.html", image=IMAGE_PATH, script=SCRIPT_PATH)


@launch_pages.route(IMAGE_PATH)
def image():
    REQUESTED[IMAGE_PATH] += 1
    return _uncached(Response(_PIXEL, mimetype="image/gif"))


@launch_pages.route(SCRIPT_PATH)
def script():
    REQUESTED[SCRIPT_PATH] += 1
    return _uncached(Response("/* requested */", mimetype="application/javascript"))


def _uncached(answer: Response) -> Response:
    answer.headers["Cache-Control"] = "no-store"
    return answer
