"""A configuration no launch could use stops the server at its start, naming the variable.

The alternative is a server that starts and then fails every launch, or every credential
call, saying nothing of the setting that caused it. The process is the real entry point:
the reason has to reach its stderr, which is all an MCP host shows of a server that died.
"""

from __future__ import annotations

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
from tests.stdio_server import run_server

if TYPE_CHECKING:
    from pathlib import Path


def _refusal(variable: str) -> str:
    """The last stderr line of a server that refused to start because of ``variable``."""
    result = run_server()
    assert result.returncode != 0, f"it started: {result.stderr}"
    assert result.stdout == "", "stdout belongs to the protocol"
    reason = result.stderr.strip().splitlines()[-1]
    assert variable in reason, result.stderr
    return reason


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("CAMOUFOX_VIEWPORT", "1280x0"),
        ("CAMOUFOX_VIEWPORT", "0x720"),
        ("CAMOUFOX_PROXY", "http://host:abc"),
        ("CAMOUFOX_PROXY", "http://host:99999"),
        ("CAMOUFOX_PROXY", "http://[::1]:3128"),
        ("CAMOUFOX_HUMANIZE", "fast"),
        ("CAMOUFOX_HUMANIZE", "-1"),
    ],
)
def test_an_unusable_browser_setting(
    monkeypatch: pytest.MonkeyPatch, data_dir: Path, variable: str, value: str
) -> None:
    isolate_camoufox_env(monkeypatch, data_dir, **{variable: value})
    _refusal(variable)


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
def test_an_unusable_bitwarden_setting(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    data_dir: Path,
    variable: str,
    value: str,
    fragment: str,
) -> None:
    world = CredentialWorld(tmp_path)
    world.add_account("agely", VaultSpec(session="never-used"))
    world.apply(monkeypatch)
    isolate_camoufox_env(monkeypatch, data_dir, **{**world.env(), variable: value})
    assert fragment in _refusal(variable)
    assert world.calls("agely") == []
