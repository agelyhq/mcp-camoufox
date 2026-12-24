"""Minimal Flask server providing test pages for each MCP tool."""

from __future__ import annotations

from flask import Flask, render_template

from tests.helpers import FLASK_PORT
from tests.server_api import api_endpoints
from tests.server_launch import launch_pages
from tests.server_login import login_pages
from tests.server_policy import policy_pages
from tests.server_probes import probe_pages
from tests.server_tracker import tracker_pages
from tests.server_vendor import vendor_pages

app = Flask(__name__)
app.register_blueprint(api_endpoints)
app.register_blueprint(launch_pages)
app.register_blueprint(login_pages)
app.register_blueprint(policy_pages)
app.register_blueprint(probe_pages)
app.register_blueprint(tracker_pages)
app.register_blueprint(vendor_pages)


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/click")
def click_page():
    return render_template("click.html")


@app.route("/fill")
def fill_page():
    return render_template("fill.html")


@app.route("/secrets")
def secrets_page():
    return render_template("secrets.html")


@app.route("/evaluate")
def evaluate_page():
    return render_template("evaluate.html")


@app.route("/press-key")
def press_key_page():
    return render_template("press_key.html")


@app.route("/slow-keys")
def slow_keys_page():
    return render_template("slow_keys.html")


@app.route("/scroll")
def scroll_page():
    return render_template("scroll.html")


@app.route("/upload")
def upload_page():
    return render_template("upload.html")


@app.route("/composer")
def composer_page():
    """A social-network post composer: every file input hidden behind a button."""
    return render_template("composer.html")


@app.route("/wait-for")
def wait_for_page():
    return render_template("wait_for.html")


@app.route("/dialog")
def dialog_page():
    return render_template("dialog.html")


@app.route("/screenshot")
def screenshot_page():
    return render_template("screenshot.html")


@app.route("/snapshot")
def snapshot_page():
    return render_template("snapshot.html")


@app.route("/network")
def network_page():
    return render_template("network.html")


@app.route("/profile")
def profile_page():
    return render_template("profile.html")


@app.route("/fingerprint")
def fingerprint_page():
    return render_template("fingerprint.html")


@app.route("/console")
def console_page():
    return render_template("console.html")


@app.route("/subframe")
def subframe_page():
    return render_template("subframe.html")


@app.route("/infinite-scroll")
def infinite_scroll_page():
    return render_template("infinite_scroll.html")


@app.route("/fill-form")
def fill_form_page():
    return render_template("fill_form.html")


@app.route("/click-at")
def click_at_page():
    return render_template("click_at.html")


@app.route("/get-html")
def get_html_page():
    return render_template("get_html.html")


@app.route("/overlay")
def overlay_page():
    return render_template("overlay.html")


@app.route("/stuck")
def stuck_page():
    """A page that keeps its thread for good once its button is clicked."""
    return render_template("stuck.html")


@app.route("/waiting")
def waiting_page():
    return render_template("waiting.html")


@app.route("/identity")
def identity_page():
    return render_template("identity.html")


@app.route("/selector-branches")
def selector_branches_page():
    return render_template("selector_branches.html")


@app.route("/selector-large")
def selector_large_page():
    return render_template("selector_large.html")


@app.route("/snapshot-cards")
def snapshot_cards_page():
    return render_template("snapshot_cards.html")


@app.route("/snapshot-names")
def snapshot_names_page():
    return render_template("snapshot_names.html")


@app.route("/find")
def find_page():
    return render_template("find_page.html")


@app.route("/get-element")
def get_element_page():
    return render_template("get_element_page.html")


@app.route("/names-labels")
def names_labels_page():
    return render_template("names_labels.html")


@app.route("/names-containers")
def names_containers_page():
    return render_template("names_containers.html")


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=FLASK_PORT, debug=True)
