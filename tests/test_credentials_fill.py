"""Filling a sign-in form from the vault, by uid and by selector, then submitting it.

What the site received is read from the Flask side (``tests.server_login``), never
through a tool, so the redaction the tools apply cannot hide a wrong value. Real
Camoufox and Flask, a fake ``bw`` and keyring.
"""

from __future__ import annotations

import gc
import time
from typing import TYPE_CHECKING

import pytest
from fastmcp import Client

from camoufox_mcp.credentials.secret import Secret
from camoufox_mcp.credentials.vault import CredentialSummary, Resolved
from tests import server_login
from tests.credentials_harness import SKIP_ON_WINDOWS, CredentialWorld, login_item, uri
from tests.credentials_vaults import (
    AGELY_SESSION,
    CODE_REFUSED,
    COLLECTION_AGENTS,
    LOGIN_ID,
    LOGIN_PASSWORD,
    LOGIN_TOTP_CODE,
    LOGIN_TOTP_SEED,
    LOGIN_USER,
    MATCH_EXACT,
    login_vault,
    make_id,
    ref,
)
from tests.helpers import (
    extract_uid,
    goto_and_find,
    snapshot_text,
    telemetry_records,
    tool_text,
)
from tests.waits import poll_until

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = SKIP_ON_WINDOWS

NO_TOTP_ID = make_id(401)
NO_TOTP_PASSWORD = "Pw-NoTotp-4Fs8"


@pytest.fixture
def world(tmp_path: Path, flask_server: str) -> CredentialWorld:
    world = CredentialWorld(tmp_path)
    no_totp = login_item(
        NO_TOTP_ID,
        "No TOTP",
        username=None,
        password=NO_TOTP_PASSWORD,
        uris=[uri(f"{flask_server}/login", MATCH_EXACT)],
        collection_ids=(COLLECTION_AGENTS,),
    )
    world.add_account("agely", login_vault(flask_server, AGELY_SESSION, no_totp))
    world.store_session("agely", unlocked_at=time.time())
    return world


async def _fill(client: Client, item_ref: str, field: str, **target: str) -> str:
    args = {"profile": "test", "ref": item_ref, "field": field, **target}
    return tool_text(await client.call_tool("fill_credential", args))


async def _submitted(count: int) -> list[dict[str, str]]:
    submissions, landed = await poll_until(
        lambda: _copy(server_login.SUBMISSIONS), lambda found: len(found) >= count
    )
    assert landed, f"the sign-in form was not submitted: {submissions}"
    return submissions


async def _copy(values: list[dict[str, str]]) -> list[dict[str, str]]:
    return list(values)


async def test_fill_by_uid_and_selector_submits_the_vault_values(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    server_login.SUBMISSIONS.clear()
    login = ref("agely", LOGIN_ID)
    async with Client(world.server(monkeypatch, data_dir)) as client:
        email_uid = await goto_and_find(client, f"{flask_server}/login", "test", "Email")
        otp_uid = extract_uid(await snapshot_text(client, "test"), "One-time code")
        results = [
            await _fill(client, login, "username", uid=email_uid),
            await _fill(client, login, "password", selector="input[name=password]"),
            await _fill(client, login, "totp", uid=otp_uid),
        ]
        await client.call_tool("click", {"profile": "test", "selector": "#sign-in"})
        submissions = await _submitted(1)

    assert results == ["ok", "ok", "ok"], results
    assert submissions == [
        {"email": LOGIN_USER, "password": LOGIN_PASSWORD, "otp": LOGIN_TOTP_CODE}
    ]
    commands = world.commands("agely")
    assert f"get totp {LOGIN_ID}" in commands, commands
    assert all(c["appdata"] == str(world.appdata("agely")) for c in world.calls("agely"))
    assert all("--nointeraction" in c["argv"] for c in world.calls("agely"))


async def test_fill_refusals_and_their_telemetry(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    """A missing field and a bad field word are refused; each record says what happened."""
    async with Client(world.server(monkeypatch, data_dir)) as client:
        await goto_and_find(client, f"{flask_server}/login", "test", "Email")
        no_totp = await _fill(client, ref("agely", NO_TOTP_ID), "totp", selector="#otp")
        no_user = await _fill(client, ref("agely", NO_TOTP_ID), "username", selector="#email")
        bad_field = await _fill(client, ref("agely", LOGIN_ID), "pin", selector="#otp")
        ok = await _fill(client, ref("agely", LOGIN_ID), "password", selector="#password")
        listing = tool_text(await client.call_tool("list_credentials", {"profile": "test"}))

    assert no_totp == "refused: credential has no totp"
    assert no_user == "refused: credential has no username"
    assert bad_field.startswith("Error: ValueError: invalid field 'pin'; valid values: "), bad_field
    assert ok == "ok"
    assert listing.startswith("2 credential(s) for 127.0.0.1: "), listing

    records = {
        (r["tool"], r["args"].get("field")): r
        for r in telemetry_records(data_dir / "logs" / "test.jsonl")
        if r["tool"] in ("fill_credential", "list_credentials")
    }
    filled = records[("fill_credential", "password")]["credential"]
    assert filled == {
        "ref": ref("agely", LOGIN_ID),
        "account": "agely",
        "domain": "127.0.0.1",
        "field": "password",
        "result": "ok",
    }, filled
    refused = records[("fill_credential", "totp")]["credential"]
    assert refused["result"] == "refused" and refused["account"] == "agely", refused
    listed = records[("list_credentials", None)]["credential"]
    assert listed == {"domain": "127.0.0.1", "count": 2, "locked": [], "unavailable": []}, listed


async def test_fill_refuses_an_element_that_is_not_a_text_field(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    """A checkbox would be toggled and a button clicked: refused before any key."""
    server_login.SUBMISSIONS.clear()
    login = ref("agely", LOGIN_ID)
    async with Client(world.server(monkeypatch, data_dir)) as client:
        await goto_and_find(client, f"{flask_server}/login", "test", "Email")
        checkbox = await _fill(client, login, "password", selector="#remember")
        button = await _fill(client, login, "password", selector="#sign-in")
        checked = tool_text(
            await client.call_tool(
                "get_element", {"profile": "test", "prop": "state", "selector": "#remember"}
            )
        )

    assert checkbox == "refused: element <input> is not a text field", checkbox
    assert button == "refused: element <button> is not a text field", button
    assert "checked=false" in checked, checked
    assert server_login.SUBMISSIONS == [], "the button was clicked"


async def test_a_secret_goes_only_into_its_own_kind_of_field_and_never_renders(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    """A password only into type=password, a code only into a text-like <input>; once typed,
    no snapshot, ``find`` or ``get_element`` shows the value, whatever the field's type."""
    login = ref("agely", LOGIN_ID)
    async with Client(world.server(monkeypatch, data_dir)) as client:
        await goto_and_find(client, f"{flask_server}/login", "test", "Email")
        refusals = [
            await _fill(client, login, "password", selector="#q"),
            await _fill(client, login, "password", selector="#otp"),
            await _fill(client, login, "password", selector="#notes"),
            await _fill(client, login, "totp", selector="#notes"),
        ]
        typed = [
            await _fill(client, login, "totp", selector="#otp"),
            await _fill(client, login, "username", selector="#q"),
        ]
        snapshot = await snapshot_text(client, "test")
        found = tool_text(
            await client.call_tool("find", {"profile": "test", "label": "One-time code"})
        )
        read = tool_text(
            await client.call_tool(
                "get_element", {"profile": "test", "prop": "value", "selector": "#otp"}
            )
        )
        notes = tool_text(
            await client.call_tool(
                "get_element", {"profile": "test", "prop": "value", "selector": "#notes"}
            )
        )

    assert refusals == [
        "refused: a password goes only into an <input type=password>",
        "refused: a password goes only into an <input type=password>",
        "refused: a password goes only into an <input type=password>",
        CODE_REFUSED,
    ], refusals
    assert typed == ["ok", "ok"], typed
    code_len = len(LOGIN_TOTP_CODE)
    for rendered in (snapshot, found, read):
        assert LOGIN_TOTP_CODE not in rendered, rendered
        assert f"<redacted {code_len} chars>" in rendered, rendered
    # A username is no secret, but it was typed from the vault: elided all the same.
    assert LOGIN_USER not in snapshot, snapshot
    assert LOGIN_PASSWORD not in notes and LOGIN_TOTP_CODE not in notes, notes
    log = (data_dir / "logs" / "test.jsonl").read_text(encoding="utf-8")
    assert LOGIN_TOTP_CODE not in log
    assert LOGIN_PASSWORD not in log


def _held_by_the_server(values: set[str]) -> list[str]:
    """Server objects (camoufox_mcp types) holding one of ``values``, 2 levels down."""
    found: list[str] = []
    for obj in gc.get_objects():
        if not str(getattr(type(obj), "__module__", "")).startswith("camoufox_mcp"):
            continue
        for child in gc.get_referents(obj):
            members = child.values() if isinstance(child, dict) else [child]
            if isinstance(child, list | tuple):
                members = child
            for member in members:
                if isinstance(member, str) and member in values:
                    found.append(type(obj).__qualname__)
    return found


async def test_no_secret_outlives_the_fill(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    """D5: once a fill returns, the server process holds no password, code or session."""
    login = ref("agely", LOGIN_ID)
    async with Client(world.server(monkeypatch, data_dir)) as client:
        await goto_and_find(client, f"{flask_server}/login", "test", "Email")
        results = [
            await _fill(client, login, field, selector=selector)
            for field, selector in (("password", "#password"), ("totp", "#otp"))
        ]
        await client.call_tool("list_credentials", {"profile": "test"})
        gc.collect()
        secrets = [obj for obj in gc.get_objects() if isinstance(obj, Secret | Resolved)]
        held = _held_by_the_server(
            {LOGIN_PASSWORD, LOGIN_TOTP_CODE, LOGIN_TOTP_SEED, AGELY_SESSION, NO_TOTP_PASSWORD}
        )

    # The probes can see a retained value: a canary held the same way is found.
    canary_value = "canary-" + LOGIN_ID
    canary = (Secret(canary_value), CredentialSummary(login, canary_value, None, ()))
    assert any(obj is canary[0] for obj in gc.get_objects() if isinstance(obj, Secret))
    found = sorted(_held_by_the_server({canary_value}))
    assert found == ["CredentialSummary", "Secret"], f"probe is blind: {found}"
    del canary

    assert results == ["ok", "ok"], results
    assert secrets == [], f"{len(secrets)} secret holder(s) still alive"
    assert held == [], held
    # Re-asked every time: 2 fills and 1 listing each read the keyring and ran bw anew.
    commands = world.commands("agely")
    assert commands.count(f"get item {LOGIN_ID}") == 2, commands
    assert commands.count("list collections") == 3, commands
