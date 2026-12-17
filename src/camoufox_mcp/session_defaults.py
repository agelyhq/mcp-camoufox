from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SessionDefaults:
    """Per-session defaults applied at session creation, overridable per navigate call."""

    fingerprint_os: str | None = None
    viewport_width: int | None = None
    viewport_height: int | None = None
    locale: str | None = None
    block_images: bool = False
    block_webrtc: bool = False
    # Inverted on purpose: True is today's behaviour (uBlock Origin loaded, Firefox
    # tracking protection as camoufox ships it). No environment variable feeds it --
    # CAMOUFOX_BUNDLED_ADDONS is a different lever with a different meaning.
    block_trackers: bool = True
    # Opt a session out of CapMonster captcha solving. Like block_trackers, no environment
    # variable feeds it: the server-wide on/off is the presence of CAMOUFOX_CAPMONSTER_KEY,
    # and this per-profile switch only ever subtracts (True does nothing without the key).
    captcha_solver: bool = True
