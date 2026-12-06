"""Deleting a profile directory once it has gone unused for its retention period.

The clock starts at the profile's last use, never at its creation: a profile signed in
months ago and used yesterday is not old. Retention ``0`` deletes a profile as soon as
its browser closes, ``N`` once it has gone ``N`` days unused, ``-1`` never. The rule
itself is in ``retention_policy.py``.

Deletion is the one irreversible thing this server does, so a profile is only touched
under both of its locks: the in-process launch lock (a ``navigate`` arriving meanwhile
waits, then launches a fresh profile) and the cross-process file lock (a profile another
process runs is skipped). The file lock is taken only for a profile that looks due or
unstamped, so a sweep never makes another process's launch of a kept profile fail. A
profile open in this process is never deleted, only stamped, and unreadable metadata
keeps its profile untouched.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from camoufox_mcp.profile_name import is_valid_profile
from camoufox_mcp.sessions.profile_lock import try_lock_profile
from camoufox_mcp.sessions.profile_trash import ProfileTrash, is_real_dir
from camoufox_mcp.sessions.retention_policy import SECONDS_PER_DAY, due_reason, effective_days
from camoufox_mcp.sessions.retention_store import (
    ProfileMeta,
    RetentionStore,
    UnreadableMetadataError,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from camoufox_mcp.config import ServerConfig
    from camoufox_mcp.sessions.launch_locks import LaunchLocks

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ProfileDeletion:
    """A profile directory just deleted.

    ``retention_days`` is the choice the profile had stored (``None``: the server
    default), so a relaunch the agent did not ask for can keep it. ``trashed`` is where
    the directory waits for its removal.
    """

    profile: str
    reason: str
    unused_days: float
    retention_days: int | None
    trashed: Path | None = field(default=None, compare=False, repr=False)


@dataclass(frozen=True)
class ProfileReview:
    """What 1 review of a profile did: the ``deletion`` it made, if any.

    ``failed`` says the review raised: it was logged, the profile is still on disk and
    the next sweep reviews it again. A close reports it rather than "preserved".
    """

    deletion: ProfileDeletion | None = None
    failed: bool = False


class ProfileRetention:
    """Stamps each profile's last use, stores its retention, deletes it once due.

    ``is_open`` answers whether this process runs ``profile``'s browser now; ``wall`` is
    the wall clock the stamps are written with, injectable so days can pass in a test.
    ``on_deleted`` is told of every deletion, best effort, like the close observer.

    A profile's last use is the latest of 3 records: its stamp on disk, the last stamp
    this process attempted (kept in memory, so a write that failed, on a full disk say,
    never ages a profile just used), and its telemetry log's mtime, which every version
    of this server appends to on each tool call, including those that predate stamps.
    """

    def __init__(
        self,
        config: ServerConfig,
        launch_locks: LaunchLocks,
        is_open: Callable[[str], bool],
        *,
        wall: Callable[[], float] = time.time,
        on_deleted: Callable[[ProfileDeletion], None] | None = None,
    ) -> None:
        self._config = config
        self._launch_locks = launch_locks
        self._is_open = is_open
        self._wall = wall
        self._on_deleted = on_deleted
        self._store = RetentionStore(config.data_dir)
        self._trash = ProfileTrash(config.profiles_dir)
        self._used: dict[str, float] = {}

    def stamp(self, profile: str, *, restore: int | None = None) -> None:
        """Record a use of ``profile`` now, best effort; the caller holds its file lock.

        ``restore`` re-applies a retention an idle close's deletion took with it. A
        failed write is logged: a stamp is never worth a failed launch or close, and the
        use still counts through the in-memory record. Unreadable metadata is left as it
        is, so a stored ``-1`` is never overwritten by the server default.
        """
        now = self._wall()
        self._used[profile] = now
        try:
            days = restore
            if days is None:
                current = self._store.read(profile)
                days = None if current is None else current.retention_days
            self._store.write(profile, ProfileMeta(days, now, self._default))
        except UnreadableMetadataError as exc:
            logger.warning("%s; left untouched, the profile is kept", exc)
        except OSError:
            logger.warning("Failed to stamp the last use of %s", profile, exc_info=True)

    def choose(self, profile: str, retention_days: int) -> None:
        """Store ``retention_days`` for ``profile``; the caller holds its file lock.

        Unlike a stamp this was asked for, so a failed write raises; and it replaces
        unreadable metadata, being the explicit choice that file was kept waiting for.
        """
        now = self._wall()
        self._used[profile] = now
        self._store.write(profile, ProfileMeta(retention_days, now, self._default))

    async def review(self, profile: str, *, lock_held: bool = False) -> ProfileReview:
        """Delete ``profile`` if it is due; what was done. Never raises.

        An open profile is stamped instead, and one never stamped (it predates this
        feature) gets its first stamp: its retention counts from now, never from a
        past nobody recorded. ``lock_held`` says the caller already holds the launch
        lock, which is not reentrant (the idle close). A failure is logged and the
        profile is retried at the next sweep: it never surfaces in a tool result.
        """
        try:
            if lock_held:
                deletion = self._review_locked(profile)
            else:
                async with self._launch_locks.hold(profile):
                    deletion = self._review_locked(profile)
        except Exception:
            logger.warning(
                "Retention review of %s failed; retried next sweep", profile, exc_info=True
            )
            return ProfileReview(failed=True)
        if deletion is not None:
            self._notify(deletion)
        return ProfileReview(deletion)

    async def sweep(self) -> list[ProfileDeletion]:
        """Review every profile on disk, then purge the trash; the deletions made."""
        deleted = []
        for profile in self._known_profiles():
            # Each review is synchronous disk work: yield between them, so a data dir
            # of hundreds of profiles never holds the event loop for the whole pass.
            await asyncio.sleep(0)
            review = await self.review(profile)
            if review.deletion is not None:
                deleted.append(review.deletion)
        await self._trash.purge()
        return deleted

    async def purge(self, review: ProfileReview) -> None:
        """Remove the directory ``review`` deleted from the trash, bounded; a failure waits a sweep.

        Called once the launch lock is released: the trash entry no longer bears the
        profile's name, so a relaunch need not wait for it.
        """
        deletion = review.deletion
        if deletion is not None and deletion.trashed is not None:
            await self._trash.purge_entry(deletion.trashed)

    @property
    def _default(self) -> int:
        return self._config.profile_retention_days

    def _review_locked(self, profile: str) -> ProfileDeletion | None:
        if self._is_open(profile):
            self.stamp(profile)
            return None
        if not self._may_act(profile):
            return None
        lock = try_lock_profile(self._config.ensure_profiles_dir(), profile)
        if lock is None:
            return None
        try:
            return self._dispose_if_due(profile)
        finally:
            lock.release()

    def _may_act(self, profile: str) -> bool:
        """Whether ``profile`` may need a write or a deletion, read without its file lock.

        The metadata is replaced atomically, so this read is whole; it is read again
        under the lock before anything is done. A kept profile is never locked by a
        sweep, so the sweep never refuses another process's launch of it.
        """
        profile_dir = self._config.profiles_dir / profile
        if not is_real_dir(profile_dir):
            return not profile_dir.is_symlink() and not profile_dir.exists()
        try:
            meta = self._store.read(profile)
        except UnreadableMetadataError as exc:
            logger.warning("%s; the profile is kept", exc)
            return False
        return meta is None or self._due(profile, meta, self._wall()) is not None

    def _dispose_if_due(self, profile: str) -> ProfileDeletion | None:
        profile_dir = self._config.profiles_dir / profile
        if not is_real_dir(profile_dir):
            if not profile_dir.is_symlink() and not profile_dir.exists():
                self._store.remove(profile)  # metadata whose profile is gone
            return None
        try:
            meta = self._store.read(profile)
        except UnreadableMetadataError as exc:
            logger.warning("%s; the profile is kept", exc)
            return None
        if meta is None:
            self.stamp(profile)
            return None
        now = self._wall()
        reason = self._due(profile, meta, now)
        if reason is None:
            return None
        trashed = self._trash.take(profile_dir)
        self._store.remove(profile)
        self._used.pop(profile, None)
        unused_s = max(0.0, now - self._last_used(profile, meta))
        unused_days = round(unused_s / SECONDS_PER_DAY, 1)
        logger.info("Deleted profile %s (%s, unused for %s days)", profile, reason, unused_days)
        return ProfileDeletion(profile, reason, unused_days, meta.retention_days, trashed)

    def _due(self, profile: str, meta: ProfileMeta, now: float) -> str | None:
        """Why ``meta``'s profile must go now, or ``None`` to keep it."""
        days = effective_days(meta, self._default)
        return due_reason(days, self._last_used(profile, meta), now)

    def _last_used(self, profile: str, meta: ProfileMeta) -> float:
        """The latest of the stamp on disk, this process's last stamp and the log's mtime."""
        return max(meta.last_used, self._used.get(profile, 0.0), self._logged_at(profile))

    def _logged_at(self, profile: str) -> float:
        """When a tool call on ``profile`` was last logged; 0 with no log.

        Any other failure to read it raises, so the review keeps the profile.
        """
        try:
            return (self._config.logs_dir / f"{profile}.jsonl").stat().st_mtime
        except FileNotFoundError:
            return 0.0

    def _known_profiles(self) -> list[str]:
        """Valid names of real directories under ``profiles/``, plus those with metadata."""
        names = set(self._store.names())
        try:
            entries = list(self._config.profiles_dir.iterdir())
        except FileNotFoundError:
            entries = []
        names.update(e.name for e in entries if is_valid_profile(e.name) and is_real_dir(e))
        return sorted(names)

    def _notify(self, deletion: ProfileDeletion) -> None:
        if self._on_deleted is None:
            return
        try:
            self._on_deleted(deletion)
        except Exception:
            logger.debug("deletion observer failed for %s", deletion.profile, exc_info=True)
