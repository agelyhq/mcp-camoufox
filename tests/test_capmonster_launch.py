"""CapMonster presence through the MCP surface, offline, read off the browser itself.

The feature's two levers are measured where they land: the extension records of the
browser that actually launched. An inert stand-in is pre-seeded into the shared cache (with
a ``VERSION`` marker and a fresh 24h stamp) so a launch resolves it WITHOUT any network, and
no background refresh fires. The matched arms differ only in the key being set and in the
per-profile ``captcha_solver`` opt-out.
"""

from __future__ import annotations

import contextlib
import json
from typing import TYPE_CHECKING

from fastmcp import Client

from camoufox_mcp.sessions.capmonster_refresh import STAMP_NAME
from tests.helpers import PROFILE, server_for, tool_text
from tests.probes import extensions_after_closing

if TYPE_CHECKING:
    from collections.abc import AsyncIterator
    from pathlib import Path

    import pytest

CAPMONSTER_STANDIN_ID = "capmonster-standin@camoufox-mcp.test"
_VERSION = "1.4.6"
_KEY = "cm-launch-test-key"


def _seed_cache(data_dir: Path) -> None:
    """A warm, keyless stand-in bundle plus a fresh stamp (no network, no refresh task)."""
    base = data_dir / "addons" / "capmonster" / _VERSION
    base.mkdir(parents=True, exist_ok=True)
    (base / "manifest.json").write_text(
        json.dumps(
            {
                "manifest_version": 2,
                "name": "CapMonster Stand-In",
                "version": "1.0",
                "browser_specific_settings": {"gecko": {"id": CAPMONSTER_STANDIN_ID}},
            }
        )
    )
    (base / "defaultSettings.json").write_text(json.dumps({"clientKey": "", "captchaList": []}))
    (data_dir / "addons" / "capmonster" / "VERSION").write_text(_VERSION)
    # A fresh stamp so the 24h throttle reports "not due" and no background refresh fires:
    # the whole test stays offline, measuring only the launch-time addon. The stamp is an
    # empty touch; is_due reads only its mtime, which the write sets to now.
    (data_dir / STAMP_NAME).write_text("")


@contextlib.asynccontextmanager
async def _client(
    monkeypatch: pytest.MonkeyPatch, data_dir: Path, **env: str
) -> AsyncIterator[Client]:
    data_dir.mkdir(parents=True, exist_ok=True)
    _seed_cache(data_dir)
    server = server_for(monkeypatch, data_dir, **env)
    async with Client(server) as client:
        yield client


async def test_the_addon_is_held_when_the_key_is_set(
    data_dir: Path, flask_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _client(monkeypatch, data_dir, CAMOUFOX_CAPMONSTER_KEY=_KEY) as client:
        await client.call_tool("navigate", {"profile": PROFILE, "url": f"{flask_server}/"})
        held = await extensions_after_closing(client, data_dir)
    assert CAPMONSTER_STANDIN_ID in held


async def test_the_addon_is_absent_without_the_key(
    data_dir: Path, flask_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _client(monkeypatch, data_dir) as client:
        await client.call_tool("navigate", {"profile": PROFILE, "url": f"{flask_server}/"})
        held = await extensions_after_closing(client, data_dir)
    assert CAPMONSTER_STANDIN_ID not in held


async def test_a_profile_can_opt_out(
    data_dir: Path, flask_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _client(monkeypatch, data_dir, CAMOUFOX_CAPMONSTER_KEY=_KEY) as client:
        await client.call_tool(
            "navigate",
            {"profile": PROFILE, "url": f"{flask_server}/", "captcha_solver": False},
        )
        held = await extensions_after_closing(client, data_dir)
    assert CAPMONSTER_STANDIN_ID not in held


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
    assert CAPMONSTER_STANDIN_ID in held
