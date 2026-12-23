"""``mcp-camoufox bitwarden`` unlock, as a person runs it from a terminal.

The real entry point in a process of its own, on a pseudo-terminal it prompts on, against
the fake ``bw`` and keyring. The other subcommands are in :mod:`tests.test_credentials_cli`.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

import pytest

from tests.credentials_harness import (
    ACCOUNTS_ENV,
    EXPIRY_ENV,
    MASTER_PASSWORD,
    CredentialWorld,
    VaultSpec,
)
from tests.credentials_vaults import AGELY_SESSION, PERSO_SESSION
from tests.helpers import isolate_camoufox_env

pytest.importorskip("pty", reason="needs a pseudo-terminal; Windows prompts through msvcrt")

from tests.terminal import CTRL_C, CTRL_D, Terminal

if TYPE_CHECKING:
    from pathlib import Path

HOUR = 3600.0
PROMPT = "Master password for agely: "
LEFT_LOCKED = "agely: no master password given; vault left locked"


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> CredentialWorld:
    world = CredentialWorld(tmp_path)
    world.add_account("agely", VaultSpec(session=AGELY_SESSION))
    world.add_account("perso", VaultSpec(session=PERSO_SESSION))
    isolate_camoufox_env(monkeypatch, tmp_path / "data")
    world.apply(monkeypatch)
    return world


def _unlock(password: str) -> tuple[int, Terminal]:
    with Terminal("bitwarden", "unlock", "agely") as terminal:
        terminal.wait_for(PROMPT)
        terminal.type(f"{password}\n")
        return terminal.exit_code(), terminal


def test_unlock_stores_the_new_session_and_shows_no_secret(world: CredentialWorld) -> None:
    before = time.time()
    code, terminal = _unlock(MASTER_PASSWORD)

    new_session = world.vault("agely")["session"]
    entry = world.keyring_entry("agely")
    assert code == 0, terminal.output
    assert new_session != AGELY_SESSION
    assert entry is not None and before <= entry["unlocked_at"] <= time.time()
    assert entry == world.key_entry("agely", entry["unlocked_at"], new_session)
    assert world.keyring_entry("perso") is None
    assert terminal.lines()[-1].startswith("agely: unlocked until "), terminal.output
    assert terminal.lines()[-1].endswith(f"(bw data dir {world.appdata('agely')})")
    # Neither echoed as it was typed nor printed afterwards.
    for secret in (new_session, MASTER_PASSWORD):
        assert secret not in terminal.output
    unlock = [c for c in world.calls("agely") if c["argv"][0] == "unlock"]
    assert [c["argv"] for c in unlock] == [
        ["unlock", "--raw", "--passwordenv", "BW_MASTER_PASSWORD", "--nointeraction"]
    ]
    assert world.calls("perso") == []


def test_unlock_needs_no_listed_account(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The shell a person unlocks from rarely carries the MCP client's environment."""
    monkeypatch.delenv(ACCOUNTS_ENV)
    monkeypatch.delenv(EXPIRY_ENV, raising=False)
    code, terminal = _unlock(MASTER_PASSWORD)
    assert code == 0, terminal.output
    assert world.keyring_entry("agely") is not None


def test_a_wrong_password_stores_nothing(world: CredentialWorld) -> None:
    code, terminal = _unlock("not-the-master")
    assert code == 1, terminal.output
    assert terminal.lines()[-1] == (
        "Error: BitwardenUnavailableError: bw unlock: invalid master password"
    )
    assert world.keyring_entry("agely") is None
    assert "not-the-master" not in terminal.output


@pytest.mark.parametrize("key", [CTRL_C, CTRL_D, "\n"], ids=["ctrl-c", "ctrl-d", "enter"])
def test_an_abandoned_prompt_is_1_line_and_stores_nothing(world: CredentialWorld, key: str) -> None:
    with Terminal("bitwarden", "unlock", "agely") as terminal:
        terminal.wait_for(PROMPT)
        terminal.type(key)
        code = terminal.exit_code()

    assert code == 1, terminal.output
    assert terminal.lines()[-1] == LEFT_LOCKED, terminal.output
    assert "Traceback" not in terminal.output
    assert world.keyring_entry("agely") is None
    assert not [c for c in world.commands("agely") if c.startswith("unlock")]


def test_unlock_locks_an_expired_key_before_it_prompts(world: CredentialWorld) -> None:
    """Left in the store, an expired key would be `bw lock`ed by a server sweep AFTER the
    new unlock, killing the key this command stores."""
    world.store_session("agely", unlocked_at=time.time() - 13 * HOUR)
    with Terminal("bitwarden", "unlock", "agely") as terminal:
        terminal.wait_for(PROMPT)
        assert world.commands("agely") == ["status", "lock"]
        assert world.keyring_entry("agely") is None
        terminal.type(f"{MASTER_PASSWORD}\n")
        code = terminal.exit_code()

    assert code == 0, terminal.output
    entry = world.keyring_entry("agely")
    assert entry is not None and entry["session"] == world.vault("agely")["session"]
    assert world.vault("agely")["revoked"] is False, "the fresh session must stay open"
