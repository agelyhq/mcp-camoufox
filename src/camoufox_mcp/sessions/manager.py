from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING

from filelock import FileLock, Timeout

from camoufox_mcp.profile_name import validate_profile
from camoufox_mcp.sessions.activity import ProfileActivity
from camoufox_mcp.sessions.errors import ProfileInUseError
from camoufox_mcp.sessions.idle_closes import IdleCloses
from camoufox_mcp.sessions.init_options import SessionInitOptions
from camoufox_mcp.sessions.launch_locks import LaunchLocks
from camoufox_mcp.sessions.session import Session

if TYPE_CHECKING:
    from collections.abc import Callable

    from camoufox_mcp.config import ServerConfig

logger = logging.getLogger(__name__)

# ``reason`` handed to the close observer. A tool-driven close is by far the common
# case: measured over the production logs, 147 of 159 profiles ended on an explicit
# ``close_session`` call, which is exactly why a marker emitted only from
# ``shutdown()`` was never observed once.
CLOSE_REASON_TOOL = "close_session"
CLOSE_REASON_SHUTDOWN = "shutdown"
CLOSE_REASON_IDLE = "idle"


class SessionManager:
    """Owns the live sessions keyed by profile name and their cross-process locks.

    ``on_closed(profile, reason)`` is notified whenever a browser goes away. It is a
    plain observer so this class stays about lifecycle: what a closure is worth
    recording, and in which schema, belongs to whoever composed the server.

    It also keeps each profile's activity (:class:`ProfileActivity`, stamped by every
    tool call through :meth:`call_started` / :meth:`call_ended`) and closes the idle
    ones on request (:meth:`close_idle`). ``clock`` is that activity's monotonic clock,
    injectable so the idle rule can be driven on fake time.
    """

    def __init__(
        self,
        config: ServerConfig,
        on_closed: Callable[[str, str], None] | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._config = config
        self._on_closed = on_closed
        self._sessions: dict[str, Session] = {}
        self._locks: dict[str, FileLock] = {}
        self._launch_locks = LaunchLocks()
        self._activity = ProfileActivity(clock)
        self._idle_closes = IdleCloses()

    async def get_or_create(self, profile: str, opts: SessionInitOptions | None = None) -> Session:
        """Return the active session for ``profile`` or lazily create one.

        ``opts`` shapes the browser at creation only and is ignored when the profile
        is already active; ``None`` means :meth:`relaunch_options`. Raises
        :class:`ProfileInUseError` if the profile is locked by another OS process.

        This is the single point where a profile name becomes a filesystem path (the
        lock below, then ``ensure_profile_dir`` inside ``Session.create``), so the
        name is validated here, before either path is built. Raises
        :class:`InvalidProfileNameError` for anything that is not a safe token.
        """
        validate_profile(profile)

        existing = self._sessions.get(profile)
        if existing is not None:
            return existing

        async with self._launch_locks.hold(profile):
            existing = self._sessions.get(profile)
            if existing is not None:
                return existing

            lock = self._acquire_lock(profile)
            try:
                session = await Session.create(
                    config=self._config,
                    profile=profile,
                    opts=opts or self.relaunch_options(profile),
                )
            except BaseException:
                lock.release()
                raise

            self._sessions[profile] = session
            self._locks[profile] = lock
            self._idle_closes.relaunched(profile)
            self._activity.touch(profile)
            return session

    def relaunch_options(self, profile: str) -> SessionInitOptions:
        """The creation options ``profile``'s next launch starts from.

        Those it was launched with when the idle close took its browser, so a relaunch
        the agent did not ask for keeps the fingerprint, locale and window the site
        already saw; the server-wide defaults otherwise. A caller naming options of its
        own (``navigate``) overrides these field by field.
        """
        remembered = self._idle_closes.options(profile)
        if remembered is not None:
            return remembered
        return SessionInitOptions.resolve(self._config.session_defaults)

    def get(self, profile: str) -> Session | None:
        return self._sessions.get(profile)

    def list_sessions(self) -> list[Session]:
        return list(self._sessions.values())

    def active_count(self) -> int:
        """Number of live sessions, used by the daemon /health route and TTL watchdog."""
        return len(self._sessions)

    async def close_session(self, profile: str, *, reason: str = CLOSE_REASON_TOOL) -> None:
        """Close the browser for ``profile`` and release its lock. Idempotent.

        The persistent profile directory is preserved on disk for reuse.

        Every closure the server performs passes through here, so this is also where
        the close observer is notified, with ``reason`` naming the trigger. It runs in
        a ``finally`` and after the lock release, so a browser that fails to shut down
        cleanly still leaves a record.
        """
        idle_s = self._activity.idle_for(profile) if reason == CLOSE_REASON_IDLE else None
        session = self._sessions.pop(profile, None)
        lock = self._locks.pop(profile, None)
        self._remember_close(profile, reason, idle_s, session)
        try:
            if session is not None:
                await session.close()
        finally:
            if lock is not None:
                lock.release()
            self._activity.discard(profile)
            if session is not None:
                self._notify_closed(profile, reason)

    def call_started(self, profile: object) -> None:
        """A tool call on ``profile`` begins: it is in use until :meth:`call_ended`."""
        if isinstance(profile, str):
            self._activity.enter(profile)

    def call_ended(self, profile: object) -> None:
        """A tool call on ``profile`` is over: its idle time counts from now."""
        if isinstance(profile, str):
            self._activity.leave(profile, keep=profile in self._sessions)

    def forgive_suspend(self) -> None:
        """Count every profile as used now, so time spent suspended is not idleness."""
        self._activity.restamp_all()

    def take_idle_close(self, profile: object) -> float | None:
        """The idle seconds ``profile`` was closed after, once; ``None`` otherwise.

        Consumed by the first caller, so only the first result after the relaunch
        carries the news that the tabs were reset. Nothing is taken while the profile
        has no browser: the news is about a relaunch, and none happened yet.
        """
        if not isinstance(profile, str) or profile not in self._sessions:
            return None
        return self._idle_closes.take_note(profile)

    def launch_lock_count(self) -> int:
        """Profiles whose launch lock is held or awaited now; 0 once all is quiet."""
        return len(self._launch_locks)

    async def close_idle(self, ttl_s: float) -> list[str]:
        """Close every profile unused for more than ``ttl_s`` seconds; the ones closed.

        A profile with a call in flight, or created with ``keep_alive``, is never closed.
        """
        closed = []
        for profile in list(self._sessions):
            if await self._close_if_idle(profile, ttl_s):
                logger.info("Closed session %s: idle for more than %ss", profile, ttl_s)
                closed.append(profile)
        return closed

    async def shutdown(self) -> None:
        """Close every live session. Only reached when the process exits gracefully."""
        for profile in list(self._sessions):
            try:
                await self.close_session(profile, reason=CLOSE_REASON_SHUTDOWN)
            except Exception:
                logger.warning("Failed to close session %s during shutdown", profile, exc_info=True)

    async def _close_if_idle(self, profile: str, ttl_s: float) -> bool:
        """Close ``profile`` if it is idle, under its launch lock.

        The lock is what makes a call arriving mid-close wait and then relaunch: the
        close releases the profile's file lock only at its end, so a launch racing it
        would otherwise be refused as ProfileInUseError. The check and the pop at the
        top of :meth:`close_session` run with no ``await`` between them, so a call
        cannot start in that gap either.
        """
        async with self._launch_locks.hold(profile):
            if not self._is_idle(profile, ttl_s):
                return False
            await self.close_session(profile, reason=CLOSE_REASON_IDLE)
            return True

    def _is_idle(self, profile: str, ttl_s: float) -> bool:
        session = self._sessions.get(profile)
        if session is None or session.init_options.keep_alive:
            return False
        idle_s = self._activity.idle_for(profile)
        return idle_s is not None and idle_s > ttl_s

    def _remember_close(
        self, profile: str, reason: str, idle_s: float | None, session: Session | None
    ) -> None:
        """Keep what the next call is owed: only an idle close is news to it."""
        if reason == CLOSE_REASON_IDLE and idle_s is not None and session is not None:
            self._idle_closes.remember(profile, idle_s, session.init_options)
        else:
            self._idle_closes.forget(profile)

    def _notify_closed(self, profile: str, reason: str) -> None:
        """Tell the observer a browser is gone. Best effort: closing must not fail."""
        if self._on_closed is None:
            return
        try:
            self._on_closed(profile, reason)
        except Exception:
            logger.debug("close observer failed for %s", profile, exc_info=True)

    def _acquire_lock(self, profile: str) -> FileLock:
        self._config.ensure_profiles_dir()
        lock = FileLock(str(self._config.profiles_dir / f"{profile}.lock"))
        try:
            lock.acquire(timeout=0)
        except Timeout as exc:
            raise ProfileInUseError(profile) from exc
        return lock
