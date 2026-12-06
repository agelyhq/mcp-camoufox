"""The retention sweep over profile directories on disk, on an injected wall clock.

The harness (``tests/retention_harness.py``) seeds profiles as an earlier process would
have left them. The browser-driven cases live in ``tests/test_retention_sessions.py``;
the fail-safe cases (unreadable metadata, shared data dirs, the periodic task) in
``tests/test_retention_safety.py``.
"""

from __future__ import annotations

import logging
import os
from typing import TYPE_CHECKING

import pytest
from filelock import FileLock

from camoufox_mcp.background import start_profile_sweeper, stop_task
from camoufox_mcp.config import ServerConfig
from camoufox_mcp.sessions.profile_retention import ProfileDeletion
from camoufox_mcp.sessions.profile_trash import TRASH_DIR_NAME
from camoufox_mcp.sessions.retention_policy import SECONDS_PER_DAY
from tests.helpers import isolate_camoufox_env
from tests.retention_harness import SweepHarness, sweep_harness
from tests.waits import poll_until

if TYPE_CHECKING:
    from pathlib import Path

    from camoufox_mcp.sessions.retention_store import ProfileMeta

DAY = SECONDS_PER_DAY
MINUTE = 60


@pytest.fixture
def harness(monkeypatch: pytest.MonkeyPatch, data_dir: Path) -> SweepHarness:
    return sweep_harness(monkeypatch, data_dir)


async def test_a_profile_expires_only_past_its_days_since_last_use(harness: SweepHarness) -> None:
    """Kept at 2 days minus 1 minute, deleted past 2 days, with metadata and telemetry."""
    profile_dir = harness.seed("expiring")
    harness.clock.advance(2 * DAY - MINUTE)
    assert await harness.sweep() == []
    assert profile_dir.is_dir()

    harness.clock.advance(MINUTE + 1)
    assert await harness.sweep() == ["expiring"]

    assert not profile_dir.exists()
    assert harness.store.read("expiring") is None, "the metadata goes with the profile"
    assert harness.deleted == [ProfileDeletion("expiring", "expired", 2.0, None)]
    assert not list((harness.config.profiles_dir / TRASH_DIR_NAME).iterdir()), "trash purged"


async def test_a_stored_choice_overrides_the_server_default(harness: SweepHarness) -> None:
    """-1 is never deleted whatever the clock says; 5 outlives the default 2."""
    harness.seed("forever", -1)
    harness.seed("five", 5)
    harness.clock.advance(3 * DAY)
    assert await harness.sweep() == []

    harness.clock.advance(2 * DAY + 1)
    assert await harness.sweep() == ["five"]

    harness.clock.advance(3650 * DAY)
    assert await harness.sweep() == []
    assert (harness.config.profiles_dir / "forever").is_dir()


async def test_retention_0_left_behind_by_a_dead_process_goes_at_the_next_sweep(
    harness: SweepHarness,
) -> None:
    harness.seed("crashed", 0)
    assert await harness.sweep() == ["crashed"]
    assert harness.deleted[0].reason == "retention_0"


async def test_a_profile_with_no_stamp_gets_a_grace_period(harness: SweepHarness) -> None:
    """Pre-existing profiles count from the first sweep that sees them, never from before."""
    profile_dir = harness.seed("pre_existing", stamp=False)
    harness.clock.advance(365 * DAY)

    assert await harness.sweep() == []
    assert harness.store.read("pre_existing") == harness.meta()

    harness.clock.advance(2 * DAY - MINUTE)
    assert await harness.sweep() == []
    harness.clock.advance(MINUTE + 1)
    assert await harness.sweep() == ["pre_existing"]
    assert not profile_dir.exists()


async def test_the_server_default_applies_to_profiles_that_never_chose(
    monkeypatch: pytest.MonkeyPatch, data_dir: Path
) -> None:
    harness = sweep_harness(monkeypatch, data_dir, CAMOUFOX_PROFILE_RETENTION_DAYS="-1")
    harness.seed("default_never")
    harness.seed("chose_zero", 0)
    harness.clock.advance(3650 * DAY)
    assert await harness.sweep() == ["chose_zero"]


async def test_a_profile_locked_by_another_process_is_never_deleted(harness: SweepHarness) -> None:
    """The lock is per open file: holding it here is what another process holding it is."""
    profile_dir = harness.seed("locked", 0)
    lock = FileLock(str(harness.config.profiles_dir / "locked.lock"))
    lock.acquire(timeout=0)
    try:
        assert await harness.sweep() == []
        assert profile_dir.is_dir()
    finally:
        lock.release()
    assert await harness.sweep() == ["locked"]
    assert (harness.config.profiles_dir / "locked.lock").exists(), "a lock file is never deleted"


async def test_a_failed_deletion_is_retried_at_the_next_sweep(
    harness: SweepHarness, caplog: pytest.LogCaptureFixture
) -> None:
    """A trash that cannot be created fails the rename: logged, kept, retried, not raised."""
    profile_dir = harness.seed("retried", 0)
    blocker = harness.config.profiles_dir / TRASH_DIR_NAME
    blocker.write_text("not a directory")
    caplog.set_level(logging.WARNING, logger="camoufox_mcp.sessions.profile_retention")

    assert await harness.sweep() == []
    assert profile_dir.is_dir()
    assert harness.store.read("retried") is not None
    [warning] = [r for r in caplog.records if r.name == "camoufox_mcp.sessions.profile_retention"]
    assert warning.getMessage() == "Retention review of retried failed; retried next sweep"
    assert warning.exc_info is not None, "the warning carries the failure's traceback"
    assert harness.deleted == [], "a failed deletion is never reported as one"

    blocker.unlink()
    assert await harness.sweep() == ["retried"]


async def test_nothing_but_a_valid_profile_directory_is_ever_removed(
    harness: SweepHarness, tmp_path: Path
) -> None:
    """A symlinked profile, a lock file and an invalid name all survive a retention of 0."""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "precious").write_text("keep")
    profiles = harness.config.ensure_profiles_dir()
    os.symlink(outside, profiles / "linked", target_is_directory=True)
    harness.store.write("linked", harness.meta(0))
    (profiles / "plain.lock").write_text("")
    harness.store.write("plain.lock", harness.meta(0))
    (profiles / "_invalid").mkdir()

    assert await harness.sweep() == []

    assert (outside / "precious").read_text() == "keep"
    assert (profiles / "linked").is_symlink()
    assert (profiles / "plain.lock").is_file()
    assert (profiles / "_invalid").is_dir()


async def test_metadata_whose_profile_is_gone_is_removed(harness: SweepHarness) -> None:
    harness.store.write("vanished", harness.meta(-1))
    assert await harness.sweep() == []
    assert harness.store.read("vanished") is None


async def test_the_sweeper_task_starts_after_startup_and_stops(harness: SweepHarness) -> None:
    """Starting it does no disk work: the first pass runs once the task is scheduled."""
    harness.seed("unstamped", stamp=False)
    task = start_profile_sweeper(harness.manager)
    assert harness.store.read("unstamped") is None, "the first pass ran before start returned"

    async def stamp() -> ProfileMeta | None:
        return harness.store.read("unstamped")

    meta, stamped = await poll_until(stamp, lambda m: m is not None)
    assert stamped, "the sweeper's first pass never ran"
    assert meta == harness.meta()

    await stop_task(task)
    assert task.cancelled()


@pytest.mark.parametrize(("value", "expected"), [("", 2), ("-1", -1), ("0", 0), ("7", 7)])
def test_the_retention_variable_parses(
    value: str, expected: int, monkeypatch: pytest.MonkeyPatch, data_dir: Path
) -> None:
    isolate_camoufox_env(monkeypatch, data_dir, CAMOUFOX_PROFILE_RETENTION_DAYS=value)
    assert ServerConfig.from_env().profile_retention_days == expected


def test_the_retention_defaults_to_2_days(monkeypatch: pytest.MonkeyPatch, data_dir: Path) -> None:
    isolate_camoufox_env(monkeypatch, data_dir)
    assert ServerConfig.from_env().profile_retention_days == 2


@pytest.mark.parametrize("value", ["-2", "1.5", "abc"])
def test_an_invalid_retention_fails_at_startup(
    value: str, monkeypatch: pytest.MonkeyPatch, data_dir: Path
) -> None:
    isolate_camoufox_env(monkeypatch, data_dir, CAMOUFOX_PROFILE_RETENTION_DAYS=value)
    with pytest.raises(ValueError, match="CAMOUFOX_PROFILE_RETENTION_DAYS"):
        ServerConfig.from_env()
