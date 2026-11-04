"""``mcp-camoufox bitwarden``: unlock, lock and status against the fake bw and keyring.

Driven through ``run_cli`` with an injected password prompt and clock, the way the
console script calls it, and once through the real console entry point. ``unlock`` and
``lock`` work from a shell that lists no account: the MCP client's environment is rarely
the user's terminal's.
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import time
from typing import TYPE_CHECKING

import pytest

from camoufox_mcp.credentials.cli import run_cli
from tests.credentials_harness import (
    ACCOUNTS_ENV,
    MASTER_PASSWORD,
    SKIP_ON_WINDOWS,
    CredentialWorld,
    VaultSpec,
)
from tests.credentials_vaults import AGELY_SESSION, PERSO_SESSION
from tests.helpers import isolate_camoufox_env

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = SKIP_ON_WINDOWS

NOW = 1_800_000_000.0


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> CredentialWorld:
    world = CredentialWorld(tmp_path)
    world.add_account("agely", VaultSpec(session=AGELY_SESSION))
    world.add_account("perso", VaultSpec(session=PERSO_SESSION))
    isolate_camoufox_env(monkeypatch, tmp_path / "data")
    world.apply(monkeypatch)
    return world


def _run(*argv: str, password: str = MASTER_PASSWORD) -> tuple[int, str, list[str]]:
    out = io.StringIO()
    prompts: list[str] = []

    def getpass_fn(prompt: str) -> str:
        prompts.append(prompt)
        return password

    code = run_cli(list(argv), getpass_fn=getpass_fn, clock=lambda: NOW, out=out)
    return code, out.getvalue(), prompts


def test_unlock_stores_the_new_session_and_prints_no_secret(
    world: CredentialWorld, capfd: pytest.CaptureFixture[str]
) -> None:
    code, out, prompts = _run("unlock", "agely")

    new_session = world.vault("agely")["session"]
    assert code == 0, out
    assert new_session != AGELY_SESSION
    assert world.keyring_entry("agely") == world.key_entry("agely", NOW, new_session)
    assert world.keyring_entry("perso") is None
    assert len(prompts) == 1 and "agely" in prompts[0]
    assert out.startswith("agely: unlocked until "), out
    captured = capfd.readouterr()
    for secret in (new_session, MASTER_PASSWORD):
        assert secret not in out + captured.out + captured.err
    unlock = [c for c in world.calls("agely") if c["argv"][0] == "unlock"]
    assert unlock[0]["argv"] == [
        "unlock",
        "--raw",
        "--passwordenv",
        "BW_MASTER_PASSWORD",
        "--nointeraction",
    ]
    assert MASTER_PASSWORD not in str(world.calls("agely"))
    assert world.calls("perso") == []


def test_wrong_password_stores_nothing(world: CredentialWorld) -> None:
    code, out, _ = _run("unlock", "agely", password="not-the-master")
    assert code == 1, out
    assert out.strip() == "Error: BitwardenUnavailableError: bw unlock: invalid master password"
    assert world.keyring_entry("agely") is None
    assert "not-the-master" not in out


@pytest.mark.parametrize("interruption", [KeyboardInterrupt, EOFError])
def test_an_interrupted_prompt_is_one_line_and_stores_nothing(
    world: CredentialWorld, interruption: type[BaseException]
) -> None:
    """Ctrl-C at the prompt, or no terminal to read from: no traceback."""
    out = io.StringIO()

    def getpass_fn(_prompt: str) -> str:
        raise interruption

    code = run_cli(["unlock", "agely"], getpass_fn=getpass_fn, clock=lambda: NOW, out=out)

    assert code == 1, out.getvalue()
    assert out.getvalue().strip() == "agely: no master password given; vault left locked"
    assert world.keyring_entry("agely") is None
    assert not [c for c in world.commands("agely") if c.startswith("unlock")]


def test_unauthenticated_account_gets_the_login_hint(world: CredentialWorld) -> None:
    vault = world.vault("perso")
    # Not in CAMOUFOX_BITWARDEN_ACCOUNTS: unlock still finds <data root>/sso.
    world.add_account("sso", VaultSpec(session="never", status="unauthenticated"), listed=False)

    code, out, prompts = _run("unlock", "sso")

    assert code == 1, out
    assert "bw login --sso" in out and str(world.appdata("sso")) in out, out
    assert prompts == [], "no password may be asked for a vault that cannot unlock"
    assert world.keyring_entry("sso") is None
    assert world.vault("perso") == vault


def test_lock_revokes_and_forgets(world: CredentialWorld) -> None:
    world.store_session("agely", unlocked_at=NOW)
    world.store_session("perso", unlocked_at=NOW)

    code, out, _ = _run("lock", "agely")
    assert code == 0, out
    assert world.vault("agely")["revoked"] is True
    assert world.keyring_entry("agely") is None
    assert world.keyring_entry("perso") is not None
    lock = world.calls("agely")[-1]
    assert lock["argv"][0] == "lock" and lock["session_ok"] is True
    assert lock["appdata"] == str(world.appdata("agely"))

    code, out, _ = _run("lock", "--all")
    assert code == 0, out
    assert world.vault("perso")["revoked"] is True
    assert world.keyring_entry("perso") is None
    assert out.splitlines() == [
        "agely: locked",
        "perso: locked",
    ]


def test_status_reports_each_account(world: CredentialWorld) -> None:
    world.store_session("agely", unlocked_at=NOW)

    code, out, _ = _run("status")

    lines = out.splitlines()
    assert code == 0, out
    assert lines[0].startswith("agely: unlocked until "), lines
    assert lines[1] == f"perso: locked (bw data dir {world.appdata('perso')})", lines
    assert all(c["argv"][0] == "status" for c in world.calls("agely") + world.calls("perso"))


def test_status_treats_unusable_keyring_entries_as_locked(world: CredentialWorld) -> None:
    """Old-format, unparsable and future-dated entries never pass for a live session."""
    world.store_raw("agely", json.dumps({"v": 1, "session": AGELY_SESSION}))
    world.store_raw("perso", PERSO_SESSION)
    # What `secret-tool store service=bitwarden-cli account=agely` would have left.
    world.store_raw("agely", AGELY_SESSION, service="bitwarden-cli")

    code, out, _ = _run("status")

    assert code == 0, out
    assert out.splitlines() == [
        f"agely: locked (bw data dir {world.appdata('agely')})",
        f"perso: locked (bw data dir {world.appdata('perso')})",
    ]
    assert all(not c["session_ok"] for c in world.calls("agely") + world.calls("perso"))
    assert world.keyring_raw("agely", service="bitwarden-cli") == AGELY_SESSION

    world.store_session("agely", unlocked_at=NOW + 3600)
    code, out, _ = _run("status", "agely")
    assert code == 0 and out.splitlines() == [
        f"agely: locked (bw data dir {world.appdata('agely')})"
    ], out
    assert world.keyring_entry("agely") is None, "a future-dated entry is expired and deleted"
    assert world.vault("agely")["revoked"] is True


def test_cli_without_listed_accounts(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(ACCOUNTS_ENV)
    for argv in (("status",), ("lock", "--all")):
        code, out, _ = _run(*argv)
        assert code == 2, (argv, out)
        assert ACCOUNTS_ENV in out, out
    assert world.calls("agely") == [] and world.calls("perso") == []

    code, out, _ = _run("unlock", "agely")
    assert code == 0, out
    assert world.keyring_entry("agely")["unlocked_at"] == NOW
    code, out, _ = _run("status", "agely", "perso")
    assert code == 0, out
    assert out.splitlines()[0].startswith("agely: unlocked until "), out
    assert out.splitlines()[1] == f"perso: locked (bw data dir {world.appdata('perso')})", out


def test_invalid_account_name_is_refused_before_bw(world: CredentialWorld) -> None:
    code, out, prompts = _run("unlock", "../agely")
    assert code == 1 and "account name" in out and prompts == [], out
    assert world.calls("agely") == []
    assert world.keyring_raw("agely") is None


def test_console_script_reaches_the_cli(world: CredentialWorld) -> None:
    """``mcp-camoufox bitwarden status`` as a user types it, in a child process."""
    world.store_session("agely", unlocked_at=time.time())
    result = subprocess.run(
        [sys.executable, "-m", "camoufox_mcp.server", "bitwarden", "status"],
        capture_output=True,
        text=True,
        timeout=60,
        env=dict(os.environ),
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert (
        result.stdout.splitlines()[1] == f"perso: locked (bw data dir {world.appdata('perso')})"
    ), result.stdout
    assert result.stdout.startswith("agely: unlocked until "), result.stdout


def test_unlock_locks_an_expired_key_before_it_prompts(world: CredentialWorld) -> None:
    """Left in the store, an expired key would be `bw lock`ed by a server sweep AFTER the
    new unlock, killing the key this command stores."""
    world.store_session("agely", unlocked_at=NOW - 13 * 3600)
    prompted_after: list[list[str]] = []

    def getpass_fn(prompt: str) -> str:
        prompted_after.append(world.commands("agely"))
        return MASTER_PASSWORD

    out = io.StringIO()
    code = run_cli(["unlock", "agely"], getpass_fn=getpass_fn, clock=lambda: NOW, out=out)

    assert code == 0, out.getvalue()
    assert prompted_after == [["status", "lock"]], prompted_after
    new_session = world.vault("agely")["session"]
    assert world.keyring_entry("agely") == world.key_entry("agely", NOW, new_session)
    assert world.vault("agely")["revoked"] is False, "the fresh session must stay open"
    assert f"(bw data dir {world.appdata('agely')})" in out.getvalue()


def test_lock_runs_bw_lock_even_when_the_keyring_cannot_be_read(world: CredentialWorld) -> None:
    world.store_session("agely", unlocked_at=NOW)
    world.keyring_file.write_text("{not json", encoding="utf-8")

    code, out, _ = _run("lock", "agely")

    assert code == 1, out
    assert out.startswith("agely: lock failed: BitwardenUnavailableError: keyring unavailable"), out
    assert world.commands("agely") == ["lock"], world.calls("agely")
    assert world.vault("agely")["revoked"] is True, "the vault was left open"
