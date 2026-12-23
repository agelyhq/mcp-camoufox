from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from fastmcp import Client

from camoufox_mcp.config import ServerConfig
from camoufox_mcp.daemon import paths
from camoufox_mcp.daemon.identity import local_identity
from camoufox_mcp.daemon.proxy import build_proxy
from camoufox_mcp.daemon.socket_path import ensure_socket_dir
from camoufox_mcp.daemon.spawn import ensure_daemon, probe_health
from tests.daemon_harness import (
    ENDPOINT,
    IS_WINDOWS,
    Harness,
    assert_hardened,
    control_client,
    daemon_diagnostics,
    daemon_session,
    reap,
    wait_advert_gone,
    wait_gone,
)
from tests.helpers import tool_text

if TYPE_CHECKING:
    from collections.abc import Iterator


@pytest.fixture
def daemon_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[Harness]:
    """Isolated daemon for one test (see :mod:`tests.daemon_harness`)."""
    yield from daemon_session(monkeypatch)


def _write_stale_advert(cfg: ServerConfig) -> None:
    if IS_WINDOWS:
        paths.ensure_daemon_dir(cfg)
        paths.endpoint_path(cfg).write_text("not-valid-json", encoding="utf-8")
    else:
        ensure_socket_dir(cfg).write_bytes(b"stale")


async def test_two_proxies_share_one_daemon(daemon_env: Harness, flask_server: str) -> None:
    cfg = ServerConfig.from_env()
    ensure_daemon(cfg, ENDPOINT)

    async with Client(build_proxy(cfg, ENDPOINT)) as proxy_a:
        await proxy_a.call_tool("navigate", {"profile": "alpha", "url": flask_server})

    # A brand-new proxy (fresh backend session) sees the session created by proxy A.
    async with Client(build_proxy(cfg, ENDPOINT)) as proxy_b:
        listing = tool_text(await proxy_b.call_tool("list_sessions", {}))
        assert "alpha" in listing

        await proxy_b.call_tool("navigate", {"profile": "beta", "url": flask_server})
        listing = tool_text(await proxy_b.call_tool("list_sessions", {}))
        assert "alpha" in listing
        assert "beta" in listing


def test_spawn_replaces_stale_advert(daemon_env: Harness) -> None:
    cfg = ServerConfig.from_env()
    # A leftover advert at the address from a crashed daemon.
    _write_stale_advert(cfg)

    ensure_daemon(cfg, ENDPOINT)

    health = probe_health(cfg, ENDPOINT)
    assert health is not None
    assert local_identity(cfg).matches(health)
    assert_hardened(cfg)


def test_idle_ttl_exits(daemon_env: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CAMOUFOX_DAEMON_TTL", "2")
    cfg = ServerConfig.from_env()
    ensure_daemon(cfg, ENDPOINT)

    health = probe_health(cfg, ENDPOINT)
    assert health is not None
    pid = int(health["pid"])

    assert wait_gone(cfg, deadline=15.0), daemon_diagnostics(
        cfg, "daemon did not idle-exit within its TTL"
    )
    assert reap(cfg, pid), daemon_diagnostics(cfg, "idle daemon process did not actually terminate")
    assert wait_advert_gone(cfg), daemon_diagnostics(
        cfg, "the exiting daemon left its advert behind"
    )


async def test_shutdown_refused_while_sessions_active(
    daemon_env: Harness, flask_server: str
) -> None:
    cfg = ServerConfig.from_env()
    ensure_daemon(cfg, ENDPOINT)

    async with Client(build_proxy(cfg, ENDPOINT)) as proxy:
        await proxy.call_tool("navigate", {"profile": "busy", "url": flask_server})

    with control_client(cfg) as client:
        response = client.post("/shutdown")  # unforced
    assert response.status_code == 409
    assert probe_health(cfg, ENDPOINT) is not None
