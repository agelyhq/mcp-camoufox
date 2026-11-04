"""Loading the ``CAMOUFOX_BITWARDEN_*`` variables: off by default, defaults, every
rejected shape, the environment one bw invocation gets, and what an unconfigured server
never touches.

Pure parsing, driven through the 2 public entry points: ``ServerConfig.from_env`` (what
the server does at startup) and ``load_bitwarden_config`` (what it does with a mapping).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from camoufox_mcp.config import ServerConfig
from camoufox_mcp.config_bitwarden import load_bitwarden_config
from tests.credentials_harness import (
    ACCOUNTS_ENV,
    ALLOWLIST_ENV,
    DATA_ROOT_ENV,
    EXPIRY_ENV,
    KEYRING_BACKEND,
    KEYRING_ENV,
    SKIP_ON_WINDOWS,
    CredentialWorld,
    VaultSpec,
)
from tests.helpers import isolate_camoufox_env
from tests.test_tools_registered import EXPECTED_TOOLS

if TYPE_CHECKING:
    from pathlib import Path

HOUR = 3600.0

# Run in a child so the modules the test process already imported (the fake keyring
# imports ``keyring``) cannot hide an import the server made.
_UNCONFIGURED_PROBE = """
import asyncio, json, sys
from fastmcp import Client
from camoufox_mcp.bootstrap import build_server
from camoufox_mcp.config import ServerConfig

async def main():
    async with Client(build_server(ServerConfig.from_env())) as client:
        names = sorted(t.name for t in await client.list_tools())
    prefixes = ("keyring", "publicsuffixlist", "camoufox_mcp.credentials")
    loaded = sorted(m for m in sys.modules if m.startswith(prefixes))
    print(json.dumps({"names": names, "loaded": loaded}))

asyncio.run(main())
"""


@pytest.fixture
def world(tmp_path: Path) -> CredentialWorld:
    return CredentialWorld(tmp_path)


def _env(world: CredentialWorld, **extra: str) -> dict[str, str]:
    """A mapping naming only the fake bw's directory on PATH and a tmp data root."""
    return {"PATH": str(world.bin_dir), DATA_ROOT_ENV: str(world.data_root), **extra}


def test_unset_or_blank_accounts_mean_disabled(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    isolate_camoufox_env(monkeypatch, tmp_path / "data")
    assert ServerConfig.from_env().bitwarden is None
    # Nothing else is read while off: even malformed companions cannot fail startup.
    monkeypatch.setenv(ACCOUNTS_ENV, "   ")
    monkeypatch.setenv(EXPIRY_ENV, "not=a=number")
    monkeypatch.setenv(DATA_ROOT_ENV, "relative/dir")
    assert ServerConfig.from_env().bitwarden is None
    assert load_bitwarden_config({}) is None


def test_defaults(world: CredentialWorld, tmp_path: Path) -> None:
    home = tmp_path / "home"
    config = load_bitwarden_config(
        {"PATH": str(world.bin_dir), "HOME": str(home), ACCOUNTS_ENV: "agely, perso"}
    )
    assert config is not None
    root = home / ".config" / "bitwarden-cli"
    assert config.data_root == root
    assert config.bw_path == str(world.bw)
    assert config.allowlist_name == "Agents"
    assert config.keyring_backend is None
    assert [(a.name, a.appdata_dir, a.expiry_seconds) for a in config.accounts] == [
        ("agely", root / "agely", 12 * HOUR),
        ("perso", root / "perso", 12 * HOUR),
    ]
    assert config.account("ghost") is None
    assert not home.exists(), "parsing must never create the data root"


def test_overrides_change_values_and_digest(world: CredentialWorld) -> None:
    base = load_bitwarden_config(_env(world, **{ACCOUNTS_ENV: "agely,perso"}))
    custom = load_bitwarden_config(
        _env(
            world,
            **{
                ACCOUNTS_ENV: "agely,perso",
                EXPIRY_ENV: "perso=1.5",
                ALLOWLIST_ENV: " Bots ",
                KEYRING_ENV: KEYRING_BACKEND,
            },
        )
    )
    assert base is not None and custom is not None
    assert custom.account("agely").expiry_seconds == 12 * HOUR
    assert custom.account("perso").expiry_seconds == 1.5 * HOUR
    assert custom.account("perso").appdata_dir == world.data_root / "perso"
    assert custom.allowlist_name == "Bots"
    assert custom.keyring_backend == KEYRING_BACKEND
    assert custom.digest != base.digest
    again = load_bitwarden_config(_env(world, **{ACCOUNTS_ENV: "agely,perso"}))
    assert again is not None and again.digest == base.digest


def test_unlisted_account_for_the_cli(world: CredentialWorld) -> None:
    """The unlock CLI may name an account its shell does not list."""
    config = load_bitwarden_config(_env(world), require_accounts=False)
    assert config is not None and config.accounts == ()
    sso = config.account_named("sso")
    assert (sso.appdata_dir, sso.expiry_seconds) == (world.data_root / "sso", 12 * HOUR)
    with pytest.raises(ValueError, match="account name"):
        config.account_named("../escape")


@pytest.mark.parametrize(
    ("variable", "value", "fragment"),
    [
        (ACCOUNTS_ENV, "Agely", "account name"),
        (ACCOUNTS_ENV, "agely,,perso", "empty account name"),
        (ACCOUNTS_ENV, "agely,agely", "listed twice"),
        (ACCOUNTS_ENV, "../agely", "account name"),
        (DATA_ROOT_ENV, "relative/dir", "absolute"),
        (EXPIRY_ENV, "agely", "<account>=<hours>"),
        (EXPIRY_ENV, "agely=0", "> 0"),
        (EXPIRY_ENV, "agely=inf", "> 0"),
        (EXPIRY_ENV, "agely=twelve", "number"),
        (EXPIRY_ENV, "ghost=3", "not in CAMOUFOX_BITWARDEN_ACCOUNTS"),
    ],
)
def test_bad_value_fails_at_startup_naming_the_variable(
    monkeypatch: pytest.MonkeyPatch,
    world: CredentialWorld,
    tmp_path: Path,
    variable: str,
    value: str,
    fragment: str,
) -> None:
    overrides = {ACCOUNTS_ENV: "agely", DATA_ROOT_ENV: str(world.data_root), variable: value}
    isolate_camoufox_env(monkeypatch, tmp_path / "data", **overrides)
    with pytest.raises(ValueError, match=variable) as raised:
        ServerConfig.from_env()
    assert fragment in str(raised.value), str(raised.value)


def test_bw_env_never_inherits_ambient_bitwarden_variables(
    world: CredentialWorld, tmp_path: Path
) -> None:
    ambient = _env(
        world,
        **{
            ACCOUNTS_ENV: "agely",
            "HOME": str(tmp_path),
            "BW_SESSION": "ambient-session-SENTINEL",
            "BW_CLIENTSECRET": "ambient-secret-SENTINEL",
            "BITWARDENCLI_APPDATA_DIR": "/ambient/appdata/SENTINEL",
            "BITWARDENCLI_DEBUG": "true",
        },
    )
    config = load_bitwarden_config(ambient)
    assert config is not None
    account = config.account("agely")

    locked = config.bw_env(account, None)
    assert locked["BITWARDENCLI_APPDATA_DIR"] == str(world.data_root / "agely")
    assert "BW_SESSION" not in locked
    assert locked["PATH"] == str(world.bin_dir) and locked["HOME"] == str(tmp_path)
    assert not any("SENTINEL" in value for value in locked.values()), locked
    assert "BITWARDENCLI_DEBUG" not in locked and "BW_CLIENTSECRET" not in locked

    unlocked = config.bw_env(account, "own-session", {"BW_MASTER_PASSWORD": "typed"})
    assert unlocked["BW_SESSION"] == "own-session"
    assert unlocked["BW_MASTER_PASSWORD"] == "typed"
    assert unlocked["BITWARDENCLI_APPDATA_DIR"] == str(world.data_root / "agely")


@SKIP_ON_WINDOWS
def test_unconfigured_server_touches_neither_bw_nor_keyring(
    monkeypatch: pytest.MonkeyPatch, world: CredentialWorld, tmp_path: Path
) -> None:
    """Every Bitwarden variable but the accounts list set: still fully off."""
    world.add_account("agely", VaultSpec(session="never-used"))
    world.store_session("agely", unlocked_at=1.0)
    isolate_camoufox_env(monkeypatch, tmp_path / "data")
    world.apply(monkeypatch)
    monkeypatch.delenv(ACCOUNTS_ENV)
    keyring_before = world.keyring_file.read_text(encoding="utf-8")

    result = subprocess.run(
        [sys.executable, "-c", _UNCONFIGURED_PROBE],
        capture_output=True,
        text=True,
        timeout=120,
        env=dict(os.environ),
        check=False,
    )

    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout.strip().splitlines()[-1])
    assert set(report["names"]) == EXPECTED_TOOLS, set(report["names"]) ^ EXPECTED_TOOLS
    assert report["loaded"] == [], report["loaded"]
    assert world.calls("agely") == []
    assert world.keyring_file.read_text(encoding="utf-8") == keyring_before
