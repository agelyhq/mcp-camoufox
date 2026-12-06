"""Profile retention in daemon mode: the daemon sweeps, a proxy never does.

The proxy owns no ``SessionManager``, so it has nothing to sweep with; the daemon runs
the real server's lifespan, sweeper included.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import pytest
from fastmcp import Client

from camoufox_mcp.background import PROFILE_SWEEPER_TASK
from camoufox_mcp.daemon.proxy import build_proxy
from camoufox_mcp.daemon.spawn import ensure_daemon
from camoufox_mcp.sessions.retention_store import ProfileMeta, RetentionStore
from tests.daemon_harness import ENDPOINT, Harness, daemon_diagnostics, daemon_session
from tests.helpers import server_for, telemetry_records
from tests.waits import poll_until

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

SWEEP_DEADLINE_S = 45.0


@pytest.fixture
def daemon_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[Harness]:
    """Isolated daemon for one test (see :mod:`tests.daemon_harness`)."""
    yield from daemon_session(monkeypatch)


def _sweepers() -> list[asyncio.Task]:
    return [t for t in asyncio.all_tasks() if t.get_name() == PROFILE_SWEEPER_TASK]


async def test_the_daemon_sweeps_at_start_and_its_proxy_runs_no_sweeper(
    daemon_env: Harness,
) -> None:
    """A retention-0 profile a dead process left behind goes once the daemon starts."""
    cfg = daemon_env.cfg
    profile = "daemon_swept"
    profile_dir = cfg.ensure_profile_dir(profile)
    RetentionStore(cfg.data_dir).write(profile, ProfileMeta(0, 1.0, cfg.profile_retention_days))

    ensure_daemon(cfg, ENDPOINT)

    async def present() -> bool:
        return profile_dir.exists()

    _, gone = await poll_until(present, lambda exists: not exists, deadline=SWEEP_DEADLINE_S)
    assert gone, daemon_diagnostics(cfg, "the daemon never swept the retention-0 profile")

    async def deletions() -> list[dict]:
        records = telemetry_records(cfg.logs_dir / "_server.jsonl")
        return [r["args"] for r in records if r["tool"] == "profile_deleted"]

    records, logged = await poll_until(deletions, bool, deadline=SWEEP_DEADLINE_S)
    assert logged, daemon_diagnostics(cfg, "no profile_deleted record from the daemon")
    assert records[0]["profile"] == profile
    assert records[0]["reason"] == "retention_0"

    async with Client(build_proxy(cfg, ENDPOINT)) as proxy:
        await proxy.list_tools()
        assert _sweepers() == [], "the proxy started a sweeper of its own"


async def test_an_in_process_server_runs_exactly_1_sweeper(
    monkeypatch: pytest.MonkeyPatch, data_dir: Path
) -> None:
    """The stdio server sweeps itself; its sweeper ends with its lifespan."""
    async with Client(server_for(monkeypatch, data_dir)) as client:
        await client.list_tools()
        assert len(_sweepers()) == 1
    assert _sweepers() == []
