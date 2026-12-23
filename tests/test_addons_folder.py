"""The folder holding the CapMonster client key never outlives the browser it was made for.

2 ways a server can stop without closing its browser: killed, which leaves it no chance to
delete anything, and asked to stop while a launch is still writing the folder.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import subprocess
import sys
import tempfile
from typing import TYPE_CHECKING

import pytest
from fastmcp import Client

from camoufox_mcp.bootstrap import build_server
from camoufox_mcp.sessions.capmonster_cache import cache_root
from camoufox_mcp.sessions.capmonster_refresh import write_stamp
from camoufox_mcp.sessions.capmonster_verdicts import Outcome, Verdict, write_verdict
from camoufox_mcp.updater.builds import launch_build
from tests.capmonster_standin import VERSION, install_standin, standin_files
from tests.helpers import PROFILE, deps_for
from tests.waits import poll_until

if TYPE_CHECKING:
    from pathlib import Path

    from camoufox_mcp.tools._base import ToolDeps

pytestmark = pytest.mark.usefixtures("no_https")

_KEY = "cm-addons-folder-test-key"
_LAUNCH_DEADLINE_S = 120.0
_INITIALIZE = {
    "protocolVersion": "2025-06-18",
    "capabilities": {},
    "clientInfo": {"name": "tests.test_addons_folder", "version": "0"},
}


@pytest.fixture
def temp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The system's temporary folder, for this process and the servers it starts."""
    folder = tmp_path / "temp"
    folder.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(folder))
    monkeypatch.setenv("TMPDIR", str(folder))
    return folder


def _deps(monkeypatch: pytest.MonkeyPatch, data_dir: Path, files: dict[str, str]) -> ToolDeps:
    deps = deps_for(monkeypatch, data_dir, CAMOUFOX_CAPMONSTER_KEY=_KEY)
    install_standin(deps.config, files)
    write_stamp(deps.config)
    # The safety check is another module's subject: on a loaded machine it may not conclude in
    # time, and the browser would then rightly start with no key to look for.
    safe = Verdict(Outcome.SAFE, browser=launch_build(deps.config) or "")
    write_verdict(cache_root(deps.config), VERSION, safe)
    return deps


def _keyed(temp: Path) -> list[Path]:
    """The files under ``temp`` holding the key."""
    found = []
    for path in temp.rglob("*.json"):
        with contextlib.suppress(OSError):
            if _KEY in path.read_text(encoding="utf-8"):
                found.append(path)
    return found


async def test_a_killed_server_leaves_its_folder_to_the_next_one(
    data_dir: Path, temp: Path, flask_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    deps = _deps(monkeypatch, data_dir, standin_files())
    # This child's first ``urlopen`` reads it: nothing it does reaches addons.mozilla.org.
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:1")
    # But a new environment's first launch, this one, downloads the fingerprint model.
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost,github.com,.githubusercontent.com")
    server = await asyncio.create_subprocess_exec(
        *(sys.executable, "-m", "camoufox_mcp.server"),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    try:
        await _request(server, 1, "initialize", _INITIALIZE)
        arguments = {"profile": PROFILE, "url": f"{flask_server}/"}
        call = {"name": "navigate", "arguments": arguments}
        opened = await _request(server, 2, "tools/call", call)
        assert len(_keyed(temp)) == 1, opened
        (key_file,) = _keyed(temp)
        folder = key_file.parents[1]
        os.utime(folder, (0, 0))  # As if launched long ago.

        async with Client(build_server(deps.config)):
            assert key_file.exists(), "the folder of a browser still open was deleted"
    finally:
        server.kill()
        await server.wait()
    assert key_file.exists()

    async with Client(build_server(deps.config)):
        assert not folder.exists()


async def test_a_launch_cut_short_while_writing_the_folder_leaves_none(
    data_dir: Path, temp: Path, flask_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Many small files, so that the copy is still running when the server stops.
    padding = {f"padding/{number}.txt": "" for number in range(8000)}
    deps = _deps(monkeypatch, data_dir, {**standin_files(), **padding})

    async def copying() -> bool:
        return any(temp.glob("camoufox-addons-*/capmonster/padding/*"))

    async with Client(build_server(deps.config, deps)) as client:
        arguments = {"profile": PROFILE, "url": f"{flask_server}/"}
        launch = asyncio.create_task(client.call_tool("navigate", arguments))
        _, started = await poll_until(copying, bool, deadline=_LAUNCH_DEADLINE_S, interval=0.01)
        assert started
        assert not _keyed(temp), "the copy was over before the server stopped"
    launch.cancel()
    with contextlib.suppress(Exception, asyncio.CancelledError):
        await launch

    async def folders() -> list[Path]:
        return list(temp.glob("camoufox-addons-*"))

    left, gone = await poll_until(folders, lambda found: not found)
    assert gone, left
    assert not _keyed(temp)


async def _request(
    server: asyncio.subprocess.Process, number: int, method: str, params: dict
) -> str:
    """The answer of ``server`` to 1 request."""
    assert server.stdin is not None
    assert server.stdout is not None
    message = {"jsonrpc": "2.0", "id": number, "method": method, "params": params}
    server.stdin.write((json.dumps(message) + "\n").encode())
    while True:
        line = await asyncio.wait_for(server.stdout.readline(), _LAUNCH_DEADLINE_S)
        assert line, f"the server stopped before answering {method}"
        if json.loads(line).get("id") == number:
            return line.decode()
