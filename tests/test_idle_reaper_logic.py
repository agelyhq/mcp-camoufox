"""The idle rule on fake clocks, over a real browser.

Hours of simulated idleness and a suspend in the middle of them are out of reach of a
real-time test, so the ``SessionManager`` gets an injected monotonic clock and the
reaper an injected sleep and suspend detector. The browser is real: what is asserted is
that a real profile is or is not closed, and that a launch racing a close succeeds.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

import pytest

from camoufox_mcp.background import start_idle_reaper, stop_task
from camoufox_mcp.config import ServerConfig
from camoufox_mcp.daemon.suspend import SuspendDetector
from camoufox_mcp.sessions import SessionInitOptions, SessionManager
from camoufox_mcp.sessions.idle_closes import IdleCloseNote
from camoufox_mcp.sessions.idle_reaper import reap_idle_sessions, reaper_interval
from tests.fake_clocks import Clocks
from tests.helpers import isolate_camoufox_env
from tests.waits import poll_until

if TYPE_CHECKING:
    from collections.abc import AsyncIterator
    from pathlib import Path

PROFILE = "idle_logic"
TTL_S = 60
_FIRST_CHECK_PAST_TTL_S = 75.0  # 60 s is not past the TTL; the next 15 s tick is


class _StopReaperError(Exception):
    """Ends the reaper's endless loop from its injected sleep."""


class _Harness:
    def __init__(self, config: ServerConfig) -> None:
        self.config = config
        self.clock = Clocks()
        self.closed: list[tuple[str, str, float]] = []
        # Fake seconds each close costs, on both clocks, as a browser slow to shut does.
        self.close_cost_s = 0.0
        self.manager = SessionManager(config, on_closed=self._closed, clock=lambda: self.clock.mono)

    def _closed(self, profile: str, reason: str) -> None:
        self.closed.append((profile, reason, self.clock.mono))
        self.clock.advance(self.close_cost_s)


@pytest.fixture
async def harness(monkeypatch: pytest.MonkeyPatch, data_dir: Path) -> AsyncIterator[_Harness]:
    isolate_camoufox_env(monkeypatch, data_dir)
    built = _Harness(ServerConfig.from_env())
    try:
        yield built
    finally:
        await built.manager.shutdown()


async def test_a_profile_with_a_call_in_flight_is_never_closed(harness: _Harness) -> None:
    """A call blocked across a pass keeps its profile; the TTL counts from its end."""
    manager, clock = harness.manager, harness.clock
    session = await manager.get_or_create(PROFILE)

    manager.call_started(PROFILE)
    clock.advance(3600)
    assert await manager.close_idle(TTL_S) == []
    assert manager.get(PROFILE) is session

    manager.call_ended(PROFILE)
    assert await manager.close_idle(TTL_S) == [], "the end of a call is activity too"

    clock.advance(TTL_S + 1)
    assert await manager.close_idle(TTL_S) == [PROFILE]
    assert manager.get(PROFILE) is None
    assert harness.closed == [(PROFILE, "idle", clock.mono)]
    assert manager.launch_lock_count() == 0, "the idle close left its launch lock behind"
    # Owed only to a call that has a browser again: nothing relaunched yet.
    assert manager.take_idle_close(PROFILE) is None
    await manager.get_or_create(PROFILE)
    assert manager.take_idle_close(PROFILE) == IdleCloseNote(TTL_S + 1)
    assert manager.take_idle_close(PROFILE) is None, "the note is owed exactly once"


async def test_an_explicit_close_clears_the_idle_note(harness: _Harness) -> None:
    """Closed for idle, then closed on purpose: the agent already knows its tabs went."""
    manager, clock = harness.manager, harness.clock
    await manager.get_or_create(PROFILE)
    clock.advance(TTL_S + 1)
    assert await manager.close_idle(TTL_S) == [PROFILE]

    await manager.close_session(PROFILE)

    await manager.get_or_create(PROFILE)
    assert manager.take_idle_close(PROFILE) is None
    defaults = SessionInitOptions.resolve(harness.config.session_defaults)
    assert manager.get(PROFILE).init_options == defaults


async def test_an_idle_close_keeps_the_creation_options_for_the_relaunch(
    harness: _Harness,
) -> None:
    """A relaunch the agent did not ask for comes back as the browser it had.

    The options are spent by the relaunch, independently of the note, which is still
    owed to the first result.
    """
    manager, clock = harness.manager, harness.clock
    defaults = SessionInitOptions.resolve(harness.config.session_defaults)
    opts = SessionInitOptions.resolve(harness.config.session_defaults, locale="fr-FR")
    await manager.get_or_create(PROFILE, opts)
    clock.advance(TTL_S + 1)
    assert await manager.close_idle(TTL_S) == [PROFILE]
    assert manager.relaunch_options(PROFILE) == opts

    relaunched = await manager.get_or_create(PROFILE)

    assert relaunched.init_options == opts
    assert manager.relaunch_options(PROFILE) == defaults, "spent by the relaunch"
    assert manager.take_idle_close(PROFILE) == IdleCloseNote(TTL_S + 1)


async def _reap(harness: _Harness, steps: list[Any]) -> None:
    """Run the reaper over ``steps`` (1 per tick, then plain ticks) until all are closed."""
    clock, manager = harness.clock, harness.manager
    interval = reaper_interval(TTL_S)
    suspend = SuspendDetector(interval, mono=lambda: clock.mono, wall=lambda: clock.wall)
    ticks = 0

    async def sleep(_seconds: float) -> None:
        nonlocal ticks
        if not manager.list_sessions():
            raise _StopReaperError
        ticks += 1
        assert ticks < 1000, "the reaper never closed the profile"
        (steps.pop(0) if steps else lambda: clock.advance(interval))()

    with pytest.raises(_StopReaperError):
        await reap_idle_sessions(manager, TTL_S, suspend=suspend, interval_s=interval, sleep=sleep)


@pytest.mark.parametrize("monotonic_froze", [True, False])
async def test_time_spent_suspended_is_not_idleness(
    harness: _Harness, monotonic_froze: bool
) -> None:
    """A 2 h suspend closes nothing; the TTL counts again from the wake.

    Linux and macOS freeze the monotonic clock, Windows' keeps counting: without the
    detector the first case closes 1 tick early (idle counted from before the suspend)
    and the second at once on the wake.
    """
    clock = harness.clock
    await harness.manager.get_or_create(PROFILE)
    interval = reaper_interval(TTL_S)
    woke_at = clock.mono + interval + (0 if monotonic_froze else 7200)
    steps: list[Any] = [
        lambda: clock.advance(interval),
        lambda: clock.advance(7200, suspended=monotonic_froze),
    ]

    await _reap(harness, steps)

    assert harness.closed == [(PROFILE, "idle", woke_at + _FIRST_CHECK_PAST_TTL_S)]


async def test_a_slow_pass_is_not_mistaken_for_a_suspend(harness: _Harness) -> None:
    """A pass spending 10 s closing 1 browser leaves the next profile's clock alone.

    The detector measures the sleep, not the pass: otherwise the next tick reads 25 s
    against a 15 s interval plus 5 s of slack, restamps everyone, and the second profile,
    1 tick from its TTL, keeps its browser for a whole extra TTL.
    """
    manager, clock = harness.manager, harness.clock
    harness.close_cost_s = 10.0
    first, second = "idle_slow_first", "idle_slow_second"
    launched_at = clock.mono
    await manager.get_or_create(first)
    clock.advance(20)
    await manager.get_or_create(second)

    await _reap(harness, [])

    # Ticks every 15 s from the second launch: the first is past 60 s at +65 s, its
    # close moves both clocks to +75 s, and the next tick at +90 s finds the second
    # idle for 70 s.
    assert harness.closed == [
        (first, "idle", launched_at + 65),
        (second, "idle", launched_at + 90),
    ]
    assert manager.launch_lock_count() == 0, "each idle close left its launch lock behind"


async def test_a_launch_racing_an_idle_close_waits_and_relaunches(harness: _Harness) -> None:
    """A call arriving mid-close gets a fresh browser, not ProfileInUseError.

    The close releases the profile's file lock only once the browser is down, so a
    launch slipping in during it would be refused by the lock the dying browser holds.
    """
    manager, clock = harness.manager, harness.clock
    old = await manager.get_or_create(PROFILE)
    clock.advance(TTL_S + 1)

    closing = asyncio.ensure_future(manager.close_idle(TTL_S))
    # Yield to the loop until the close has taken the session, and no longer.
    _, popped = await poll_until(
        lambda: _current(manager), lambda session: session is None, interval=0
    )
    assert popped, "the close never took the session"
    assert not closing.done(), "the close finished before the launch could race it"

    fresh = await manager.get_or_create(PROFILE)

    assert fresh is not old
    assert await closing == [PROFILE]
    assert manager.get(PROFILE) is fresh
    assert manager.launch_lock_count() == 0


async def _current(manager: SessionManager) -> object:
    return manager.get(PROFILE)


async def test_a_zero_ttl_starts_no_reaper(monkeypatch: pytest.MonkeyPatch, data_dir: Path) -> None:
    """``CAMOUFOX_SESSION_IDLE_TTL=0`` turns the idle close off; any positive TTL starts it."""
    isolate_camoufox_env(monkeypatch, data_dir, CAMOUFOX_SESSION_IDLE_TTL="0")
    off = ServerConfig.from_env()
    assert off.session_idle_ttl_seconds == 0
    assert start_idle_reaper(off, SessionManager(off)) is None

    monkeypatch.setenv("CAMOUFOX_SESSION_IDLE_TTL", "60")
    on = ServerConfig.from_env()
    reaper = start_idle_reaper(on, SessionManager(on))
    assert reaper is not None
    await stop_task(reaper)
    assert reaper.cancelled()


def test_the_idle_ttl_defaults_to_30_minutes(
    monkeypatch: pytest.MonkeyPatch, data_dir: Path
) -> None:
    isolate_camoufox_env(monkeypatch, data_dir)
    assert ServerConfig.from_env().session_idle_ttl_seconds == 1800


@pytest.mark.parametrize("value", ["abc", "-1", "1.5", "30m"])
def test_an_invalid_idle_ttl_fails_at_startup(
    value: str, monkeypatch: pytest.MonkeyPatch, data_dir: Path
) -> None:
    """Refused while the variable is still in hand, naming it."""
    isolate_camoufox_env(monkeypatch, data_dir, CAMOUFOX_SESSION_IDLE_TTL=value)
    with pytest.raises(ValueError, match="CAMOUFOX_SESSION_IDLE_TTL"):
        ServerConfig.from_env()
