"""CapMonster presence through the MCP surface, offline, read off the browser itself.

The feature's two levers are measured where they land: the extension records of the
browser that actually launched. A stand-in for the extension is installed beforehand through
the real refresh, from memory, so nothing reaches the network. The matched arms differ only in
the key being set and in the per-profile ``captcha_solver`` opt-out. What the extension lets a
page learn is :mod:`tests.test_capmonster_key`'s subject.
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING

import pytest
from fastmcp import Client

from camoufox_mcp.bootstrap import build_server
from camoufox_mcp.sessions.capmonster_refresh import write_stamp
from tests.capmonster_standin import STANDIN_ID, install_standin, standin_files
from tests.helpers import PROFILE, deps_for, tool_text
from tests.probes import extensions_after_closing

if TYPE_CHECKING:
    from collections.abc import AsyncIterator
    from pathlib import Path

pytestmark = pytest.mark.usefixtures("no_https")

_KEY = "cm-launch-test-key"


@contextlib.asynccontextmanager
async def _client(
    monkeypatch: pytest.MonkeyPatch, data_dir: Path, **env: str
) -> AsyncIterator[Client]:
    deps = deps_for(monkeypatch, data_dir, **env)
    install_standin(deps.config, standin_files())
    # A fresh stamp, so the 24h throttle holds the background refresh and nothing asks AMO.
    write_stamp(deps.config)
    async with Client(build_server(deps.config, deps)) as client:
        yield client


async def test_the_addon_is_held_when_the_key_is_set(
    data_dir: Path, flask_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _client(monkeypatch, data_dir, CAMOUFOX_CAPMONSTER_KEY=_KEY) as client:
        await client.call_tool("navigate", {"profile": PROFILE, "url": f"{flask_server}/"})
        held = await extensions_after_closing(client, data_dir)
    assert STANDIN_ID in held


async def test_the_addon_is_absent_without_the_key(
    data_dir: Path, flask_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _client(monkeypatch, data_dir) as client:
        await client.call_tool("navigate", {"profile": PROFILE, "url": f"{flask_server}/"})
        held = await extensions_after_closing(client, data_dir)
    assert STANDIN_ID not in held


async def test_a_profile_can_opt_out(
    data_dir: Path, flask_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _client(monkeypatch, data_dir, CAMOUFOX_CAPMONSTER_KEY=_KEY) as client:
        await client.call_tool(
            "navigate",
            {"profile": PROFILE, "url": f"{flask_server}/", "captcha_solver": False},
        )
        held = await extensions_after_closing(client, data_dir)
    assert STANDIN_ID not in held


async def test_opting_out_late_is_reported_and_ignored(
    data_dir: Path, flask_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A creation option arriving on an active profile is named in the note, changes nothing."""
    async with _client(monkeypatch, data_dir, CAMOUFOX_CAPMONSTER_KEY=_KEY) as client:
        await client.call_tool("navigate", {"profile": PROFILE, "url": f"{flask_server}/"})
        second = tool_text(
            await client.call_tool(
                "navigate",
                {"profile": PROFILE, "url": f"{flask_server}/", "captcha_solver": False},
            )
        )
        held = await extensions_after_closing(client, data_dir)
    assert "(options ignored: captcha_solver; session already active)" in second
    assert STANDIN_ID in held
