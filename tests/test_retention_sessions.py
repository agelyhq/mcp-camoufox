"""Retention around real browsers, on injected clocks.

What a disk-only test cannot show: the stamps a launch and a close write, a profile open
in this process surviving any age, and the idle close deleting a retention-0 profile
while a call races it. The ``SessionManager`` gets fake monotonic and wall clocks; the
browser is real.
"""

from __future__ import annotations

import asyncio
import errno
from typing import TYPE_CHECKING

import pytest

from camoufox_mcp.config import ServerConfig
from camoufox_mcp.sessions import SessionManager
from camoufox_mcp.sessions.close_outcome import CloseOutcome
from camoufox_mcp.sessions.errors import ProfileClosedError
from camoufox_mcp.sessions.idle_closes import IdleCloseNote
from camoufox_mcp.sessions.profile_retention import ProfileDeletion
from camoufox_mcp.sessions.retention_policy import SECONDS_PER_DAY
from camoufox_mcp.sessions.retention_store import META_DIR_NAME, ProfileMeta, RetentionStore
from tests.fake_clocks import Clocks
from tests.helpers import isolate_camoufox_env
from tests.waits import poll_until

if TYPE_CHECKING:
    from collections.abc import AsyncIterator
    from pathlib import Path

PROFILE = "retention_live"
TTL_S = 60
DAY = SECONDS_PER_DAY
MARKER = "left-by-the-old-profile"
# The server default every metadata file written here records.
DEFAULT_DAYS = 2


class _Harness:
    def __init__(self, config: ServerConfig) -> None:
        self.config = config
        self.clock = Clocks()
        self.deleted: list[ProfileDeletion] = []
        self.store = RetentionStore(config.data_dir)
        self.manager = SessionManager(
            config,
            clock=lambda: self.clock.mono,
            wall=lambda: self.clock.wall,
            on_deleted=self.deleted.append,
        )

    def mark(self) -> Path:
        """A file in the live profile directory, to tell the old directory from a fresh one."""
        marker = self.config.profiles_dir / PROFILE / MARKER
        marker.write_text("old")
        return marker


@pytest.fixture
async def harness(monkeypatch: pytest.MonkeyPatch, data_dir: Path) -> AsyncIterator[_Harness]:
    isolate_camoufox_env(monkeypatch, data_dir)
    built = _Harness(ServerConfig.from_env())
    try:
        yield built
    finally:
        await built.manager.shutdown()


async def test_launch_and_close_stamp_the_last_use(harness: _Harness) -> None:
    """The clock starts at the close: N days after it, and not after the launch."""
    manager, clock = harness.manager, harness.clock
    await manager.get_or_create(PROFILE)
    assert harness.store.read(PROFILE) == ProfileMeta(None, clock.wall, DEFAULT_DAYS)

    clock.advance(10 * DAY)
    assert await manager.close_session(PROFILE) is CloseOutcome.KEPT
    closed_at = clock.wall
    assert harness.store.read(PROFILE) == ProfileMeta(None, closed_at, DEFAULT_DAYS)

    clock.advance(2 * DAY - 60)
    assert await manager.sweep_profiles() == []
    clock.advance(61)
    assert [d.profile for d in await manager.sweep_profiles()] == [PROFILE]
    assert not (harness.config.profiles_dir / PROFILE).exists()


async def test_an_open_profile_is_never_deleted_and_each_sweep_restamps_it(
    harness: _Harness,
) -> None:
    """Even at retention 0 and 10 days old: a crash after it leaves a fresh stamp."""
    manager, clock = harness.manager, harness.clock
    await manager.get_or_create(PROFILE)
    manager.set_retention(PROFILE, 0)

    clock.advance(10 * DAY)
    assert await manager.sweep_profiles() == []

    assert (harness.config.profiles_dir / PROFILE).is_dir()
    assert harness.store.read(PROFILE) == ProfileMeta(0, clock.wall, DEFAULT_DAYS)


async def test_retention_0_is_deleted_at_an_explicit_close(harness: _Harness) -> None:
    manager = harness.manager
    await manager.get_or_create(PROFILE)
    manager.set_retention(PROFILE, 0)

    assert await manager.close_session(PROFILE) is CloseOutcome.DELETED

    assert not (harness.config.profiles_dir / PROFILE).exists()
    assert harness.store.read(PROFILE) is None
    assert harness.deleted == [ProfileDeletion(PROFILE, "retention_0", 0.0, 0)]


async def test_retention_0_is_deleted_at_an_idle_close_and_the_relaunch_says_so(
    harness: _Harness,
) -> None:
    """The fresh profile keeps the retention the agent chose; the note says it is fresh."""
    manager, clock = harness.manager, harness.clock
    await manager.get_or_create(PROFILE)
    manager.set_retention(PROFILE, 0)
    marker = harness.mark()
    clock.advance(TTL_S + 1)

    assert await manager.close_idle(TTL_S) == [PROFILE]
    assert not (harness.config.profiles_dir / PROFILE).exists()
    assert manager.launch_lock_count() == 0

    await manager.get_or_create(PROFILE)
    assert not marker.exists()
    assert manager.take_idle_close(PROFILE) == IdleCloseNote(TTL_S + 1, profile_deleted=True)
    assert harness.store.read(PROFILE) == ProfileMeta(0, clock.wall, DEFAULT_DAYS)


async def test_a_launch_racing_an_idle_deletion_waits_and_starts_fresh(harness: _Harness) -> None:
    """Never refused, never inside a half-deleted directory: it waits for the launch lock."""
    manager, clock = harness.manager, harness.clock
    old = await manager.get_or_create(PROFILE)
    manager.set_retention(PROFILE, 0)
    marker = harness.mark()
    clock.advance(TTL_S + 1)

    closing = asyncio.ensure_future(manager.close_idle(TTL_S))

    async def current() -> object:
        return manager.get(PROFILE)

    _, popped = await poll_until(current, lambda session: session is None, interval=0)
    assert popped, "the close never took the session"
    assert not closing.done(), "the close finished before the launch could race it"

    fresh = await manager.get_or_create(PROFILE)

    assert fresh is not old
    assert await closing == [PROFILE]
    assert not marker.exists(), "the relaunch ran in the old directory"
    assert (harness.config.profiles_dir / PROFILE).is_dir()
    assert [d.profile for d in harness.deleted] == [PROFILE]


async def test_retention_is_only_set_on_an_open_profile(harness: _Harness) -> None:
    """Only the holder of a profile's lock writes its metadata."""
    with pytest.raises(ProfileClosedError):
        harness.manager.set_retention(PROFILE, -1)
    assert harness.store.read(PROFILE) is None


async def test_retention_0_is_deleted_at_shutdown(harness: _Harness) -> None:
    """A graceful exit is a close like any other: nothing waits for the next start."""
    manager = harness.manager
    await manager.get_or_create(PROFILE)
    manager.set_retention(PROFILE, 0)

    await manager.shutdown()

    assert not (harness.config.profiles_dir / PROFILE).exists()
    assert harness.store.read(PROFILE) is None
    assert harness.deleted == [ProfileDeletion(PROFILE, "retention_0", 0.0, 0)]


async def test_a_use_counts_even_when_its_stamp_cannot_be_written(
    harness: _Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A full disk fails every stamp: the close must not judge the profile by the launch's."""
    manager, clock = harness.manager, harness.clock
    await manager.get_or_create(PROFILE)

    def full_disk(_store: RetentionStore, _profile: str, _meta: ProfileMeta) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(RetentionStore, "write", full_disk)
    clock.advance(3 * DAY)
    assert await manager.sweep_profiles() == []
    assert await manager.close_session(PROFILE) is CloseOutcome.KEPT

    assert (harness.config.profiles_dir / PROFILE).is_dir()
    assert harness.deleted == []


async def test_unreadable_metadata_survives_a_launch_a_close_and_sweeps(
    harness: _Harness,
) -> None:
    """It may have held -1: never overwritten by a stamp, only by an explicit choice."""
    manager, clock = harness.manager, harness.clock
    meta_file = harness.config.data_dir / META_DIR_NAME / f"{PROFILE}.json"
    meta_file.parent.mkdir(mode=0o700, parents=True)
    meta_file.write_bytes(b"")

    await manager.get_or_create(PROFILE)
    clock.advance(10 * DAY)
    assert await manager.sweep_profiles() == []
    assert await manager.close_session(PROFILE) is CloseOutcome.KEPT
    clock.advance(10 * DAY)
    assert await manager.sweep_profiles() == []

    assert meta_file.read_bytes() == b""
    assert (harness.config.profiles_dir / PROFILE).is_dir()

    await manager.get_or_create(PROFILE)
    manager.set_retention(PROFILE, -1)
    assert harness.store.read(PROFILE) == ProfileMeta(-1, clock.wall, DEFAULT_DAYS)
