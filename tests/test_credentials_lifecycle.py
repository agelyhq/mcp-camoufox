"""What keeps the server's view of a vault current while it runs.

A revocation made in Bitwarden reaches the server through ``bw sync``, within the sync
interval. A key unlocked in another bw data dir than the server's is never used. Expiry
is enforced by the server's own periodic sweep, not only at start. A one-time code is
never generated with less than the minimum left in its period. Real server lifespan and
Camoufox, a fake ``bw`` and keyring; the clocks are the vault's public seams.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import TYPE_CHECKING

from fastmcp import Client

from camoufox_mcp.credentials.bw_cli import BwRunner
from camoufox_mcp.credentials.keystore import KeyringStore
from camoufox_mcp.credentials.session_keys import SessionKeys
from camoufox_mcp.credentials.sync import SYNC_INTERVAL_S, VaultSync
from camoufox_mcp.credentials.totp import DEFAULT_PERIOD_S, MIN_REMAINING_S, TotpIssuer
from camoufox_mcp.credentials.vault import CredentialVault
from tests import server_login
from tests.credentials_harness import SKIP_ON_WINDOWS, CredentialWorld
from tests.credentials_listing import parse_listing
from tests.credentials_vaults import (
    AGELY_SESSION,
    LOGIN_ID,
    LOGIN_TOTP_CODE,
    login_vault,
    ref,
    standard_login,
)
from tests.helpers import goto_and_find, open_page, tool_text
from tests.waits import poll_until

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    import pytest

    from camoufox_mcp.config_bitwarden import BitwardenConfig

pytestmark = SKIP_ON_WINDOWS

HOUR = 3600.0


class _Clock:
    """A clock a test moves by hand."""

    def __init__(self, now: float) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class _NearBoundary:
    """Wall time shifted so the first reading sits ``before`` seconds ahead of a period
    boundary, then running at real speed."""

    def __init__(self, before: float) -> None:
        self.before = before
        self.offset: float | None = None
        self.first: float | None = None

    def __call__(self) -> float:
        now = time.time()
        if self.offset is None:
            self.offset = (DEFAULT_PERIOD_S - self.before) - (now % DEFAULT_PERIOD_S)
            self.first = now + self.offset
        return now + self.offset


def _vault(
    *,
    sync_clock: Callable[[], float] = time.monotonic,
    keys_clock: Callable[[], float] = time.time,
    totp_clock: Callable[[], float] = time.time,
    sweep_interval_s: float = HOUR,
) -> Callable[[BitwardenConfig], CredentialVault]:
    def make(config: BitwardenConfig) -> CredentialVault:
        runner = BwRunner(config)
        keys = SessionKeys(KeyringStore(config.keyring_backend), runner, keys_clock)
        return CredentialVault(
            config,
            runner,
            keys,
            sync=VaultSync(runner, sync_clock),
            totp=TotpIssuer(runner, totp_clock),
            sweep_interval_s=sweep_interval_s,
        )

    return make


async def _listing(client: Client) -> str:
    return tool_text(await client.call_tool("list_credentials", {"profile": "test"}))


async def test_a_revocation_in_bitwarden_withdraws_the_item_within_the_sync_interval(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    world = CredentialWorld(tmp_path)
    vault = login_vault(flask_server, AGELY_SESSION)
    world.add_account("agely", vault)
    world.edit_vault("agely", server_items=[standard_login(flask_server)])
    world.store_session("agely", unlocked_at=time.time())
    clock = _Clock(1000.0)
    login = ref("agely", LOGIN_ID)

    async with Client(
        world.server_with_vault(monkeypatch, data_dir, _vault(sync_clock=clock))
    ) as c:
        await open_page(c, f"{flask_server}/login")
        before = parse_listing(await _listing(c))
        world.edit_vault("agely", server_items=[])  # removed from Agents in the web vault
        within = parse_listing(await _listing(c))
        clock.now += SYNC_INTERVAL_S + 1
        after = parse_listing(await _listing(c))
        args = {"profile": "test", "ref": login, "field": "password", "selector": "#password"}
        fill = tool_text(await c.call_tool("fill_credential", args))

    assert login in before.entries, before
    assert login in within.entries, "a sync inside the interval is skipped"
    assert after.entries == {}, after
    assert fill == "refused: unknown credential", fill
    assert world.vault("agely")["syncs"] == 2, world.commands("agely")
    commands = world.commands("agely")
    assert commands[0] == "sync", commands


async def test_a_key_unlocked_in_another_data_dir_reads_as_locked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    """``unlock`` run from a shell whose data root differs opened another vault."""
    world = CredentialWorld(tmp_path)
    world.add_account("agely", login_vault(flask_server, AGELY_SESSION))
    entry = world.key_entry("agely", time.time(), AGELY_SESSION)
    entry["appdata_dir"] = str(tmp_path / "other-root" / "agely")
    world.store_raw("agely", json.dumps(entry))

    async with Client(world.server(monkeypatch, data_dir)) as client:
        await open_page(client, f"{flask_server}/login")
        listing = parse_listing(await _listing(client))

    assert listing.locked == ("agely",), listing
    assert world.calls("agely") == [], "bw ran with a key for another vault"
    assert world.keyring_entry("agely") == entry, "not this server's key to delete"


async def test_an_account_expiring_while_the_server_runs_is_locked_by_its_sweep(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    world = CredentialWorld(tmp_path)
    world.add_account("agely", login_vault(flask_server, AGELY_SESSION))
    clock = _Clock(5_000_000.0)
    world.store_session("agely", unlocked_at=clock.now - HOUR)
    make = _vault(keys_clock=clock, sweep_interval_s=0.05)

    async with Client(world.server_with_vault(monkeypatch, data_dir, make)) as client:
        await client.list_tools()
        kept = await asyncio.to_thread(world.keyring_entry, "agely")
        clock.now += 12 * HOUR
        entry, gone = await poll_until(
            lambda: asyncio.to_thread(world.keyring_entry, "agely"), lambda found: found is None
        )

    assert kept is not None, "a fresh key was swept"
    assert gone, entry
    assert world.commands("agely") == ["lock"], world.calls("agely")
    assert world.vault("agely")["revoked"] is True


async def test_a_one_time_code_is_generated_only_with_room_left_in_its_period(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    """2 s before a boundary, the next period is waited for, then the code is asked for."""
    world = CredentialWorld(tmp_path)
    world.add_account("agely", login_vault(flask_server, AGELY_SESSION))
    world.store_session("agely", unlocked_at=time.time())
    clock = _NearBoundary(before=2.0)
    server_login.SUBMISSIONS.clear()

    async with Client(
        world.server_with_vault(monkeypatch, data_dir, _vault(totp_clock=clock))
    ) as c:
        await goto_and_find(c, f"{flask_server}/login", "test", "One-time code")
        args = {"profile": "test", "ref": ref("agely", LOGIN_ID), "field": "totp"}
        filled = tool_text(await c.call_tool("fill_credential", {**args, "selector": "#otp"}))
        await c.call_tool("click", {"profile": "test", "selector": "#sign-in"})
        submissions, landed = await poll_until(
            lambda: _copy(server_login.SUBMISSIONS), lambda found: len(found) >= 1
        )

    assert filled == "ok", filled
    assert landed and submissions[0]["otp"] == LOGIN_TOTP_CODE, submissions
    asked = [c for c in world.calls("agely") if c["argv"][:2] == ["get", "totp"]]
    assert len(asked) == 1, asked
    assert clock.first is not None and clock.offset is not None
    boundary = clock.first + 2.0
    asked_at = asked[0]["time"] + clock.offset
    assert asked_at >= boundary, (asked_at, boundary)
    assert DEFAULT_PERIOD_S - (asked_at % DEFAULT_PERIOD_S) >= MIN_REMAINING_S


async def _copy(values: list[dict[str, str]]) -> list[dict[str, str]]:
    return list(values)
