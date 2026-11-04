"""Which field each secret may go into, and how a filled field reads back afterwards.

A one-time code goes into an <input> of type text, number, tel or password, never a
search box, an address, a date, a <textarea> or a contenteditable. A filled field reads
back as ``<redacted N chars>`` with N the length of what was typed, whatever path
elided it. A page that is not http(s) is refused before ``bw`` runs. Real Camoufox and
Flask, a fake ``bw`` and keyring.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

import pytest
from fastmcp import Client

from tests.credentials_harness import SKIP_ON_WINDOWS, CredentialWorld
from tests.credentials_vaults import (
    AGELY_SESSION,
    CODE_REFUSED,
    LOGIN_ID,
    LOGIN_PASSWORD,
    LOGIN_TOTP_CODE,
    login_vault,
    ref,
)
from tests.helpers import goto_and_find, open_page, tool_text

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = SKIP_ON_WINDOWS


@pytest.fixture
def world(tmp_path: Path, flask_server: str) -> CredentialWorld:
    world = CredentialWorld(tmp_path)
    world.add_account("agely", login_vault(flask_server, AGELY_SESSION))
    world.store_session("agely", unlocked_at=time.time())
    return world


async def _fill(client: Client, item_ref: str, field: str, **target: str) -> str:
    args = {"profile": "test", "ref": item_ref, "field": field, **target}
    return tool_text(await client.call_tool("fill_credential", args))


async def test_a_one_time_code_goes_only_into_a_text_number_tel_or_password_input(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    """Every other input type sends the code as something else: a search, an address."""
    login = ref("agely", LOGIN_ID)
    accepted = ("#otp", "#code-number", "#code-tel", "#code-pin")
    refused = ("#q", "#email", "#site", "#born", "#notes", "#rich")
    async with Client(world.server(monkeypatch, data_dir)) as client:
        await goto_and_find(client, f"{flask_server}/login", "test", "Email")
        typed = {s: await _fill(client, login, "totp", selector=s) for s in accepted}
        refusals = {s: await _fill(client, login, "totp", selector=s) for s in refused}
        values = {
            s: tool_text(
                await client.call_tool(
                    "get_element", {"profile": "test", "prop": "value", "selector": s}
                )
            )
            for s in accepted + refused
        }

    assert typed == dict.fromkeys(accepted, "ok"), typed
    assert refusals == dict.fromkeys(refused, CODE_REFUSED), refusals
    for selector in accepted:
        assert f"<redacted {len(LOGIN_TOTP_CODE)} chars>" in values[selector], values
    for selector, value in values.items():
        assert LOGIN_TOTP_CODE not in value, (selector, value)


async def test_a_filled_password_box_reads_back_with_the_length_of_the_password(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    """Elided once: a password box is elided by the read itself, and the vault mark must
    not elide that marker again and report the marker's length."""
    async with Client(world.server(monkeypatch, data_dir)) as client:
        await goto_and_find(client, f"{flask_server}/login", "test", "Email")
        filled = await _fill(client, ref("agely", LOGIN_ID), "password", selector="#password")
        read = tool_text(
            await client.call_tool(
                "get_element", {"profile": "test", "prop": "value", "selector": "#password"}
            )
        )

    assert filled == "ok", filled
    assert f"<redacted {len(LOGIN_PASSWORD)} chars>" in read, read
    assert read.count("<redacted") == 1, read
    assert LOGIN_PASSWORD not in read


async def test_a_page_that_is_not_web_is_refused_before_bw_runs(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    async with Client(world.server(monkeypatch, data_dir)) as client:
        await open_page(client, "about:blank")
        refused = await _fill(client, ref("agely", LOGIN_ID), "password", selector="body")

    assert refused == "refused: page is not http(s)", refused
    assert world.calls("agely") == [], world.calls("agely")
