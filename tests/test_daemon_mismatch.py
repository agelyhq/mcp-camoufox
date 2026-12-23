"""An upgraded proxy meets the daemon the old code left running.

2 copies of the package, each run by the real entry point over stdio: the daemon tells
them apart by the path it was imported from, as it does after an upgrade. An idle daemon is
replaced; one that still serves somebody is reused, because replacing it would close their
browsers.
"""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

import camoufox_mcp
from camoufox_mcp.daemon.spawn import probe_health
from tests.daemon_harness import (
    ENDPOINT,
    Harness,
    alive,
    control_client,
    daemon_diagnostics,
    daemon_session,
    wait_leases,
)
from tests.helpers import tool_text
from tests.stdio_server import stdio_client
from tests.waits import poll_until_sync

if TYPE_CHECKING:
    from collections.abc import Iterator

    from fastmcp import Client

    from camoufox_mcp.config import ServerConfig


@pytest.fixture
def daemon_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[Harness]:
    """Isolated daemon for one test (see :mod:`tests.daemon_harness`)."""
    yield from daemon_session(monkeypatch)


@pytest.fixture
def old_code(tmp_path: Path) -> str:
    """Another copy of the package, to import first through ``PYTHONPATH``."""
    package = Path(camoufox_mcp.__file__).resolve().parent
    shutil.copytree(
        package, tmp_path / "old" / package.name, ignore=shutil.ignore_patterns("__pycache__")
    )
    return str(tmp_path / "old")


def _proxy(**env: str) -> Client:
    return stdio_client(CAMOUFOX_DAEMON="true", **env)


def _daemon(harness: Harness, code: str | None = None) -> dict:
    """The running daemon's ``/health``, checked to run ``code`` when given."""
    health = probe_health(harness.cfg, ENDPOINT)
    assert health is not None, daemon_diagnostics(harness.cfg, "no daemon answers")
    harness.track(int(health["pid"]))
    if code is not None:
        assert Path(health["code_path"]).is_relative_to(code), health
    return health


async def _sessions(client: Client) -> str:
    return tool_text(await client.call_tool("list_sessions", {}))


async def _leases_drop_to(cfg: ServerConfig, count: int) -> None:
    assert await asyncio.to_thread(wait_leases, cfg, count), daemon_diagnostics(
        cfg, f"the daemon never came down to {count} lease(s)"
    )


async def test_an_idle_daemon_running_other_code_is_replaced(
    daemon_env: Harness, old_code: str
) -> None:
    async with _proxy(PYTHONPATH=old_code) as old_proxy:
        await _sessions(old_proxy)
        old = _daemon(daemon_env, old_code)
    await _leases_drop_to(daemon_env.cfg, 0)

    async with _proxy() as proxy:
        assert await _sessions(proxy) == "No active sessions."
        new = _daemon(daemon_env)
        assert new["pid"] != old["pid"]
        assert not Path(new["code_path"]).is_relative_to(old_code), new
    gone = await asyncio.to_thread(
        poll_until_sync, lambda: not alive(int(old["pid"])), deadline=15.0
    )
    assert gone, "the old daemon process did not terminate"


async def test_a_daemon_with_an_open_browser_is_reused_whatever_its_code(
    daemon_env: Harness, old_code: str, flask_server: str
) -> None:
    async with _proxy(PYTHONPATH=old_code) as old_proxy:
        await old_proxy.call_tool("navigate", {"profile": "live", "url": f"{flask_server}/"})
        old = _daemon(daemon_env, old_code)
    await _leases_drop_to(daemon_env.cfg, 0)

    async with _proxy() as proxy:
        assert "Session 'live'" in await _sessions(proxy), "the open browser was lost"
        assert _daemon(daemon_env)["started_at"] == old["started_at"]


async def test_a_daemon_with_a_connected_proxy_is_reused_whatever_its_code(
    daemon_env: Harness, old_code: str
) -> None:
    """A connected proxy with no browser open still owns its daemon: an upgraded proxy
    starting next to it must not tear it down and report a restart nobody caused."""
    async with _proxy(PYTHONPATH=old_code) as old_proxy:
        assert await _sessions(old_proxy) == "No active sessions."
        old = _daemon(daemon_env, old_code)
        assert (old["active_sessions"], old["leases"]) == (0, 1)
        with control_client(daemon_env.cfg) as control:
            assert control.post("/shutdown").status_code == 409  # unforced

        async with _proxy() as proxy:
            assert await _sessions(proxy) == "No active sessions."
            assert _daemon(daemon_env)["started_at"] == old["started_at"]
        assert await _sessions(old_proxy) == "No active sessions."
