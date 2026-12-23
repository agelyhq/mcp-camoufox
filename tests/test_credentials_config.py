"""A server no vault was configured for: no credential code, no ``bw``, no keyring.

What a configured one refuses at its start is in :mod:`tests.test_startup_refusals`, and
what each setting does in the scenarios of the credential tools and of the CLI.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from tests.credentials_harness import (
    ACCOUNTS_ENV,
    DATA_ROOT_ENV,
    EXPIRY_ENV,
    CredentialWorld,
    VaultSpec,
)
from tests.helpers import isolate_camoufox_env
from tests.test_tools_registered import EXPECTED_TOOLS

if TYPE_CHECKING:
    from pathlib import Path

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


@pytest.mark.parametrize("accounts", [None, "   "], ids=["unset", "blank"])
def test_unconfigured_server_touches_neither_bw_nor_keyring(
    monkeypatch: pytest.MonkeyPatch, world: CredentialWorld, tmp_path: Path, accounts: str | None
) -> None:
    """Every Bitwarden variable but the accounts list set: still fully off.

    With a blank list the others are not even read: a malformed one fails nothing.
    """
    world.add_account("agely", VaultSpec(session="never-used"))
    world.store_session("agely", unlocked_at=1.0)
    isolate_camoufox_env(monkeypatch, tmp_path / "data")
    world.apply(monkeypatch)
    if accounts is None:
        monkeypatch.delenv(ACCOUNTS_ENV)
    else:
        monkeypatch.setenv(ACCOUNTS_ENV, accounts)
        monkeypatch.setenv(EXPIRY_ENV, "not=a=number")
        monkeypatch.setenv(DATA_ROOT_ENV, "relative/dir")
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
