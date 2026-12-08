"""A matching page that misbehaves while ``fill_credential`` types, and what it gets.

Every key is bound to the field that passed the gate and to a page the item matches:
focus moved by a hostile handler, an <iframe> taking focus, a one-time-code widget
advancing to its next box, a URL changed before or during typing. Each is a refusal, and
nothing lands outside the checked field. A getter the focus check reads, replaced to
throw with what was typed, gets nothing out, whether or not the check ever reaches it,
and a GET form never shows the secret through the network tools. Real Camoufox and
Flask, a fake ``bw`` and keyring.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import TYPE_CHECKING

import pytest
from fastmcp import Client

from tests.credentials_harness import CredentialWorld, VaultSpec, login_item, uri
from tests.credentials_vaults import (
    AGELY_SESSION,
    COLLECTION_AGENTS,
    LOGIN_TOTP_CODE,
    LOGIN_TOTP_SEED,
    MATCH_STARTS_WITH,
    make_id,
    ref,
    standard_containers,
)
from tests.helpers import evaluate, goto_and_find, snapshot_text, tool_text
from tests.waits import poll_tool_or_last, poll_until

if TYPE_CHECKING:
    from pathlib import Path


HOSTILE_ID = make_id(601)
HOSTILE_PASSWORD = "zq7-Pw-5kRt9Hx"
FOCUS_LEFT = "refused: focus left the field while typing"
FIELD_LENGTHS = "[pw.value.length, document.getElementById('decoy').value.length]"
TYPING_FAILED = "Error: CredentialError: typing the credential failed: ValueError"
# What /hostile?mode=throw says of its own trap, in the DOM: "armed", then "sprung".
TRAP_STATE = "document.documentElement.getAttribute('data-trap')"
# The trap throws once the field holds 3 characters, so a sprung one stopped typing there.
TRAP_THRESHOLD = 3
# The first Firefox major whose driver evaluates in a world of its own.
ISOLATED_WORLD_MAJOR = 159
# How many characters each box of the one-time-code widget holds.
BOX_LENGTHS = (
    "(() => { const out = []; const boxes = document.querySelectorAll('.box');"
    " for (let i = 0; i < boxes.length; i++) out.push(boxes[i].value.length);"
    " return out; })()"
)
# How long /hostile?mode=slowboxes kept the last key in its handler, as it measured it,
# against how long the browser lets a key stay down before repeating it.
WIDGET_BUSY_MS = "Number(document.documentElement.getAttribute('data-busy-ms'))"
REPEAT_DELAY_MS = 500


@pytest.fixture
def world(tmp_path: Path, flask_server: str) -> CredentialWorld:
    world = CredentialWorld(tmp_path)
    collections, folders = standard_containers()
    item = login_item(
        HOSTILE_ID,
        "Hostile",
        username="hostile@example.test",
        password=HOSTILE_PASSWORD,
        totp=LOGIN_TOTP_SEED,
        uris=[
            uri(f"{flask_server}/hostile", MATCH_STARTS_WITH),
            uri(f"{flask_server}/get-login", MATCH_STARTS_WITH),
        ],
        collection_ids=(COLLECTION_AGENTS,),
    )
    vault = VaultSpec(
        session=AGELY_SESSION,
        collections=collections,
        folders=folders,
        items=[item],
        totp={HOSTILE_ID: LOGIN_TOTP_CODE},
    )
    world.add_account("agely", vault)
    world.store_session("agely", unlocked_at=time.time())
    return world


async def _fill(client: Client, field: str, selector: str) -> str:
    args = {"profile": "test", "ref": ref("agely", HOSTILE_ID), "field": field}
    return tool_text(await client.call_tool("fill_credential", {**args, "selector": selector}))


async def test_keys_never_follow_focus_a_page_moves_away_from_the_field(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    """A focus handler queueing ``decoy.focus()`` or ``frame.focus()`` catches nothing."""
    async with Client(world.server(monkeypatch, data_dir)) as client:
        await goto_and_find(client, f"{flask_server}/hostile?mode=decoy", "test", "Decoy")
        decoy = await _fill(client, "password", "#pw")
        decoy_lengths = await evaluate(client, "test", FIELD_LENGTHS)
        decoy_snapshot = await snapshot_text(client, "test")

        await goto_and_find(client, f"{flask_server}/hostile?mode=iframe", "test", "Decoy")
        framed = await _fill(client, "password", "#pw")
        inner = await evaluate(
            client,
            "test",
            "document.getElementById('frame').contentDocument.getElementById('inner').value.length",
        )

    assert decoy == FOCUS_LEFT, decoy
    assert json.loads(decoy_lengths) == [0, 0], decoy_lengths
    assert HOSTILE_PASSWORD[:1] not in decoy_snapshot.split("Decoy", 1)[1].split("\n", 1)[0]
    assert framed == FOCUS_LEFT, framed
    assert inner == "0", inner


async def test_a_code_never_spills_into_the_next_box_of_an_otp_widget(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    """A widget advancing focus on input gets 1 digit, in the marked box, then a refusal."""
    async with Client(world.server(monkeypatch, data_dir)) as client:
        await goto_and_find(client, f"{flask_server}/hostile?mode=boxes", "test", "Digit 0")
        result = await _fill(client, "totp", "#box0")
        lengths = await evaluate(client, "test", BOX_LENGTHS)
        snapshot = await snapshot_text(client, "test")

    assert result == FOCUS_LEFT, result
    assert json.loads(lengths) == [1, 0, 0, 0, 0, 0], lengths
    digit_lines = [line for line in snapshot.splitlines() if "Digit" in line]
    assert len(digit_lines) == 6, snapshot
    assert "<redacted 1 chars>" in digit_lines[0], digit_lines
    assert all("value=" not in line for line in digit_lines[1:]), digit_lines
    assert LOGIN_TOTP_CODE[0] + LOGIN_TOTP_CODE[1] not in snapshot


async def test_a_key_the_widget_is_slow_to_handle_is_not_repeated_into_the_next_box(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    """The browser repeats a key held 500 ms, and a repeat follows focus unchecked.

    The same widget, on a page whose keydown handler keeps each key longer than that.
    With the driver's own press, whose release waits for the page, the first digit was
    typed again into the box focus had advanced to, with no check in between (measured
    on 159.0-beta.43 with a bare driver: 8 presses of 8 repeated). The page says how
    long it kept the key, so the claim is not made on a widget that was fast after all.
    """
    async with Client(world.server(monkeypatch, data_dir)) as client:
        await goto_and_find(client, f"{flask_server}/hostile?mode=slowboxes", "test", "Digit 0")
        result = await _fill(client, "totp", "#box0")
        lengths = await evaluate(client, "test", BOX_LENGTHS)
        busy_ms = await evaluate(client, "test", WIDGET_BUSY_MS)

    assert json.loads(busy_ms) >= REPEAT_DELAY_MS, f"the widget kept its key {busy_ms} ms"
    assert result == FOCUS_LEFT, result
    assert json.loads(lengths) == [1, 0, 0, 0, 0, 0], lengths


async def test_a_url_change_before_or_while_typing_is_refused(
    world: CredentialWorld,
    monkeypatch: pytest.MonkeyPatch,
    data_dir: Path,
    flask_server: str,
    tmp_path: Path,
) -> None:
    """A same-document move away from the item's URIs: before typing (while ``bw``
    answers), and mid-typing (from the page's own key handler)."""
    gate = tmp_path / "release-get-item"
    world.edit_vault("agely", hold={"get item": str(gate)})
    async with Client(world.server(monkeypatch, data_dir)) as client:
        await goto_and_find(client, f"{flask_server}/hostile?mode=plain", "test", "Decoy")
        fill = asyncio.create_task(_fill(client, "password", "#pw"))
        _, inside = await poll_until(
            lambda: asyncio.to_thread(world.commands, "agely"),
            lambda commands: any(c.startswith("get item") for c in commands),
        )
        moved = await evaluate(
            client, "test", "history.pushState(null, '', '/elsewhere'); location.pathname"
        )
        gate.write_text("go", encoding="utf-8")
        before = await fill
        before_lengths = await evaluate(client, "test", FIELD_LENGTHS)

        await goto_and_find(client, f"{flask_server}/hostile?mode=typepush", "test", "Decoy")
        during = await _fill(client, "password", "#pw")
        during_lengths = await evaluate(client, "test", FIELD_LENGTHS)

    assert inside, world.commands("agely")
    assert json.loads(moved) == "/elsewhere", moved
    assert before == "refused: page changed before typing", before
    assert json.loads(before_lengths) == [0, 0], before_lengths
    assert during == "refused: page changed while typing", during
    assert json.loads(during_lengths) == [1, 0], during_lengths


async def test_a_trap_on_the_focus_check_never_gets_the_typed_value_out(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    """The page replaces a getter the focus check reads, to throw with the field's content.

    From 159 the check runs in the driver's own world, which Camoufox keeps out of the
    page's reach: the trap must stay armed and the field be filled in full, so a check
    routed back through the page's world fails here. On a build whose driver shares the
    page's world (152.0.4-beta.28) the trap may be sprung, and typing then stops on an
    error naming its type alone. The page says which happened, and on every build
    nothing it threw reaches the result or the log.
    """
    async with Client(world.server(monkeypatch, data_dir)) as client:
        await goto_and_find(client, f"{flask_server}/hostile?mode=throw", "test", "Decoy")
        result = await _fill(client, "password", "#pw")
        trap = json.loads(await evaluate(client, "test", TRAP_STATE))
        lengths = await evaluate(client, "test", FIELD_LENGTHS)

    outcomes = {
        "armed": ("ok", [len(HOSTILE_PASSWORD), 0]),
        "sprung": (TYPING_FAILED, [TRAP_THRESHOLD, 0]),
    }
    allowed = {"armed"} if _driver_world_is_isolated() else set(outcomes)
    assert trap in allowed, (trap, result, lengths)
    assert (result, json.loads(lengths)) == outcomes[trap], (trap, result, lengths)
    log = (data_dir / "logs" / "test.jsonl").read_text(encoding="utf-8")
    for channel in (result, log):
        assert "leak:" not in channel
        assert HOSTILE_PASSWORD[:3] not in channel


def _driver_world_is_isolated() -> bool:
    """Whether the build under test gives the driver a world of its own (159 on).

    Read off the config this test's server was built from: an unpinned server chases the
    newest build, which is past that line.
    """
    from camoufox_mcp.config import ServerConfig

    version = ServerConfig.from_env().browser_version
    return version is None or int(version.split(".", 1)[0]) >= ISOLATED_WORLD_MAJOR


async def test_a_get_form_never_shows_the_secret_through_the_network_tools(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    """The browser encodes the typed password into the request URL: its query is withheld."""
    async with Client(world.server(monkeypatch, data_dir)) as client:
        await goto_and_find(client, f"{flask_server}/get-login", "test", "Password")
        filled = await _fill(client, "password", "#password")
        await client.call_tool("click", {"profile": "test", "selector": "#go"})
        listing = await poll_tool_or_last(
            client,
            "list_network_requests",
            {"profile": "test", "include_preserved": True},
            lambda text: _submitted_line(text) is not None,
        )
        line = _submitted_line(listing)
        assert line is not None, listing
        reqid = int(line.split("]", 1)[0].lstrip("["))
        detail = tool_text(
            await client.call_tool(
                "get_network_request", {"profile": "test", "reqid": reqid, "include_body": False}
            )
        )

    assert filled == "ok", filled
    query = f"password={HOSTILE_PASSWORD}"
    assert line.endswith(f"/get-login?<redacted {len(query)} chars>"), line
    request_line = detail.splitlines()[0]
    assert request_line.endswith(f"/get-login?<redacted {len(query)} chars>"), detail
    for rendered in (line, request_line):
        assert HOSTILE_PASSWORD not in rendered


def _submitted_line(listing: str) -> str | None:
    """The listing line of the GET submission, once it has a status."""
    for line in listing.splitlines():
        if "/get-login?" in line and " pending " not in line:
            return line
    return None
