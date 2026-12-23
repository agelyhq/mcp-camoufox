from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic import StrictInt

from camoufox_mcp.config import parse_headless, validate_fingerprint_os
from camoufox_mcp.sessions.retention_store import is_retention_days
from camoufox_mcp.tools._base import DEFAULT_TIMEOUT_MS, get_page, get_session, tool
from camoufox_mcp.tools._observe import ObserveMode, validate_observe
from camoufox_mcp.tools._solver_note import solver_note

if TYPE_CHECKING:
    from fastmcp import FastMCP

    from camoufox_mcp.tools._base import ToolDeps

# Strict, so a JSON `true` or `"2"` is refused before the body runs instead of silently
# becoming a number of days. Bound at module level because FastMCP resolves the
# signature's annotations from here to build the schema: plain `integer`, nullable.
RetentionDays = StrictInt | None


def register(mcp: FastMCP, deps: ToolDeps) -> None:
    @tool(mcp, deps)
    async def navigate(
        profile: str,
        url: str,
        fingerprint_os: str | None = None,
        viewport_width: int | None = None,
        viewport_height: int | None = None,
        locale: str | None = None,
        block_images: bool | None = None,
        block_webrtc: bool | None = None,
        block_trackers: bool | None = None,
        captcha_solver: bool | None = None,
        headless: str | None = None,
        keep_alive: bool = False,
        retention_days: RetentionDays = None,
        observe: ObserveMode = "none",
        timeout: int = DEFAULT_TIMEOUT_MS,
    ) -> str:
        """Navigate the profile's active tab to a URL, creating the session on first use.

        The options below shape the browser at that first launch only. On a later call
        for an active profile they are ignored and the result says which ones were.

        Args:
            url: Absolute URL, scheme included.
            fingerprint_os: Spoofed OS: windows, macos or linux.
            viewport_width: Pixels.
            viewport_height: Pixels.
            locale: e.g. "en-US".
            block_trackers: Default true. false turns uBlock Origin and Firefox tracking
                protection off for this session (for good on a browser 152 pin).
            captcha_solver: Default true when CAMOUFOX_CAPMONSTER_KEY is set; false disables
                automatic captcha solving for this profile (first launch only).
            headless: "true" (invisible), "false" (a real window, needs a desktop GL
                stack) or "virtual" (invisible via Xvfb, Linux only).
            keep_alive: true exempts this profile from the idle close.
            retention_days: Days this profile is kept on disk once unused: 0 deletes it
                at close, -1 never. Stored, and applied even to an active profile.
            timeout: Navigation timeout in milliseconds.
        """
        validate_observe(observe)
        _validate_retention_days(retention_days)
        # Resolved into the frozen options object here, at the only boundary that
        # takes these words from an agent, so a renamed option is a signature error
        # rather than a keyword nobody reads 3 calls down. The base is what the
        # profile's next launch would start from anyway: the defaults, or what it had
        # when the idle close took its browser. A falsy value means "not named", as
        # in SessionInitOptions.resolve.
        opts = deps.sessions.relaunch_options(profile).overridden(
            fingerprint_os=validate_fingerprint_os(fingerprint_os) if fingerprint_os else None,
            viewport_width=viewport_width or None,
            viewport_height=viewport_height or None,
            locale=locale or None,
            block_images=block_images,
            block_webrtc=block_webrtc,
            block_trackers=block_trackers,
            captcha_solver=captcha_solver,
            headless=parse_headless(headless, unset=None),
            keep_alive=keep_alive or None,
        )
        supplied = _supplied_names(
            fingerprint_os=fingerprint_os,
            viewport_width=viewport_width,
            viewport_height=viewport_height,
            locale=locale,
            block_images=block_images,
            block_webrtc=block_webrtc,
            block_trackers=block_trackers,
            captcha_solver=captcha_solver,
            headless=headless,
            # False is the default, so only an explicit true can have been ignored.
            keep_alive=keep_alive or None,
        )

        already_active = deps.sessions.get(profile) is not None
        session = await get_session(deps, profile, opts)
        # Profile metadata, not a creation option: saved once this process holds the
        # profile's lock, so a refused launch changes nothing, and never "ignored".
        if retention_days is not None:
            deps.sessions.set_retention(profile, retention_days)
        page = get_page(session)
        await page.goto(url, timeout=timeout)

        result = f"Navigated to: {await page.title()} ({page.url})"
        if supplied and already_active:
            result += f" (options ignored: {', '.join(supplied)}; session already active)"
        if not already_active:
            result += solver_note(session)
        return result


def _validate_retention_days(value: object) -> None:
    """Refuse anything but ``None`` or a whole number ``>= -1``, before any side effect."""
    if value is not None and not is_retention_days(value):
        raise ValueError(
            f"invalid retention_days {value!r}; expected a whole number of days >= -1 "
            "(0 deletes the profile at close, -1 keeps it forever)"
        )


def _supplied_names(**options: object) -> list[str]:
    """The creation options this call actually named, for the "ignored" note."""
    return sorted(name for name, value in options.items() if value is not None)
