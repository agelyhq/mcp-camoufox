"""The pages the footprint tests measure on, as a blueprint ``tests.server`` mounts.

``/probe`` carries no script at all, so everything recorded on it comes from the
automation under test (:mod:`tests.test_no_markers`). ``/realm-probe`` is the opposite:
its own inline script instruments the page's realm and runs a command on each fragment
change, so the tally is what a site would see whichever world the driver evaluates in
(:mod:`tests.test_driver_footprint`).
"""

from __future__ import annotations

from flask import Blueprint, render_template

probe_pages = Blueprint("probe_pages", __name__)


@probe_pages.route("/probe")
def probe_page():
    return render_template("probe.html")


@probe_pages.route("/realm-probe")
def realm_probe_page():
    return render_template("realm_probe.html")
