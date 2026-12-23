"""The ``bw`` process itself: what an abandoned call leaves behind, which ids reach it.

The last 2 tests are the Windows wording and spawn flags, which no POSIX run can observe:
they stay tests of the 2 functions that choose them.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from typing import TYPE_CHECKING

from fastmcp import Client

from camoufox_mcp.config_bitwarden import AccountConfig
from camoufox_mcp.credentials.bw_cli import CREATE_NO_WINDOW, spawn_flags
from camoufox_mcp.credentials.cli import login_hint
from tests.credentials_harness import CredentialWorld, login_item, uri
from tests.credentials_vaults import (
    AGELY_SESSION,
    COLLECTION_AGENTS,
    LOGIN_ID,
    MATCH_EXACT,
    login_vault,
    ref,
)
from tests.fake_bw_launcher import process_alive
from tests.helpers import isolate_camoufox_env, open_page, tool_text
from tests.stdio_server import stdio_client
from tests.waits import poll_until

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

# Under the fake's own hold deadline (30 s): a process only that timeout ends fails it.
GONE_DEADLINE_S = 15.0


async def test_a_server_that_goes_mid_call_leaves_no_bw_process_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    """The client disconnects while ``bw`` is answering: nothing keeps running against
    the vault's data dir, where it would hold the lock the next command needs."""
    world = CredentialWorld(tmp_path)
    world.add_account("agely", login_vault(flask_server, AGELY_SESSION))
    world.store_session("agely", unlocked_at=time.time())
    world.edit_vault("agely", hold={"get item": str(tmp_path / "never-released")})
    world.apply(monkeypatch)
    isolate_camoufox_env(monkeypatch, data_dir, **world.env())
    world.assert_sealed()

    async def held() -> list[dict]:
        return [c for c in world.calls("agely") if c["argv"][:2] == ["get", "item"]]

    args = {"profile": "test", "ref": ref("agely", LOGIN_ID), "field": "password"}
    async with stdio_client() as client:
        await open_page(client, f"{flask_server}/login")
        fill = asyncio.create_task(
            client.call_tool("fill_credential", {**args, "selector": "#password"})
        )
        calls, seen = await poll_until(held, bool)
        assert seen, "the held bw call never started"
        assert process_alive(calls[0]["pid"])
        fill.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await fill

    async def alive() -> bool:
        return process_alive(calls[0]["pid"])

    _, gone = await poll_until(alive, lambda up: not up, deadline=GONE_DEADLINE_S)
    assert gone, f"bw process {calls[0]['pid']} outlived its server"


async def test_an_id_cmd_would_reinterpret_never_reaches_bw(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    """``bw.cmd`` hands its arguments to cmd.exe, which acts on ``&``, ``|``, ``^``,
    ``%`` and quotes: such an id is refused, from the agent or from the vault itself."""
    hostile = ("x&calc", "x|y", "^x", "%PATH%", '"x"', "x y")
    world = CredentialWorld(tmp_path)
    items = [
        login_item(
            item_id,
            f"Hostile {n}",
            username="u",
            password="made-up",
            uris=[uri(f"{flask_server}/login", MATCH_EXACT)],
            collection_ids=(COLLECTION_AGENTS,),
        )
        for n, item_id in enumerate(hostile[::2])
    ]
    world.add_account("agely", login_vault(flask_server, AGELY_SESSION, *items))
    world.store_session("agely", unlocked_at=time.time())

    async with Client(world.server(monkeypatch, data_dir)) as client:
        await open_page(client, f"{flask_server}/login")
        await client.call_tool("list_credentials", {"profile": "test"})
        for item_id in hostile:
            args = {"profile": "test", "ref": ref("agely", item_id), "field": "password"}
            filled = tool_text(
                await client.call_tool("fill_credential", {**args, "selector": "#password"})
            )
            assert filled != "ok", (item_id, filled)

    sent = [arg for call in world.calls("agely") for arg in call["argv"]]
    assert "list" in sent, "the vault was never read, so nothing was proved"
    assert [arg for arg in sent if arg in hostile] == []


def test_spawns_open_no_console_window_on_windows_only() -> None:
    assert spawn_flags("win32") == {"creationflags": CREATE_NO_WINDOW}
    assert spawn_flags("linux") == {}


def test_the_login_hint_speaks_powershell_on_windows(tmp_path: Path) -> None:
    account = AccountConfig("agely", tmp_path / "it's here", 3600.0)
    quoted = str(account.appdata_dir).replace("'", "''")
    assert login_hint(account, platform="win32") == (
        f"not logged in: run $env:BITWARDENCLI_APPDATA_DIR='{quoted}'; bw login "
        "(add --sso for an SSO organization)"
    )
