"""Parsers for the per-session variables. Pure: ``config.py`` reads the environment."""

from __future__ import annotations

DEFAULT_SESSION_IDLE_TTL_S = 1800


def parse_session_idle_ttl(raw: str | None) -> int:
    """``CAMOUFOX_SESSION_IDLE_TTL``: idle seconds before a profile's browser is closed.

    A whole number of seconds, ``0`` turning the idle close off. Blank means unset, like
    every other optional variable. Anything else is refused here, at startup, naming the
    variable, rather than surfacing later as a reaper that never runs.
    """
    if raw is None or raw.strip() == "":
        return DEFAULT_SESSION_IDLE_TTL_S
    try:
        value = int(raw.strip())
    except ValueError as exc:
        raise ValueError(
            f"Invalid CAMOUFOX_SESSION_IDLE_TTL={raw!r}; expected a whole number of seconds, "
            "or 0 to disable"
        ) from exc
    if value < 0:
        raise ValueError(f"Invalid CAMOUFOX_SESSION_IDLE_TTL={raw!r}; must be >= 0 (0 disables)")
    return value


def parse_viewport(raw: str | None) -> tuple[int | None, int | None]:
    """``CAMOUFOX_VIEWPORT``: ``<width>x<height>`` in pixels, both above 0."""
    if not raw:
        return None, None
    parts = raw.lower().split("x")
    if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
        raise ValueError(f"Invalid CAMOUFOX_VIEWPORT={raw!r}; expected e.g. '1280x720'")
    width, height = int(parts[0]), int(parts[1])
    # A zero dimension parses but cannot launch, and the launcher's own complaint names
    # neither the value nor the variable: reject it where the variable is still in hand.
    if width == 0 or height == 0:
        raise ValueError(f"Invalid CAMOUFOX_VIEWPORT={raw!r}; both dimensions must be > 0")
    return width, height
