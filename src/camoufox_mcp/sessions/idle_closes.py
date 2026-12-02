"""What an idle close owes a profile's next call, kept after its Session is gone."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from camoufox_mcp.sessions.init_options import SessionInitOptions

# Profiles remembered at once. Each entry is a few hundred bytes; the bound only stops a
# daemon serving throwaway names from keeping 1 per name forever. Past it, the oldest
# close is forgotten: that profile relaunches with the defaults and without the note.
MAX_REMEMBERED_IDLE_CLOSES = 1024


@dataclass
class _Owed:
    idle_s: float | None
    opts: SessionInitOptions | None


class IdleCloses:
    """Per profile closed for inactivity: the one-shot note and the options to relaunch with.

    The server, not the agent, chose to close that browser, so the agent must find it as
    it left it: same creation options (fingerprint, locale, window, blocking) and a word
    that its tabs were reset. Both debts are settled independently: the note by the
    first result that carries it, the options by the first launch that succeeds.
    """

    def __init__(self, capacity: int = MAX_REMEMBERED_IDLE_CLOSES) -> None:
        self._capacity = capacity
        self._owed: dict[str, _Owed] = {}

    def remember(self, profile: str, idle_s: float, opts: SessionInitOptions) -> None:
        """``profile`` was closed after ``idle_s`` idle seconds, launched with ``opts``."""
        self._owed.pop(profile, None)
        self._owed[profile] = _Owed(idle_s, opts)
        while len(self._owed) > self._capacity:
            del self._owed[next(iter(self._owed))]

    def forget(self, profile: str) -> None:
        """Drop both debts: the agent closed the profile itself, or it went at shutdown."""
        self._owed.pop(profile, None)

    def take_note(self, profile: str) -> float | None:
        """The idle seconds to report, once; ``None`` when nothing is owed."""
        owed = self._owed.get(profile)
        if owed is None:
            return None
        idle_s, owed.idle_s = owed.idle_s, None
        self._settle(profile, owed)
        return idle_s

    def options(self, profile: str) -> SessionInitOptions | None:
        """The creation options ``profile`` was closed with, until it has relaunched."""
        owed = self._owed.get(profile)
        return None if owed is None else owed.opts

    def relaunched(self, profile: str) -> None:
        """``profile`` has a browser again: its options were spent on it."""
        owed = self._owed.get(profile)
        if owed is not None:
            owed.opts = None
            self._settle(profile, owed)

    def _settle(self, profile: str, owed: _Owed) -> None:
        if owed.idle_s is None and owed.opts is None:
            del self._owed[profile]
