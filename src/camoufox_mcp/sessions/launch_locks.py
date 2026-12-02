"""The per-profile launch locks, each dropped the moment nobody holds or awaits it."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import AsyncIterator


@dataclass
class _Entry:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    users: int = 0


class LaunchLocks:
    """One ``asyncio.Lock`` per profile name, serialising its launch and its idle close.

    Per profile, never process-wide: a cold Camoufox launch takes seconds, and a single
    shared lock made every other client's first call queue behind it, which in daemon
    mode is every client the process serves. Two launches may now overlap. Each one
    still gets a private environment copy (:meth:`ServerConfig.launch_env`), which is
    what keeps a ``headless='virtual'`` launch's throwaway ``DISPLAY`` inside that launch
    instead of repointing the whole process at a 1x1 X server.

    An entry counts its users, holder and waiters alike, and goes once the count is
    back to 0, so a long-lived daemon does not keep a lock for every profile name it
    has ever served. ``Lock.locked()`` cannot tell that moment: ``release()`` clears it
    before the waiter it wakes has run, and a lock dropped in that gap would hand the
    next caller a fresh lock to launch beside that waiter, into ProfileInUseError.
    """

    def __init__(self) -> None:
        self._entries: dict[str, _Entry] = {}

    @asynccontextmanager
    async def hold(self, profile: str) -> AsyncIterator[None]:
        """Hold ``profile``'s lock for the ``async with`` body, waiting for it first."""
        entry = self._entries.get(profile)
        if entry is None:
            entry = self._entries[profile] = _Entry()
        entry.users += 1
        try:
            async with entry.lock:
                yield
        finally:
            entry.users -= 1
            if entry.users == 0:
                del self._entries[profile]

    def __len__(self) -> int:
        """Number of profiles whose lock is held or awaited right now."""
        return len(self._entries)
