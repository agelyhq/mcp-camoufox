"""The ``bw`` process itself: what each spawn carries, what an abandoned call leaves
behind, and the login command the CLI prints, for both shells on any OS.

Driven through ``BwRunner`` (the one public spawner of ``bw``) against the fake, whose
``hold`` keeps a call in flight until the test has seen it start.
"""

from __future__ import annotations

import asyncio
import contextlib
from typing import TYPE_CHECKING

import pytest

from camoufox_mcp.config import ServerConfig
from camoufox_mcp.config_bitwarden import AccountConfig
from camoufox_mcp.credentials.bw_cli import CREATE_NO_WINDOW, BwRunner, spawn_flags
from camoufox_mcp.credentials.cli import login_hint
from camoufox_mcp.credentials.errors import BitwardenUnavailableError
from camoufox_mcp.credentials.secret import Secret
from tests.credentials_harness import CredentialWorld, VaultSpec, make_id
from tests.credentials_vaults import AGELY_SESSION
from tests.fake_bw_launcher import process_alive
from tests.helpers import isolate_camoufox_env
from tests.waits import poll_until

if TYPE_CHECKING:
    from pathlib import Path

ITEM_ID = make_id(7)
# Under the fake's own hold deadline (30 s): a process only that timeout ends fails it.
GONE_DEADLINE_S = 15.0


RunnerWorld = tuple[CredentialWorld, BwRunner, AccountConfig]


@pytest.fixture
def runner_world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> RunnerWorld:
    """A sealed world, the runner the server would build, and the ``agely`` account."""
    world = CredentialWorld(tmp_path)
    world.add_account("agely", VaultSpec(session=AGELY_SESSION))
    isolate_camoufox_env(monkeypatch, tmp_path / "data", **world.env())
    world.apply(monkeypatch)
    config = ServerConfig.from_env().bitwarden
    assert config is not None
    account = config.account("agely")
    assert account is not None
    return world, BwRunner(config), account


async def test_an_abandoned_call_leaves_no_bw_process_behind(
    runner_world: RunnerWorld, tmp_path: Path
) -> None:
    """Cancelled mid-call, the runner kills the whole launcher chain: on Windows the
    fake runs under ``bw.cmd``'s cmd.exe, the shape of an npm install, and killing
    cmd.exe alone would leave the interpreter below it running against the data dir."""
    world, runner, account = runner_world
    world.edit_vault("agely", hold={"get item": str(tmp_path / "never-released")})

    call = asyncio.create_task(runner.run(account, ("get", "item", ITEM_ID), Secret(AGELY_SESSION)))

    async def started() -> list[dict]:
        return world.calls("agely")

    calls, seen = await poll_until(started, bool)
    assert seen, "the held bw call never started"
    call.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await call
    assert call.cancelled()

    async def alive() -> bool:
        return process_alive(calls[0]["pid"])

    still_alive, gone = await poll_until(alive, lambda up: not up, deadline=GONE_DEADLINE_S)
    assert gone and not still_alive, f"bw process {calls[0]['pid']} outlived its call"


async def test_an_argument_cmd_would_reinterpret_is_refused_unspawned(
    runner_world: RunnerWorld,
) -> None:
    """``bw.cmd`` hands its arguments to cmd.exe, which acts on ``&``, ``|``, ``^``,
    ``%`` and quotes: such an id never reaches a spawn, and is never quoted back."""
    world, runner, account = runner_world

    for hostile in ("x&calc", "x|y", "^x", "%PATH%", '"x"', "x y"):
        with pytest.raises(BitwardenUnavailableError) as raised:
            await runner.run(account, ("get", "item", hostile), Secret(AGELY_SESSION))
        assert str(raised.value) == "bw get: refused an unsafe argument", raised.value

    assert world.calls("agely") == []


def test_spawns_open_no_console_window_on_windows_only() -> None:
    assert spawn_flags("win32") == {"creationflags": CREATE_NO_WINDOW}
    assert spawn_flags("linux") == {}
    assert spawn_flags("darwin") == {}


def test_login_hint_speaks_each_shell(
    runner_world: RunnerWorld,
) -> None:
    world, _, account = runner_world
    appdata = world.appdata("agely")
    suffix = "(add --sso for an SSO organization)"

    assert login_hint(account, platform="win32") == (
        f"not logged in: run $env:BITWARDENCLI_APPDATA_DIR='{appdata}'; bw login {suffix}"
    )
    assert login_hint(account, platform="linux") == (
        f"not logged in: run BITWARDENCLI_APPDATA_DIR={appdata} bw login {suffix}"
    )
