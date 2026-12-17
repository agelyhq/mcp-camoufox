from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from camoufox_mcp.session_defaults import SessionDefaults


@dataclass(frozen=True)
class SessionInitOptions:
    """Resolved per-session creation options (server defaults merged with per-call overrides).

    Applied only when a session is first created; ignored for an already-active profile.
    ``headless`` is the sole option whose server-wide default lives outside
    :class:`SessionDefaults` (it is the top-level ``config.headless``): ``None`` here
    means "fall back to that config value", resolved at launch time. ``keep_alive`` has
    no server-wide default at all: it exempts 1 profile from the idle close, which only
    the caller that names the profile can know it wants.
    """

    fingerprint_os: str | None
    viewport_width: int | None
    viewport_height: int | None
    locale: str | None
    block_images: bool
    block_webrtc: bool
    block_trackers: bool
    captcha_solver: bool
    headless: bool | str | None
    keep_alive: bool

    @classmethod
    def resolve(
        cls,
        defaults: SessionDefaults,
        *,
        fingerprint_os: str | None = None,
        viewport_width: int | None = None,
        viewport_height: int | None = None,
        locale: str | None = None,
        block_images: bool | None = None,
        block_webrtc: bool | None = None,
        block_trackers: bool | None = None,
        captcha_solver: bool | None = None,
        headless: bool | str | None = None,
        keep_alive: bool = False,
    ) -> SessionInitOptions:
        return cls(
            fingerprint_os=fingerprint_os or defaults.fingerprint_os,
            viewport_width=viewport_width or defaults.viewport_width,
            viewport_height=viewport_height or defaults.viewport_height,
            locale=locale or defaults.locale,
            block_images=defaults.block_images if block_images is None else block_images,
            block_webrtc=defaults.block_webrtc if block_webrtc is None else block_webrtc,
            block_trackers=defaults.block_trackers if block_trackers is None else block_trackers,
            captcha_solver=defaults.captcha_solver if captcha_solver is None else captcha_solver,
            headless=headless,
            keep_alive=keep_alive,
        )

    def overridden(self, **named: object) -> SessionInitOptions:
        """These options with every value in ``named`` that is not ``None`` replacing its own."""
        return replace(self, **{name: value for name, value in named.items() if value is not None})
