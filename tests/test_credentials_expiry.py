"""Expiry and invalidation of stored session keys, beyond the call that reads them.

An expired key is locked and forgotten even when no tool ever touches its account, and a
key is dropped only while it is still the one that failed: a ``bitwarden unlock`` run in
another process mid-call must survive. Real server lifespan, a fake ``bw`` and keyring.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import TYPE_CHECKING

import pytest
from fastmcp import Client

from tests.credentials_harness import (
    KEYRING_SERVICE,
    SKIP_ON_WINDOWS,
    CredentialWorld,
)
from tests.credentials_listing import (
    parse_listing,
)
from tests.credentials_vaults import AGELY_SESSION, LOGIN_ID, login_vault, make_id, ref
from tests.helpers import open_page, tool_text
from tests.waits import poll_until

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = SKIP_ON_WINDOWS

HOUR = 3600.0


@pytest.fixture
def world(tmp_path: Path) -> CredentialWorld:
    return CredentialWorld(tmp_path)


async def test_an_untouched_expired_account_is_locked_by_the_server_itself(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    world.add_account("agely", login_vault(flask_server, AGELY_SESSION))
    world.store_session("agely", unlocked_at=time.time() - 13 * HOUR)

    async with Client(world.server(monkeypatch, data_dir)) as client:
        await client.list_tools()
        entry, gone = await poll_until(
            lambda: asyncio.to_thread(world.keyring_entry, "agely"), lambda found: found is None
        )

    assert gone, entry
    assert world.commands("agely") == ["lock"], world.calls("agely")
    assert world.vault("agely")["revoked"] is True


async def test_a_fresh_unlock_landing_mid_call_is_not_deleted(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    """The server's key went dead; the user unlocked again while bw was answering."""
    world.add_account("agely", login_vault(flask_server, AGELY_SESSION))
    world.store_session("agely", unlocked_at=time.time(), session="revoked-" + make_id(9))
    fresh = world.key_entry("agely", time.time(), AGELY_SESSION)
    vault_file = world.appdata("agely") / "fake_vault.json"
    vault = json.loads(vault_file.read_text(encoding="utf-8"))
    vault["unlock_behind"] = {
        "keyring_file": str(world.keyring_file),
        "service": KEYRING_SERVICE,
        "account": "agely",
        "value": json.dumps(fresh),
    }
    vault_file.write_text(json.dumps(vault), encoding="utf-8")

    async with Client(world.server(monkeypatch, data_dir)) as client:
        await open_page(client, f"{flask_server}/login")
        args = {"profile": "test"}
        first = parse_listing(tool_text(await client.call_tool("list_credentials", args)))
        second = parse_listing(tool_text(await client.call_tool("list_credentials", args)))

    assert first.locked == ("agely",), first
    assert world.keyring_entry("agely") == fresh
    assert second.locked == () and ref("agely", LOGIN_ID) in second.entries, second
