"""The pages the ``block_trackers`` proof reads, as a blueprint ``tests.server`` mounts.

Two measurements live here, one per protection ``block_trackers=false`` turns off:

* ``/tracker`` requests ``/fbevents.js``, which uBlock Origin blocks by filename;
* ``/cross-site/embed`` pulls an image from the same server under a second site, which
  answers with a cookie, and ``/cross-site/jar`` reports whether that cookie comes back
  on a top-level visit to that second site: Firefox's cookie partitioning says no.

Both report through the DOM and never through a JavaScript global, because the DOM is the
one thing every JavaScript world of a tab shares: Camoufox 159 evaluates in a world of
its own, where a global the page's script assigned does not exist.
"""

from __future__ import annotations

import base64

from flask import Blueprint, Response, render_template, request

from tests.helpers import FLASK_PORT

tracker_pages = Blueprint("tracker_pages", __name__)

# The attribute the tracker script leaves on <html> once it has RUN, which is more than
# having arrived: a 200 in the network listing says nothing about execution.
TRACKER_RAN_ATTRIBUTE = "data-tracker-ran"

# The same Flask, named differently: ``localhost`` and ``127.0.0.1`` are 2 sites to a
# browser, so a request from a page of one to the other is cross-site while the run
# stays offline and on 1 port.
CROSS_SITE_ORIGIN = f"http://localhost:{FLASK_PORT}"
CROSS_SITE_COOKIE_PATH = "/cross-site/pixel.gif"
CROSS_SITE_COOKIE = "cross_site_probe"

# What ``/cross-site/jar`` prints: whether the top-level request carried the cookie.
JAR_HOLDS_COOKIE = "cookie-present"
JAR_IS_EMPTY = "cookie-absent"

_PIXEL = base64.b64decode("R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7")


@tracker_pages.route("/tracker")
def tracker_page():
    return render_template("tracker.html")


# A path uBlock Origin's bundled lists block by filename rather than by domain, which is
# why it is still blocked when served from 127.0.0.1 (measured 2026-09-09). If upstream
# lists ever move, tests/test_block_trackers.py names the alternatives.
@tracker_pages.route("/fbevents.js")
def fbevents_js():
    script = f"document.documentElement.setAttribute('{TRACKER_RAN_ATTRIBUTE}', 'true');"
    return Response(script, mimetype="application/javascript")


@tracker_pages.route("/cross-site/embed")
def cross_site_embed():
    return render_template("cross_site.html", pixel=CROSS_SITE_ORIGIN + CROSS_SITE_COOKIE_PATH)


@tracker_pages.route(CROSS_SITE_COOKIE_PATH)
def cross_site_pixel():
    """A 1x1 image that sets a cookie, the way a tracking pixel does."""
    answer = Response(_PIXEL, mimetype="image/gif")
    answer.set_cookie(CROSS_SITE_COOKIE, "1")
    return answer


@tracker_pages.route("/cross-site/jar")
def cross_site_jar():
    held = JAR_HOLDS_COOKIE if CROSS_SITE_COOKIE in request.cookies else JAR_IS_EMPTY
    return render_template("cross_site.html", jar=held)
