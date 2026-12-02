"""The credential surface end to end: when it exists, locked, expired and unusable
sessions, and the listing across accounts. Real Camoufox and Flask, a fake ``bw`` and
keyring. Every profile reaches every configured account.

The allowlist and URI matching live in ``test_credentials_allowlist.py``, the fill
itself in ``test_credentials_fill.py``.
"""

from __future__ import annotations

import json
import time
from typing import TYPE_CHECKING

import pytest
from fastmcp import Client

from tests.credentials_harness import (
    CredentialWorld,
)
from tests.credentials_listing import (
    parse_listing,
)
from tests.credentials_vaults import (
    AGELY_SESSION,
    LOGIN_ID,
    PERSO_SESSION,
    login_vault,
    make_id,
    ref,
)
from tests.helpers import open_page, server_for, tool_text
from tests.test_tools_registered import EXPECTED_TOOLS

if TYPE_CHECKING:
    from pathlib import Path


CREDENTIAL_TOOLS = {"list_credentials", "fill_credential"}
PAYLOAD_BUDGET = 2500
HOUR = 3600.0


@pytest.fixture
def world(tmp_path: Path) -> CredentialWorld:
    return CredentialWorld(tmp_path)


def _single_account(world: CredentialWorld, base_url: str) -> None:
    world.add_account("agely", login_vault(base_url, AGELY_SESSION))


async def _call(client: Client, tool: str, profile: str = "test", **args: object) -> str:
    return tool_text(await client.call_tool(tool, {"profile": profile, **args}))


def _break_listing(world: CredentialWorld, name: str) -> None:
    """Make ``bw list collections`` print a non-list for ``name``: unparsable output."""
    path = world.appdata(name) / "fake_vault.json"
    vault = json.loads(path.read_text(encoding="utf-8"))
    vault["collections"] = "not a list"
    path.write_text(json.dumps(vault), encoding="utf-8")


async def test_unconfigured_server_advertises_nothing_new(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch, data_dir: Path
) -> None:
    """An ambient credentials config does not reach the default server, and bw never runs."""
    _single_account(world, "http://127.0.0.1:1")
    world.apply(monkeypatch)
    async with Client(server_for(monkeypatch, data_dir)) as client:
        names = {t.name for t in await client.list_tools()}
    assert names == EXPECTED_TOOLS, names ^ EXPECTED_TOOLS
    assert world.calls("agely") == []


async def test_configured_server_adds_two_lean_tools(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch, data_dir: Path
) -> None:
    _single_account(world, "http://127.0.0.1:1")
    async with Client(world.server(monkeypatch, data_dir)) as client:
        tools = {t.name: t for t in await client.list_tools()}
    assert set(tools) == EXPECTED_TOOLS | CREDENTIAL_TOOLS, set(tools) ^ EXPECTED_TOOLS
    dumped = []
    for name in sorted(CREDENTIAL_TOOLS):
        schema = tools[name].inputSchema or {}
        assert "profile" in schema.get("properties", {}), name
        assert "profile" in schema.get("required", []), name
        dumped.append(tools[name].model_dump(exclude_none=True))
    size = len(json.dumps(dumped, separators=(",", ":"), sort_keys=True, ensure_ascii=False))
    assert size < PAYLOAD_BUDGET, f"credential tools cost {size} chars of tools/list"
    assert world.calls("agely") == []


async def test_locked_account_answers_locked_without_reading_the_vault(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    _single_account(world, flask_server)
    async with Client(world.server(monkeypatch, data_dir)) as client:
        await open_page(client, f"{flask_server}/login")
        filled = await _call(
            client,
            "fill_credential",
            ref=ref("agely", LOGIN_ID),
            field="username",
            selector="#email",
        )
        listing = parse_listing(await _call(client, "list_credentials"))
    assert filled == "locked: agely"
    assert listing.count == 0 and listing.locked == ("agely",), listing
    assert not [c for c in world.commands("agely") if c.startswith(("list", "get"))]


async def test_expired_session_is_locked_and_forgotten(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    _single_account(world, flask_server)
    world.store_session("agely", unlocked_at=time.time() - 13 * HOUR)
    async with Client(world.server(monkeypatch, data_dir)) as client:
        await open_page(client, f"{flask_server}/login")
        filled = await _call(
            client,
            "fill_credential",
            ref=ref("agely", LOGIN_ID),
            field="password",
            selector="#password",
        )
    assert filled == "locked: agely"
    calls = world.calls("agely")
    assert world.commands("agely") == ["lock"], calls
    assert calls[0]["appdata"] == str(world.appdata("agely"))
    assert world.keyring_entry("agely") is None
    assert world.vault("agely")["revoked"] is True


async def test_expiry_is_per_account(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    """2 hours after unlock: inside agely's default 12 h, past perso's 1 h override."""
    world.add_account("agely", login_vault(flask_server, AGELY_SESSION))
    world.add_account("perso", login_vault(flask_server, PERSO_SESSION), expiry_hours=1)
    unlocked_at = time.time() - 2 * HOUR
    world.store_session("agely", unlocked_at=unlocked_at)
    world.store_session("perso", unlocked_at=unlocked_at)
    async with Client(world.server(monkeypatch, data_dir)) as client:
        await open_page(client, f"{flask_server}/login")
        listing = parse_listing(await _call(client, "list_credentials"))
    assert set(listing.entries) == {ref("agely", LOGIN_ID)}, listing
    assert listing.locked == ("perso",), listing
    assert world.commands("perso") == ["lock"]
    assert world.keyring_entry("perso") is None and world.keyring_entry("agely") is not None


async def test_unusable_keyring_entries_read_as_locked(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    """No unlock time, another format, a bare key or a future time: never a live session."""
    now = time.time()
    entries = {
        "old": json.dumps({"v": 1, "session": "s-old"}),
        # Version 1 had no data dir: which vault it opened is unknown.
        "legacy": json.dumps({"v": 1, "session": "s-legacy", "unlocked_at": now}),
        "vnext": json.dumps({"v": 3, "session": "s-vnext", "unlocked_at": now}),
        "bare": "s-bare",
        "future": json.dumps(world.key_entry("future", now + HOUR, "s-future")),
    }
    for name, raw in entries.items():
        session = json.loads(raw)["session"] if raw.startswith("{") else raw
        world.add_account(name, login_vault(flask_server, session))
        world.store_raw(name, raw)
    # A hand-made `secret-tool store service=bitwarden-cli account=handmade` entry.
    world.add_account("handmade", login_vault(flask_server, "s-handmade"))
    world.store_raw("handmade", "s-handmade", service="bitwarden-cli")
    async with Client(world.server(monkeypatch, data_dir)) as client:
        await open_page(client, f"{flask_server}/login")
        listing = parse_listing(await _call(client, "list_credentials"))
        filled = await _call(
            client,
            "fill_credential",
            ref=ref("handmade", LOGIN_ID),
            field="password",
            selector="#password",
        )
    assert listing.count == 0, listing
    assert listing.locked == ("old", "legacy", "vnext", "bare", "future", "handmade"), listing
    assert filled == "locked: handmade"
    for name in ("old", "legacy", "vnext", "bare", "handmade"):
        assert world.calls(name) == [], name
    assert world.commands("future") == ["lock"], "an untrustworthy age is expired"
    assert world.keyring_raw("future") is None
    assert world.keyring_raw("handmade", service="bitwarden-cli") == "s-handmade"


async def test_listing_spans_accounts_and_names_the_locked_one(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    """One account locked and one failing never hide the account that answers."""
    world.add_account("agely", login_vault(flask_server, AGELY_SESSION))
    world.add_account("perso", login_vault(flask_server, PERSO_SESSION))
    world.add_account("broken", login_vault(flask_server, "broken-session"))
    _break_listing(world, "broken")
    world.store_session("agely", unlocked_at=time.time())
    world.store_session("broken", unlocked_at=time.time())
    async with Client(world.server(monkeypatch, data_dir)) as client:
        await open_page(client, f"{flask_server}/login")
        text = await _call(client, "list_credentials")
        listing = parse_listing(text)
    assert text.endswith(" | locked: perso | unavailable: broken"), text
    assert listing.domain == "127.0.0.1"
    assert set(listing.entries) == {ref("agely", LOGIN_ID)}, listing
    entry = listing.entries[ref("agely", LOGIN_ID)]
    assert entry.fields == ("username", "password", "totp"), entry
    assert entry.user == "agent@example.test", entry
    assert world.calls("perso") == []
    assert all(c["appdata"] == str(world.appdata("agely")) for c in world.calls("agely"))


async def test_every_profile_reaches_every_account(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    world.add_account("agely", login_vault(flask_server, AGELY_SESSION))
    world.add_account("perso", login_vault(flask_server, PERSO_SESSION))
    now = time.time()
    world.store_session("agely", unlocked_at=now)
    world.store_session("perso", unlocked_at=now)
    both = {ref("agely", LOGIN_ID), ref("perso", LOGIN_ID)}
    async with Client(world.server(monkeypatch, data_dir)) as client:
        blank = await _call(client, "list_credentials")
        listings = {}
        for profile in ("test", "other"):
            await open_page(client, f"{flask_server}/login", profile=profile)
            listings[profile] = parse_listing(await _call(client, "list_credentials", profile))
        ghost = await _call(
            client,
            "fill_credential",
            ref=ref("ghost", LOGIN_ID),
            field="password",
            selector="#password",
        )
    assert blank == "refused: page is not http(s)"
    assert {p: set(lst.entries) for p, lst in listings.items()} == dict.fromkeys(listings, both)
    assert ghost == "refused: unknown credential"


async def test_a_vault_locked_behind_our_back_reports_locked(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    """A stored key bw no longer accepts means locked, and the dead key is dropped."""
    _single_account(world, flask_server)
    world.store_session("agely", unlocked_at=time.time(), session="revoked-" + make_id(9))
    async with Client(world.server(monkeypatch, data_dir)) as client:
        await open_page(client, f"{flask_server}/login")
        listing = parse_listing(await _call(client, "list_credentials"))
    assert listing.locked == ("agely",), listing
    assert world.keyring_entry("agely") is None
    assert all(not c["session_ok"] for c in world.calls("agely"))


async def test_accounts_are_listed_concurrently(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    """Each bw call pays a node start-up, so accounts must not queue behind each other.

    agely's ``list collections`` is held until perso's first bw call is recorded: a
    sequential walk would reach perso only after agely had finished.
    """
    world.add_account("agely", login_vault(flask_server, AGELY_SESSION))
    world.add_account("perso", login_vault(flask_server, PERSO_SESSION))
    world.edit_vault(
        "agely", hold={"list collections": str(world.appdata("perso") / "calls.jsonl")}
    )
    now = time.time()
    world.store_session("agely", unlocked_at=now)
    world.store_session("perso", unlocked_at=now)
    async with Client(world.server(monkeypatch, data_dir)) as client:
        await open_page(client, f"{flask_server}/login")
        listing = parse_listing(await _call(client, "list_credentials"))
    assert set(listing.entries) == {ref("agely", LOGIN_ID), ref("perso", LOGIN_ID)}, listing
    perso_first = min(call["time"] for call in world.calls("perso"))
    agely_last = max(call["time"] for call in world.calls("agely"))
    assert perso_first < agely_last, (world.calls("agely"), world.calls("perso"))
