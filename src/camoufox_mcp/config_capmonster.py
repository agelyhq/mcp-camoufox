"""Constants for the optional CapMonster Cloud captcha-solving addon.

No ``os.environ`` read lives here: :mod:`camoufox_mcp.config` stays the sole reader and
keeps the client key on :class:`~camoufox_mcp.config.ServerConfig`. This module holds only
the facts the download/patch/inject pipeline needs, so the pipeline and its tests can
import them without pulling the whole configuration in.
"""

from __future__ import annotations

# Public AMO (addons.mozilla.org) metadata endpoint, no auth. Its ``current_version``
# carries the latest version string and the direct ``.xpi`` URL (the version is embedded
# in that URL, so it is a stable cache key). Pinned by the ``capmonster-cloud`` slug.
AMO_API_URL = "https://addons.mozilla.org/api/v5/addons/addon/capmonster-cloud/"

# Every captcha type we ask the extension to solve. The Firefox build ships without
# ``HCaptcha`` in its own ``captchaList`` and strips ``Turnstile`` at read time (the patch
# in capmonster_settings.py restores Turnstile); listing both here is deliberate.
CAPTCHA_LIST: tuple[str, ...] = (
    "ReCaptcha2",
    "ReCaptcha3",
    "ReCaptchaEnterprise",
    "GeeTest",
    "ImageToText",
    "Turnstile",
    "HCaptcha",
    "BLS",
    "Binance",
)

# The checkbox/click captchas, the only ones keyed in the extension's ``autoClick`` and
# ``autoSolve`` maps: the others have no checkbox and are driven by ``captchaList`` alone.
CLICK_CAPTCHAS: tuple[str, ...] = ("ReCaptcha2", "HCaptcha", "ReCaptchaEnterprise")

# Per-socket deadline on the AMO metadata request, matching the addon-download timeout in
# sessions/addons.py: an AMO that accepts the connection and then says nothing must never
# hold the refresh thread forever.
AMO_QUERY_TIMEOUT = 15.0
