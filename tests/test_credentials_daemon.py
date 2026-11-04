"""Credentials through the opt-in daemon: the daemon, not the proxy, runs ``bw``.

The fake keyring and the fake ``bw`` are reached from the daemon process, which only
works because the harness exports ``PYTHONPATH`` and ``FAKE_KEYRING_FILE`` before the
spawn: ``config.child_env()`` hands the daemon a copy of that environment.
"""

from __future__ import annotations

import os
import time
from typing import TYPE_CHECKING

import pytest
from fastmcp import Client

from camoufox_mcp.config import ServerConfig
from camoufox_mcp.daemon.proxy import build_proxy
from camoufox_mcp.daemon.spawn import ensure_daemon, probe_health
from tests import server_login
from tests.credentials_harness import (
    SKIP_ON_WINDOWS,
    CredentialWorld,
)
from tests.credentials_listing import (
    parse_listing,
)
from tests.credentials_vaults import (
    AGELY_SESSION,
    LOGIN_ID,
    LOGIN_PASSWORD,
    PERSO_SESSION,
    login_vault,
    ref,
)
from tests.daemon_harness import ENDPOINT, Harness, daemon_session
from tests.helpers import goto_and_find, tool_text
from tests.waits import poll_until

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

pytestmark = SKIP_ON_WINDOWS


@pytest.fixture
def daemon_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[Harness]:
    """Isolated daemon for one test (see :mod:`tests.daemon_harness`)."""
    yield from daemon_session(monkeypatch)


async def _copy(values: list[dict[str, str]]) -> list[dict[str, str]]:
    return list(values)


async def test_credentials_work_through_the_daemon(
    daemon_env: Harness, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, flask_server: str
) -> None:
    world = CredentialWorld(tmp_path)
    world.add_account("agely", login_vault(flask_server, AGELY_SESSION))
    world.store_session("agely", unlocked_at=time.time())
    world.apply(monkeypatch)
    monkeypatch.setenv("CAMOUFOX_DAEMON", "true")
    cfg = ServerConfig.from_env()
    assert cfg.bitwarden is not None
    server_login.SUBMISSIONS.clear()
    ensure_daemon(cfg, ENDPOINT)

    health = probe_health(cfg, ENDPOINT)
    assert health is not None
    daemon_pid = int(health["pid"])
    daemon_env.track(daemon_pid)
    assert health.get("credentials") == cfg.bitwarden.digest, health

    async with Client(build_proxy(cfg, ENDPOINT)) as proxy:
        names = {t.name for t in await proxy.list_tools()}
        await goto_and_find(proxy, f"{flask_server}/login", "test", "Password")
        listing = parse_listing(
            tool_text(await proxy.call_tool("list_credentials", {"profile": "test"}))
        )
        filled = tool_text(
            await proxy.call_tool(
                "fill_credential",
                {
                    "profile": "test",
                    "ref": ref("agely", LOGIN_ID),
                    "field": "password",
                    "selector": "#password",
                },
            )
        )
        await proxy.call_tool("click", {"profile": "test", "selector": "#sign-in"})
        submissions, landed = await poll_until(
            lambda: _copy(server_login.SUBMISSIONS), lambda found: len(found) >= 1
        )

    assert {"list_credentials", "fill_credential"} <= names
    assert set(listing.entries) == {ref("agely", LOGIN_ID)}, listing
    assert filled == "ok"
    assert landed and submissions[0]["password"] == LOGIN_PASSWORD, submissions
    calls = world.calls("agely")
    assert calls, "the daemon never ran bw"
    assert all(c["appdata"] == str(world.appdata("agely")) for c in calls), calls
    assert {c["parent_pid"] for c in calls} == {daemon_pid}, (daemon_pid, os.getpid(), calls)


async def test_a_proxy_without_accounts_never_shows_a_daemons_credential_tools(
    daemon_env: Harness, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, flask_server: str
) -> None:
    """A busy daemon is reused across a config mismatch; the proxy's own config still rules."""
    world = CredentialWorld(tmp_path)
    world.add_account("agely", login_vault(flask_server, AGELY_SESSION))
    world.store_session("agely", unlocked_at=time.time())
    world.apply(monkeypatch)
    monkeypatch.setenv("CAMOUFOX_DAEMON", "true")
    with_accounts = ServerConfig.from_env()
    ensure_daemon(with_accounts, ENDPOINT)
    health = probe_health(with_accounts, ENDPOINT)
    assert health is not None
    daemon_env.track(int(health["pid"]))
    monkeypatch.delenv("CAMOUFOX_BITWARDEN_ACCOUNTS")
    without = ServerConfig.from_env()
    assert without.bitwarden is None

    async with Client(build_proxy(without, ENDPOINT)) as proxy:
        names = {t.name for t in await proxy.list_tools()}
        assert proxy.initialize_result is not None
        instructions = proxy.initialize_result.instructions or ""
        call = await proxy.call_tool("list_credentials", {"profile": "test"}, raise_on_error=False)

    assert "navigate" in names
    assert not names & {"list_credentials", "fill_credential"}, names
    assert "CREDENTIALS" not in instructions
    assert call.is_error
    assert world.calls("agely") == [], "a gated call reached bw"


async def test_a_proxy_with_other_accounts_never_reaches_a_daemons_credentials(
    daemon_env: Harness, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, flask_server: str
) -> None:
    """A busy daemon spawned for agely AND perso is reused by a proxy configured for agely
    alone: the credential tools of that daemon are not this proxy's to serve."""
    world = CredentialWorld(tmp_path)
    world.add_account("agely", login_vault(flask_server, AGELY_SESSION))
    world.add_account("perso", login_vault(flask_server, PERSO_SESSION))
    world.store_session("agely", unlocked_at=time.time())
    world.store_session("perso", unlocked_at=time.time())
    world.apply(monkeypatch)
    monkeypatch.setenv("CAMOUFOX_DAEMON", "true")
    both = ServerConfig.from_env()
    ensure_daemon(both, ENDPOINT)
    health = probe_health(both, ENDPOINT)
    assert health is not None
    daemon_env.track(int(health["pid"]))
    monkeypatch.setenv("CAMOUFOX_BITWARDEN_ACCOUNTS", "agely")
    agely_only = ServerConfig.from_env()
    assert agely_only.bitwarden is not None
    assert agely_only.bitwarden.digest != health.get("credentials")

    async with Client(build_proxy(agely_only, ENDPOINT)) as proxy:
        names = {t.name for t in await proxy.list_tools()}
        call = await proxy.call_tool(
            "fill_credential",
            {
                "profile": "test",
                "ref": ref("perso", LOGIN_ID),
                "field": "password",
                "selector": "#password",
            },
            raise_on_error=False,
        )

    assert "navigate" in names
    assert not names & {"list_credentials", "fill_credential"}, names
    assert call.is_error
    assert world.calls("perso") == [], "a gated call reached bw"
