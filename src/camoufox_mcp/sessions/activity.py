"""Per-profile activity: when a profile was last used, and how many calls hold it now.

The daemon-wide ``ActivityState`` decides when the whole process may exit; this is the
same bookkeeping one level finer, for the idle close of a single profile's browser.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable


@dataclass
class _Stamp:
    last: float
    inflight: int = 0


class ProfileActivity:
    """Last-use stamps and in-flight counters, keyed by profile name.

    ``clock`` must be the monotonic clock the idle reaper and its suspend detector read,
    or an idle duration would compare 2 unrelated timelines.
    """

    def __init__(self, clock: Callable[[], float]) -> None:
        self._clock = clock
        self._stamps: dict[str, _Stamp] = {}

    def touch(self, profile: str) -> None:
        """Stamp ``profile`` as used now, without changing its in-flight count."""
        stamp = self._stamps.get(profile)
        if stamp is None:
            self._stamps[profile] = _Stamp(last=self._clock())
            return
        stamp.last = self._clock()

    def enter(self, profile: str) -> None:
        """A call on ``profile`` starts: stamp it and count it in flight."""
        self.touch(profile)
        self._stamps[profile].inflight += 1

    def leave(self, profile: str, *, keep: bool) -> None:
        """A call on ``profile`` ends: stamp it, and forget it once idle unless ``keep``.

        ``keep`` is whether the profile still has a live browser. A name that never got
        one (a refused name, a close) is dropped with its last call, so a long-lived
        daemon does not keep a stamp for every name it was ever handed.
        """
        stamp = self._stamps.get(profile)
        if stamp is None:
            return
        stamp.inflight = max(0, stamp.inflight - 1)
        stamp.last = self._clock()
        if not keep and stamp.inflight == 0:
            del self._stamps[profile]

    def discard(self, profile: str) -> None:
        """Forget ``profile`` unless a call still holds it."""
        stamp = self._stamps.get(profile)
        if stamp is not None and stamp.inflight == 0:
            del self._stamps[profile]

    def idle_for(self, profile: str) -> float | None:
        """Seconds since ``profile`` was last used; ``None`` while a call holds it.

        A profile with no stamp starts counting now rather than reading as idle forever
        or never: being asked about it is the first evidence it exists.
        """
        stamp = self._stamps.get(profile)
        if stamp is None:
            self.touch(profile)
            return 0.0
        if stamp.inflight:
            return None
        return self._clock() - stamp.last

    def restamp_all(self) -> None:
        """Count every profile as used now: what a detected suspend calls for."""
        now = self._clock()
        for stamp in self._stamps.values():
            stamp.last = now
