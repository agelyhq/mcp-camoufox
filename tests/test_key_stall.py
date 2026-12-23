"""A driver suspended in the middle of a key press never leaves a wrong value unsaid.

Seen in a full run: a password field held 12 characters where 11 had been typed. The
machine had suspended the driver between the press of 1 key and its release, and the
browser repeats a key that stays down 500 ms. ``tests/driver_stall.py`` makes that stall
happen on a chosen key. Each scenario reads from the page that a key really was repeated,
so none can pass on a run where the browser repeated nothing. Real Camoufox and Flask, a
fake vault.
"""

from __future__ import annotations

import json
import time
from typing import TYPE_CHECKING

import pytest
from fastmcp import Client

from tests.credentials_harness import CredentialWorld
from tests.credentials_vaults import AGELY_SESSION, LOGIN_ID, LOGIN_PASSWORD, login_vault, ref
from tests.driver_stall import stall_on_key
from tests.helpers import PROFILE, evaluate, goto_and_find, open_and_snapshot, tool_text

if TYPE_CHECKING:
    from pathlib import Path

    from fastmcp import FastMCP

# Counts, in the page, the keydowns the browser flags as repeats of a held key.
COUNT_REPEATS_JS = (
    "(() => { window.__repeats = 0; document.addEventListener('keydown',"
    " (e) => { if (e.repeat) window.__repeats++; }, true); return 1; })()"
)
# Makes the page's search field a chat box: Enter sends what it holds and empties it.
SEND_ON_ENTER_JS = (
    "(() => { window.__sent = 0; const box = document.getElementById('query');"
    " box.addEventListener('keydown', (e) => { if (e.key !== 'Enter') return;"
    " e.preventDefault(); window.__sent++; box.value = ''; }); return 1; })()"
)
TYPED = "hunter2read"
STALLED_KEY = "r"
# More stalls than a fill has attempts: every attempt meets one.
EVERY_ATTEMPT = 10
REFUSED = "refused: a key may have been typed twice; the field may hold a wrong value"


async def _repeats(client: Client) -> int:
    return json.loads(await evaluate(client, PROFILE, "window.__repeats"))


async def _value(client: Client, element_id: str) -> str:
    script = f"document.getElementById('{element_id}').value"
    return json.loads(await evaluate(client, PROFILE, script))


async def _fill(client: Client, selector: str, value: str, **more: object) -> str:
    args = {"profile": PROFILE, "selector": selector, "value": value, **more}
    return tool_text(await client.call_tool("fill", args))


async def test_a_fill_the_stall_doubled_is_typed_again(
    mcp_server: FastMCP, monkeypatch: pytest.MonkeyPatch, flask_server: str
) -> None:
    stall_on_key(monkeypatch, STALLED_KEY)
    async with Client(mcp_server) as client:
        await open_and_snapshot(client, f"{flask_server}/secrets")
        await evaluate(client, PROFILE, COUNT_REPEATS_JS)

        result = await _fill(client, "#account-password", TYPED)

        assert await _repeats(client) >= 1, "the browser repeated no key"
        assert await _value(client, "account-password") == TYPED
        assert result == f"Filled <input> with {len(TYPED)} chars via #account-password"


async def test_a_value_no_attempt_could_type_is_reported(
    mcp_server: FastMCP, monkeypatch: pytest.MonkeyPatch, flask_server: str
) -> None:
    """``fill`` and ``fill_form`` say the field is wrong, without quoting what it holds."""
    stall_on_key(monkeypatch, STALLED_KEY, times=EVERY_ATTEMPT)
    async with Client(mcp_server) as client:
        uid = await goto_and_find(client, f"{flask_server}/secrets", PROFILE, "Search")
        await evaluate(client, PROFILE, COUNT_REPEATS_JS)

        filled = await _fill(client, "#account-password", TYPED)
        held = await _value(client, "account-password")
        fields = [{"uid": uid, "value": STALLED_KEY}]
        form = tool_text(
            await client.call_tool("fill_form", {"profile": PROFILE, "fields": fields})
        )

        assert await _repeats(client) >= 1, "the browser repeated no key"
        assert held != TYPED
        assert "the browser may have repeated a key" in filled, filled
        assert held not in filled and TYPED not in filled, filled
        assert form.startswith("Filled 1 field(s)\nfield 0 (uid "), form
        assert "the browser may have repeated a key" in form, form


async def test_text_added_to_a_field_is_reported_and_never_cleared(
    mcp_server: FastMCP, monkeypatch: pytest.MonkeyPatch, flask_server: str
) -> None:
    stall_on_key(monkeypatch, STALLED_KEY)
    async with Client(mcp_server) as client:
        await open_and_snapshot(client, f"{flask_server}/secrets")
        await _fill(client, "#query", "keep ")
        await evaluate(client, PROFILE, COUNT_REPEATS_JS)

        result = await _fill(client, "#query", TYPED, clear_first=False)

        assert await _repeats(client) >= 1, "the browser repeated no key"
        assert (await _value(client, "query")).startswith("keep hunter")
        assert "the browser may have repeated a key" in result, result


async def test_a_message_its_own_enter_sent_is_never_typed_again(
    mcp_server: FastMCP, monkeypatch: pytest.MonkeyPatch, flask_server: str
) -> None:
    """A chat box is empty once sent: typing the value again would send it twice."""
    stall_on_key(monkeypatch, STALLED_KEY)
    async with Client(mcp_server) as client:
        await open_and_snapshot(client, f"{flask_server}/secrets")
        await evaluate(client, PROFILE, COUNT_REPEATS_JS)
        await evaluate(client, PROFILE, SEND_ON_ENTER_JS)

        result = await _fill(client, "#query", f"{TYPED}\n")

        assert await _repeats(client) >= 1, "the browser repeated no key"
        assert json.loads(await evaluate(client, PROFILE, "window.__sent")) == 1
        assert "the browser may have repeated a key" in result, result


@pytest.mark.parametrize(
    ("stalls", "answer"), [(1, "ok"), (EVERY_ATTEMPT, REFUSED)], ids=["once", "every attempt"]
)
async def test_a_vault_password_the_stall_doubled_is_typed_again_or_refused(
    monkeypatch: pytest.MonkeyPatch,
    data_dir: Path,
    tmp_path: Path,
    flask_server: str,
    stalls: int,
    answer: str,
) -> None:
    """The site gets the vault's password, or the agent hears that it would not have."""
    world = CredentialWorld(tmp_path)
    world.add_account("agely", login_vault(flask_server, AGELY_SESSION))
    world.store_session("agely", unlocked_at=time.time())
    stall_on_key(monkeypatch, LOGIN_PASSWORD[-1], times=stalls)
    async with Client(world.server(monkeypatch, data_dir)) as client:
        await goto_and_find(client, f"{flask_server}/login", PROFILE, "Email")
        await evaluate(client, PROFILE, COUNT_REPEATS_JS)

        args = {"profile": PROFILE, "ref": ref("agely", LOGIN_ID), "field": "password"}
        result = tool_text(
            await client.call_tool("fill_credential", {**args, "selector": "#password"})
        )

        assert await _repeats(client) >= 1, "the browser repeated no key"
        assert result == answer
        assert (await _value(client, "password") == LOGIN_PASSWORD) is (answer == "ok")
