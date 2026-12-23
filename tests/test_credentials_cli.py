"""``mcp-camoufox bitwarden`` lock, status and refusals: 1 real process per command.

No terminal and no input: nothing here may prompt. Against the fake ``bw`` and keyring.
"""

from __future__ import annotations

import json
import time
from typing import TYPE_CHECKING

import pytest

from tests.credentials_harness import (
    ACCOUNTS_ENV,
    DATA_ROOT_ENV,
    EXPIRY_ENV,
    CredentialWorld,
    VaultSpec,
)
from tests.credentials_vaults import AGELY_SESSION, PERSO_SESSION
from tests.helpers import isolate_camoufox_env
from tests.stdio_server import run_server

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> CredentialWorld:
    world = CredentialWorld(tmp_path)
    world.add_account("agely", VaultSpec(session=AGELY_SESSION))
    world.add_account("perso", VaultSpec(session=PERSO_SESSION))
    isolate_camoufox_env(monkeypatch, tmp_path / "data")
    world.apply(monkeypatch)
    return world


def _run(*argv: str) -> tuple[int, str]:
    """The exit code and what was printed; a traceback is never an answer."""
    result = run_server("bitwarden", *argv)
    assert "Traceback" not in result.stderr, result.stderr
    return result.returncode, result.stdout


def _locked(world: CredentialWorld, name: str) -> str:
    return f"{name}: locked (bw data dir {world.appdata(name)})"


def test_lock_revokes_and_forgets(world: CredentialWorld) -> None:
    world.store_session("agely", unlocked_at=time.time())
    world.store_session("perso", unlocked_at=time.time())

    assert _run("lock", "agely") == (0, "agely: locked\n")
    assert world.vault("agely")["revoked"] is True
    assert world.keyring_entry("agely") is None
    assert world.keyring_entry("perso") is not None
    lock = world.calls("agely")[-1]
    assert lock["argv"][0] == "lock" and lock["session_ok"] is True
    assert lock["appdata"] == str(world.appdata("agely"))

    assert _run("lock", "--all") == (0, "agely: locked\nperso: locked\n")
    assert world.vault("perso")["revoked"] is True
    assert world.keyring_entry("perso") is None


def test_lock_runs_bw_lock_even_when_the_keyring_cannot_be_read(world: CredentialWorld) -> None:
    world.store_session("agely", unlocked_at=time.time())
    world.keyring_file.write_text("{not json", encoding="utf-8")

    code, out = _run("lock", "agely")

    assert code == 1, out
    assert out.startswith("agely: lock failed: BitwardenUnavailableError: keyring unavailable"), out
    assert world.commands("agely") == ["lock"], world.calls("agely")
    assert world.vault("agely")["revoked"] is True, "the vault was left open"


def test_status_reports_each_account_and_prints_no_key(world: CredentialWorld) -> None:
    world.store_session("agely", unlocked_at=time.time())

    code, out = _run("status")

    lines = out.splitlines()
    assert code == 0, out
    assert lines[0].startswith("agely: unlocked until "), lines
    assert lines[0].endswith(f"(bw data dir {world.appdata('agely')})"), lines
    assert lines[1:] == [_locked(world, "perso")], lines
    assert AGELY_SESSION not in out
    assert all(c["argv"][0] == "status" for c in world.calls("agely") + world.calls("perso"))


def test_status_treats_unusable_keyring_entries_as_locked(world: CredentialWorld) -> None:
    """Old-format, unparsable and future-dated entries never pass for a live session."""
    world.store_raw("agely", json.dumps({"v": 1, "session": AGELY_SESSION}))
    world.store_raw("perso", PERSO_SESSION)
    # What `secret-tool store service=bitwarden-cli account=agely` would have left.
    world.store_raw("agely", AGELY_SESSION, service="bitwarden-cli")

    code, out = _run("status")
    assert code == 0, out
    assert out.splitlines() == [_locked(world, "agely"), _locked(world, "perso")]
    assert all(not c["session_ok"] for c in world.calls("agely") + world.calls("perso"))
    assert world.keyring_raw("agely", service="bitwarden-cli") == AGELY_SESSION

    world.store_session("agely", unlocked_at=time.time() + 3600)
    assert _run("status", "agely") == (0, _locked(world, "agely") + "\n")
    assert world.keyring_entry("agely") is None, "a future-dated entry is expired and deleted"
    assert world.vault("agely")["revoked"] is True


def test_each_account_keeps_its_own_expiry(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    """2 hours after both unlocks: past the 1.5 set for one, within the default 12."""
    monkeypatch.setenv(EXPIRY_ENV, "perso=1.5")
    for name in ("agely", "perso"):
        world.store_session(name, unlocked_at=time.time() - 2 * 3600)

    code, out = _run("status")

    assert code == 0, out
    assert out.startswith("agely: unlocked until "), out
    assert out.splitlines()[1] == _locked(world, "perso"), out


def test_bw_never_inherits_the_ambient_bitwarden_variables(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The session a person exported for their own ``bw`` would open the vault here."""
    monkeypatch.setenv("BW_SESSION", AGELY_SESSION)
    monkeypatch.setenv("BW_CLIENTSECRET", "ambient")
    monkeypatch.setenv("BITWARDENCLI_DEBUG", "true")
    monkeypatch.setenv("BITWARDENCLI_APPDATA_DIR", str(world.appdata("perso")))

    assert _run("status", "agely") == (0, _locked(world, "agely") + "\n")
    [call] = world.calls("agely")
    assert call["env"] == ["BITWARDENCLI_APPDATA_DIR"], call
    assert world.calls("perso") == []

    world.store_session("agely", unlocked_at=time.time())
    code, out = _run("status", "agely")
    assert code == 0 and out.startswith("agely: unlocked until "), out
    assert world.calls("agely")[-1]["env"] == ["BITWARDENCLI_APPDATA_DIR", "BW_SESSION"]


def test_an_account_logged_out_of_bw_gets_the_login_command(world: CredentialWorld) -> None:
    """And no password prompt, for a vault no password can open."""
    # Not in CAMOUFOX_BITWARDEN_ACCOUNTS: unlock still finds <data root>/sso.
    world.add_account("sso", VaultSpec(session="never", status="unauthenticated"), listed=False)

    for command in ("unlock", "status"):
        code, out = _run(command, "sso")
        assert code == (1 if command == "unlock" else 0), out
        assert out.startswith("sso: not logged in: run "), out
        assert str(world.appdata("sso")) in out, out
        assert "bw login (add --sso for an SSO organization)" in out, out
        assert "Master password" not in out, out
    assert world.keyring_entry("sso") is None


def test_unlock_with_no_terminal_to_prompt_on_leaves_the_vault_locked(
    world: CredentialWorld,
) -> None:
    code, out = _run("unlock", "agely")
    assert code == 1, out
    assert out.splitlines()[-1] == "agely: no master password given; vault left locked", out
    assert world.keyring_entry("agely") is None


def test_the_commands_covering_every_account_need_a_list_or_a_name(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(ACCOUNTS_ENV)
    for argv in (("status",), ("lock", "--all")):
        code, out = _run(*argv)
        assert code == 2, (argv, out)
        assert ACCOUNTS_ENV in out, out
    assert world.calls("agely") == [] and world.calls("perso") == []

    code, out = _run("status", "agely", "perso")
    assert (code, out.splitlines()) == (0, [_locked(world, "agely"), _locked(world, "perso")])


def test_an_invalid_account_name_is_refused_before_bw(world: CredentialWorld) -> None:
    for command in ("unlock", "lock", "status"):
        code, out = _run(command, "../agely")
        assert code == 1 and "account name" in out, out
    assert world.calls("agely") == []


def test_the_vaults_live_under_the_home_directory_by_default(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The dir ``bw login`` was run against, so a default that moves loses every login."""
    home = tmp_path / "home"
    default_root = home / ".config" / "bitwarden-cli"
    default_root.parent.mkdir(parents=True)
    world.appdata("agely").parent.rename(default_root)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv(DATA_ROOT_ENV)

    code, out = _run("status", "agely")

    assert (code, out) == (0, f"agely: locked (bw data dir {default_root / 'agely'})\n")
