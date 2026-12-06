"""Retention fails safe: every doubt keeps the profile.

Unreadable metadata, 2 servers sharing 1 data dir with different defaults, a server old
enough to write no stamp, a sweep crossing another process's launch, a pass that fails:
none of them may cost a profile it should have kept. Also the periodic task itself,
driven on an injected sleep. All on the disk-only harness of ``tests/retention_harness.py``.
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import TYPE_CHECKING

import pytest

from camoufox_mcp.background import stop_task
from camoufox_mcp.sessions.profile_retention import ProfileDeletion
from camoufox_mcp.sessions.profile_sweeper import sweep_profiles
from camoufox_mcp.sessions.retention_policy import SECONDS_PER_DAY
from camoufox_mcp.sessions.retention_store import META_DIR_NAME, UnreadableMetadataError
from tests.retention_harness import SweepHarness, sweep_harness
from tests.waits import poll_until

if TYPE_CHECKING:
    from pathlib import Path

DAY = SECONDS_PER_DAY
INTERVAL_S = 1.0
UNREADABLE = {
    "garbage": b"\x00\xffnot json",
    "truncated": b"",
    "invalid": b'{"retention_days": -5, "default_days": 2, "last_used": "x"}',
}


@pytest.fixture
def harness(monkeypatch: pytest.MonkeyPatch, data_dir: Path) -> SweepHarness:
    return sweep_harness(monkeypatch, data_dir)


async def test_unreadable_metadata_keeps_its_profile_and_is_never_rewritten(
    harness: SweepHarness,
) -> None:
    """A truncated or corrupt file may have held -1: it reads as no answer, never as absent."""
    meta_dir = harness.config.data_dir / META_DIR_NAME
    for profile, payload in UNREADABLE.items():
        harness.seed(profile, stamp=False)
        meta_dir.mkdir(mode=0o700, exist_ok=True)
        (meta_dir / f"{profile}.json").write_bytes(payload)

    for _ in range(3):
        harness.clock.advance(365 * DAY)
        assert await harness.sweep() == []

    for profile, payload in UNREADABLE.items():
        assert (harness.config.profiles_dir / profile).is_dir()
        assert (meta_dir / f"{profile}.json").read_bytes() == payload
        with pytest.raises(UnreadableMetadataError):
            harness.store.read(profile)
        assert not (harness.config.profiles_dir / f"{profile}.lock").exists()


async def test_a_never_default_in_one_server_protects_from_another(
    monkeypatch: pytest.MonkeyPatch, data_dir: Path
) -> None:
    """2 servers on 1 data dir: the one defaulting to 2 days keeps what the -1 one used."""
    keeper = sweep_harness(monkeypatch, data_dir, CAMOUFOX_PROFILE_RETENTION_DAYS="-1")
    keeper.seed("bank")
    sweeper = sweep_harness(monkeypatch, data_dir, keeper.clock)
    sweeper.seed("scratch")

    keeper.clock.advance(3 * DAY)
    assert await sweeper.sweep() == ["scratch"]
    assert (sweeper.config.profiles_dir / "bank").is_dir()


async def test_a_never_default_set_later_keeps_profiles_stamped_before(
    monkeypatch: pytest.MonkeyPatch, data_dir: Path
) -> None:
    """Setting CAMOUFOX_PROFILE_RETENTION_DAYS=-1 rescues what a 2-day server stamped."""
    before = sweep_harness(monkeypatch, data_dir)
    before.seed("signed_in")
    after = sweep_harness(monkeypatch, data_dir, before.clock, CAMOUFOX_PROFILE_RETENTION_DAYS="-1")
    before.clock.advance(365 * DAY)
    assert await after.sweep() == []


async def test_a_log_written_after_the_stamp_counts_as_a_use(harness: SweepHarness) -> None:
    """A pre-retention server stamps nothing but logs every call: that log keeps the profile."""
    harness.seed("shared")
    log = harness.config.logs_dir / "shared.jsonl"
    log.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    log.write_text("{}\n")
    used_at = harness.clock.wall + 1.5 * DAY
    os.utime(log, (used_at, used_at))

    harness.clock.advance(3 * DAY)
    assert await harness.sweep() == []

    harness.clock.advance(1 * DAY)
    assert await harness.sweep() == ["shared"]
    assert harness.deleted == [ProfileDeletion("shared", "expired", 2.5, None)]


async def test_a_sweep_never_locks_a_profile_it_keeps(harness: SweepHarness) -> None:
    """A launch elsewhere is refused while a lock is held: only a due profile is locked."""
    harness.seed("forever", -1)
    harness.seed("recent")
    harness.seed("due", 0)

    assert await harness.sweep() == ["due"]

    profiles = harness.config.profiles_dir
    assert not (profiles / "forever.lock").exists()
    assert not (profiles / "recent.lock").exists()
    assert (profiles / "due.lock").exists()


async def test_the_sweeper_sweeps_again_after_every_interval(harness: SweepHarness) -> None:
    """Each injected sleep moves 3 days on: a profile seeded after the first pass is stamped
    at the second and deleted at the third."""
    intervals: list[float] = []
    parked = asyncio.Event()

    async def fake_sleep(seconds: float) -> None:
        intervals.append(seconds)
        if len(intervals) == 1:
            harness.seed("later", stamp=False)
        harness.clock.advance(3 * DAY)
        if len(intervals) > 3:
            await parked.wait()

    task = asyncio.create_task(
        sweep_profiles(harness.manager, interval_s=INTERVAL_S, sleep=fake_sleep)
    )

    async def deleted() -> list[ProfileDeletion]:
        return harness.deleted

    try:
        _, swept = await poll_until(deleted, bool)
    finally:
        await stop_task(task)
    assert swept, f"the periodic pass never deleted the profile; sleeps: {intervals}"
    assert harness.deleted == [ProfileDeletion("later", "expired", 3.0, None)]
    assert not (harness.config.profiles_dir / "later").exists()
    assert set(intervals) == {INTERVAL_S}


class _FailingOnce:
    """Stands in for the ``SessionManager``: its first sweep raises."""

    def __init__(self) -> None:
        self.passes = 0

    async def sweep_profiles(self) -> list[ProfileDeletion]:
        self.passes += 1
        if self.passes == 1:
            raise OSError("the first pass failed")
        return []


async def test_a_failing_pass_is_logged_and_the_next_one_runs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    sessions = _FailingOnce()
    parked = asyncio.Event()

    async def fake_sleep(_seconds: float) -> None:
        if sessions.passes > 1:
            await parked.wait()

    caplog.set_level(logging.WARNING, logger="camoufox_mcp.sessions.profile_sweeper")
    task = asyncio.create_task(sweep_profiles(sessions, sleep=fake_sleep))  # type: ignore[arg-type]

    async def passes() -> int:
        return sessions.passes

    try:
        count, ran = await poll_until(passes, lambda n: n > 1)
    finally:
        await stop_task(task)
    assert ran, f"no pass after the failing one; passes: {count}"
    assert "Profile retention sweep failed" in caplog.text
