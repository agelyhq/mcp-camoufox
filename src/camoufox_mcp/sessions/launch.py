from __future__ import annotations

import sys
from typing import TYPE_CHECKING, Any

from camoufox_mcp.updater.builds import launch_build

if TYPE_CHECKING:
    from pathlib import Path

    from camoufox_mcp.config import ServerConfig
    from camoufox_mcp.sessions.init_options import SessionInitOptions

IS_LINUX = sys.platform.startswith("linux")

# Camoufox loads its own bundled addons (uBlock Origin, `camoufox.addons.DefaultAddons`)
# into every browser it launches: `launch_options` calls `add_default_addons` unconditionally,
# and the `addons` list this server passes is only appended to that. `exclude_addons` is the
# single way out, which is why `CAMOUFOX_BUNDLED_ADDONS=false` exists: a browser holding an
# extension writes to pages on its own, and the marker suite measures OUR footprint only.
# camoufox 0.5.9 reads the addon from `<build>/addons/<name>` beside the binary, where 0.5.4
# read a folder shared by every build. The exclusion is still by enum member, and both
# levers were re-measured on 159.0-beta.43 by the browser's own extension records.

# Humanised cursor movement is opt-in (``CAMOUFOX_HUMANIZE``, off by default): with it
# on, Firefox intermittently stops answering the Juggler protocol part-way through a
# ``Page.dispatchMouseEvent`` while the process stays alive, so the pending click or
# hover never returns. Re-measured 2026-08-03 against a 152.0.4-beta.28 binary that
# already carries the two upstream fixes: a missed hit-renderer acknowledgement still
# wedges a process-global dispatch chain permanently, with no upstream timeline. It has
# happened in production, not only under test: one click_at ran for 2,004,856 ms.
# When enabled, the value reaches Camoufox as a float. Camoufox up to 0.5.4 decided whether
# ``humanize`` carries a max cursor-travel time with ``isinstance(humanize, (int,
# float))`` and never excluded bool, which subclasses int, so a plain ``True`` forwarded
# ``humanize:maxTime = true``, which Firefox rejects outright ("Value for key
# 'humanize:maxTime' is not a double"). From 0.5.9 upstream excludes bool and casts to
# float itself; our own conversion stays, so the guarantee does not depend on upstream.

# Every protection that can block or neuter a tracker request, turned off. Sent ONLY when
# a session is created with ``block_trackers=False``.
#
# How they arrive decides how long they last, and it changed with the browser. Measured on
# camoufox 0.5.9 / Firefox 159.0-beta.43: the launcher hands ``firefox_user_prefs`` to the
# build twice. First as ``CAMOU_PREFS_<n>`` environment variables, which the build's own
# ``camoufox.cfg`` applies at STARTUP onto the DEFAULT branch; then through Juggler's
# ``Browser.enable`` onto the user branch, where Firefox drops a user value equal to the
# default. Nothing reaches ``prefs.js``: after a clean shutdown the profile names none of
# these 7 keys, with the flag or without. The flag is therefore PER LAUNCH. Measured on 1
# profile launched with ``block_trackers=False`` and then without: a cross-site cookie
# reached its site's own jar the first time and was partitioned again the second.
#
# That replaces what 152.0.4-beta.28 did under camoufox 0.4.11: Juggler alone, on the user
# branch, so Firefox wrote the 4 keys that differed from its defaults into ``prefs.js`` and
# the profile kept its protections off for good. A profile such a build wrote them into
# keeps them until it is launched on 159 WITH the flag: the same values then arrive as
# defaults first, Firefox drops each user value equal to its default, and prefs.js names
# none of the 7 afterwards (measured). Whether a launch WITHOUT the flag keeps them is not
# stable (1 run dropped the cookie key and kept ``annotate_channels``), so nothing here
# relies on it. A 152 pin still delivers them over Juggler alone, for good.
#
# With ``prefs.js`` empty, the effect is read as behaviour (tests/test_block_trackers.py):
# ``network.cookie.cookieBehavior=0`` against the build's default, which is Firefox's own 5
# now that ``camoufox.cfg`` no longer sets 4. The other 6 keys rest on the 152 measurement
# and were not re-measured one by one. ``camoufox.cfg`` names no tracking-protection pref
# any more, so each is whatever Firefox defaults to in this build, and a Firefox default can
# flip on any upgrade: sending them makes the value this server's rather than someone else's.
#
# ``privacy.partition.network_state`` is deliberately absent: no code reads that name.
# ``libxul`` holds no NUL-terminated copy of it (only the longer ``.connection_with_proxy``),
# re-checked on the 159 build, whose ``camoufox.cfg`` stopped setting it. On 152 an int fed
# to it survived into ``prefs.js`` exactly like an invented name, where every real pref
# rejects the wrong type. Sending it guarantees nothing; the cross-site identity claim is
# carried entirely by ``network.cookie.cookieBehavior=0``.
#
# ``browser.contentblocking.category`` is deliberately absent: it is Firefox's own summary of
# the keys above, and it needs no help. Measured on 159: it still read "standard" at shutdown
# while the cookie above reached the jar long after ``browser-first-window-ready``, so the
# category machinery leaves a default-branch value alone. SafeBrowsing is absent for a
# simpler reason: ``camoufox.cfg`` turns off the 4 ``browser.safebrowsing.*.enabled`` toggles
# it names on every launch (``blockedURIs``, ``downloads``, ``malware``, ``phishing``).
TRACKER_PREFS_OFF: dict[str, Any] = {
    "network.cookie.cookieBehavior": 0,
    "privacy.trackingprotection.annotate_channels": False,
    "privacy.trackingprotection.fingerprinting.enabled": False,
    "privacy.trackingprotection.cryptomining.enabled": False,
    "privacy.trackingprotection.enabled": False,
    "privacy.trackingprotection.socialtracking.enabled": False,
    "privacy.trackingprotection.emailtracking.enabled": False,
}


def build_launch_kwargs(
    config: ServerConfig,
    opts: SessionInitOptions,
    user_data_dir: Path,
    addon_dirs: list[str],
) -> dict[str, Any]:
    """Translate config + resolved session options into Camoufox launch kwargs.

    Always-on: ``persistent_context=True``, a private ``env`` copy and
    ``main_world_eval=True``. The last one only makes the ``mw:`` prefix available: it
    costs the page nothing until a caller's script is sent with it, and without it that
    script could not read a single variable of the page (``sessions/page_world.py``).
    ``geoip`` is forced ``True`` whenever a proxy is configured (Camoufox leaks a
    warning otherwise). ``headless`` uses the per-session override when supplied, else
    the server-wide ``config.headless`` default. ``humanize`` is only sent when
    ``config.humanize`` is set. ``browser`` always names a build unless
    ``CAMOUFOX_BINARY`` does (``updater.builds.launch_build``): left out, camoufox 0.5.9
    launches the build it was released with, not the one this server chose.
    ``exclude_addons`` is sent when EITHER ``CAMOUFOX_BUNDLED_ADDONS`` is off or the
    session was created with ``block_trackers=False``, and then names every member of
    Camoufox's own default set rather than one addon, so the setting keeps meaning
    "none of theirs" if that set ever grows; ``firefox_user_prefs`` is sent only in the
    second case, as a fresh copy because Camoufox writes into the mapping it is given.

    Never returns ``viewport`` or ``no_viewport``: Camoufox's ``AsyncNewBrowser``
    defaults a window-spoofing persistent context to ``no_viewport=True`` and only
    when the caller supplied neither key. That default is what keeps Playwright from
    asking Juggler to resize a window Camoufox has pinned, a handshake with no
    timeout (daijro/camoufox#666).
    """
    headless = config.headless if opts.headless is None else opts.headless
    if headless == "virtual" and not IS_LINUX:
        raise ValueError(
            "headless 'virtual' requires Linux (it spawns an Xvfb X server); "
            "use 'true' on this platform"
        )
    if bool(opts.viewport_width) != bool(opts.viewport_height):
        # Camoufox pins a window, not an axis, so half a pair is not a smaller
        # request: it is a request this function cannot honour. Dropping it silently
        # launched a default-sized window and left the caller to discover it.
        raise ValueError(
            "viewport_width and viewport_height must be supplied together; a window size needs both"
        )
    kwargs: dict[str, Any] = {
        "headless": headless,
        "persistent_context": True,
        "user_data_dir": str(user_data_dir),
        "block_images": opts.block_images,
        "block_webrtc": opts.block_webrtc,
        "env": config.launch_env(),
        "main_world_eval": True,
    }
    if config.humanize is not None:
        kwargs["humanize"] = config.humanize
    build = launch_build(config)
    if build:
        kwargs["browser"] = build
    if opts.fingerprint_os:
        kwargs["os"] = opts.fingerprint_os
    if opts.locale:
        kwargs["locale"] = opts.locale
    if opts.viewport_width and opts.viewport_height:
        kwargs["window"] = (opts.viewport_width, opts.viewport_height)
    if addon_dirs:
        kwargs["addons"] = addon_dirs
    if not config.bundled_addons or not opts.block_trackers:
        # 2 independent levers, unioned so neither can cancel the other.
        # CAMOUFOX_BUNDLED_ADDONS=false is the server-wide "no extension at all" the
        # marker probes need; block_trackers=False is one session asking for a tracker
        # request to go through. Each is a reason to exclude and neither is ever a
        # reason to keep, so there is no combination in which one undoes the other.
        # Imported here so camoufox stays out of this module's import, as in Session.create.
        from camoufox.addons import DefaultAddons

        kwargs["exclude_addons"] = list(DefaultAddons)
    if not opts.block_trackers:
        # A fresh dict per launch: camoufox writes into the mapping it is handed
        # (`gfx.bundled-fonts.activate`, `permissions.default.image`, the cache prefs),
        # so passing the constant by reference would let one launch's values accumulate
        # in it. Every value here is a scalar, so a shallow copy is the whole isolation.
        kwargs["firefox_user_prefs"] = dict(TRACKER_PREFS_OFF)
    if config.proxy:
        kwargs["proxy"] = config.proxy
    if config.geoip_forced:
        kwargs["geoip"] = True
    if config.camoufox_binary:
        kwargs["executable_path"] = config.camoufox_binary
    return kwargs
