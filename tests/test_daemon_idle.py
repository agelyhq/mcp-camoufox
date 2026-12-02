"""The idle close in daemon mode: the daemon's own lifespan runs the reaper.

A profile left open through a proxy is closed by the daemon once idle, which frees its
browser and hands ``active_sessions`` back to 0 for the daemon's TTL watchdog, and the
next proxy call relaunches it with the one-shot note.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import pytest
from fastmcp import Client

from camoufox_mcp.config import ServerConfig
from camoufox_mcp.daemon.proxy import build_proxy
from camoufox_mcp.daemon.spawn import ensure_daemon, probe_health
from tests.daemon_harness import ENDPOINT, Harness, daemon_diagnostics, daemon_session
from tests.helpers import telemetry_records, tool_text
from tests.waits import poll_until

if TYPE_CHECKING:
    from collections.abc import Iterator

TTL_S = 2
CLOSE_DEADLINE_S = 45.0


@pytest.fixture
def daemon_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[Harness]:
    """Isolated daemon for one test (see :mod:`tests.daemon_harness`)."""
    yield from daemon_session(monkeypatch)


async def _active_sessions(cfg: ServerConfig) -> int | None:
    health = await asyncio.to_thread(probe_health, cfg, ENDPOINT)
    return None if health is None else int(health["active_sessions"])


async def _close_reasons(cfg: ServerConfig, profile: str) -> list[dict]:
    records = telemetry_records(cfg.logs_dir / f"{profile}.jsonl")
    return [r["args"] for r in records if r["tool"] == "session_closed"]


async def test_the_daemon_closes_an_idle_profile(
    daemon_env: Harness, flask_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Set before the spawn: the daemon derives its config from the environment it is
    # handed, a copy of this one.
    monkeypatch.setenv("CAMOUFOX_SESSION_IDLE_TTL", str(TTL_S))
    cfg = ServerConfig.from_env()
    ensure_daemon(cfg, ENDPOINT)
    profile = "daemon_idle"

    async with Client(build_proxy(cfg, ENDPOINT)) as proxy:
        await proxy.call_tool("navigate", {"profile": profile, "url": f"{flask_server}/"})

        count, closed = await poll_until(
            lambda: _active_sessions(cfg), lambda n: n == 0, deadline=CLOSE_DEADLINE_S
        )
        assert closed, daemon_diagnostics(cfg, f"the idle profile stayed open ({count} live)")

        # active_sessions drops when the session is taken, before the browser is down and
        # the record written: wait for the record itself.
        closes, _ = await poll_until(
            lambda: _close_reasons(cfg, profile), bool, deadline=CLOSE_DEADLINE_S
        )
        assert closes == [{"reason": "idle"}]

        relaunched = tool_text(await proxy.call_tool("list_pages", {"profile": profile}))
        assert "Note: session closed after" in relaunched, relaunched
