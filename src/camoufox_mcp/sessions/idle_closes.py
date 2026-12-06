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


@dataclass(frozen=True)
class IdleCloseNote:
    """What the first result after an idle close tells the agent.

    ``profile_deleted``: the close also deleted the profile directory (retention 0), so
    the relaunch is a fresh profile, signed out of everything.
    """

    idle_s: float
    profile_deleted: bool = False


@dataclass
class _Owed:
    idle_s: float | None
    opts: SessionInitOptions | None
    profile_deleted: bool = False
    # The retention the deleted profile had chosen, re-applied by the relaunch.
    retention_days: int | None = None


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

    def deleted(self, profile: str, retention_days: int | None) -> None:
        """The idle close of ``profile`` also deleted its directory."""
        owed = self._owed.get(profile)
        if owed is not None:
            owed.profile_deleted = True
            owed.retention_days = retention_days

    def forget(self, profile: str) -> None:
        """Drop both debts: the agent closed the profile itself, or it went at shutdown."""
        self._owed.pop(profile, None)

    def take_note(self, profile: str) -> IdleCloseNote | None:
        """The note to report, once; ``None`` when nothing is owed."""
        owed = self._owed.get(profile)
        if owed is None or owed.idle_s is None:
            return None
        note = IdleCloseNote(owed.idle_s, owed.profile_deleted)
        owed.idle_s = None
        self._settle(profile, owed)
        return note

    def options(self, profile: str) -> SessionInitOptions | None:
        """The creation options ``profile`` was closed with, until it has relaunched."""
        owed = self._owed.get(profile)
        return None if owed is None else owed.opts

    def relaunched(self, profile: str) -> int | None:
        """``profile`` has a browser again: its options were spent on it.

        Returns the retention its deleted directory had chosen, for the fresh one.
        """
        owed = self._owed.get(profile)
        if owed is None:
            return None
        retention_days = owed.retention_days
        owed.opts = None
        owed.retention_days = None
        self._settle(profile, owed)
        return retention_days

    def _settle(self, profile: str, owed: _Owed) -> None:
        if owed.idle_s is None and owed.opts is None:
            del self._owed[profile]
