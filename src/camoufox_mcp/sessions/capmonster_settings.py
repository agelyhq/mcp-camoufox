"""Pure transforms on the CapMonster extension bundle: settings overlay and the patch.

No network, no disk, no process state: every function takes data and returns data, so a
test drives them directly. Two concerns live here, each measured against the real bundle:

* ``build_default_settings`` writes the client key and the solve configuration into a copy
  of the extension's ``defaultSettings.json`` (re-read by the extension on every settings
  read, so it is authoritative as long as the popup is never opened);
* ``patch_turnstile_filter`` removes the Firefox-only filter that strips ``Turnstile`` from
  ``captchaList`` at read time, so Turnstile actually solves under Camoufox.
"""

from __future__ import annotations

import copy

from camoufox_mcp.config_capmonster import CAPTCHA_LIST, CLICK_CAPTCHAS

# The exact minified substring both ``content.js`` and ``background.js`` carry inside
# ``getSetting``: ``"firefox"===...getEnv()&&"captchaList"===...&&t instanceof
# Array?t.filter((e=>"Turnstile"!==e)):t``. Removing just the ``.filter(...)`` call leaves
# ``...?t:t`` (valid, a no-op), so Turnstile survives the Firefox branch. Validated against
# the reference 1.4.6 bundle: present exactly once per file. If an upstream minifier
# rename moves it, the patch reports "not matched" and the caller warns instead of crashing
# (every other captcha type still solves without the patch).
TURNSTILE_FILTER_SNIPPET = '.filter((e=>"Turnstile"!==e))'


def build_default_settings(
    existing: dict,
    key: str,
    *,
    captcha_list: tuple[str, ...] = CAPTCHA_LIST,
    click_captchas: tuple[str, ...] = CLICK_CAPTCHAS,
) -> dict:
    """Overlay our solve configuration onto a copy of the shipped ``defaultSettings.json``.

    Only the fields that drive auto-solving are set; every other field the extension ships
    (proxy, delays, ignore list, selectors) is preserved. ``isManualResolving: false`` is
    the switch that keeps solving automatic, and the client key is written verbatim. The
    input is never mutated, so the shared cache's copy stays untouched.
    """
    settings = copy.deepcopy(existing)
    settings["clientKey"] = key
    settings["isEnabled"] = True
    settings["isManualResolving"] = False
    settings["captchaList"] = list(captcha_list)
    for field in ("autoClick", "autoSolve"):
        current = dict(settings.get(field) or {})
        for name in click_captchas:
            current[name] = True
        settings[field] = current
    return settings


def without_client_key(existing: dict) -> dict:
    """A copy of the shipped settings with the client key blanked.

    The AMO bundle ships a demo ``clientKey``; the shared cache must carry no key at all
    (ours is written only into the per-launch copy), so the cache's settings are blanked at
    install time. Never mutates the input.
    """
    settings = copy.deepcopy(existing)
    settings["clientKey"] = ""
    return settings


def patch_turnstile_filter(source: str) -> tuple[str, bool]:
    """Strip the Firefox Turnstile filter from an extension script. Idempotent.

    Returns ``(patched_source, matched)``: ``matched`` is ``False`` when the snippet is
    absent (an already-patched or restructured bundle), and the source is returned
    unchanged in that case.
    """
    if TURNSTILE_FILTER_SNIPPET not in source:
        return source, False
    return source.replace(TURNSTILE_FILTER_SNIPPET, ""), True
