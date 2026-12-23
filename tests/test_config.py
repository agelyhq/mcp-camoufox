"""The shipped ``.env.example``, and what a server started with blank variables does.

A blank variable means unset, except the 2 whose blank is a choice. A server that raised on
one died before logging existed, which the client only saw as a dead process.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from fastmcp import Client, Context

from camoufox_mcp.bootstrap import build_server
from camoufox_mcp.config import DEFAULT_ADDON_URLS, DEFAULT_BROWSER_VERSION, ServerConfig
from tests.helpers import (
    PROFILE,
    isolate_camoufox_env,
    server_for,
    telemetry_records,
    tool_text,
)
from tests.stdio_server import stdio_client

if TYPE_CHECKING:
    from fastmcp import FastMCP

_REPO_ROOT = Path(__file__).resolve().parent.parent
# Commented out in the file on purpose: blank there would unpin the browser.
_PIN = "CAMOUFOX_BROWSER_VERSION"


def _env_example() -> dict[str, str]:
    """The uncommented ``KEY=VALUE`` lines of the shipped ``.env.example``."""
    lines = (_REPO_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if line.startswith("CAMOUFOX_"))


def _variables_read() -> set[str]:
    """Every variable ``config.py`` reads by name, so the file cannot fall behind it."""
    source = (_REPO_ROOT / "src" / "camoufox_mcp" / "config.py").read_text(encoding="utf-8")
    return set(re.findall(r'os\.getenv\(\s*"(CAMOUFOX_[A-Z_]+)"', source))


@pytest.mark.skipif(sys.platform != "linux", reason="the file asks for the Linux-only Xvfb mode")
async def test_the_shipped_env_example_runs_a_browser(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, flask_server: str
) -> None:
    """The file sourced unedited, all but 1 of its variables blank, in a real process.

    Only the update check is turned off, to stay offline. The data dir is the user's
    default one, moved under ``tmp_path`` by the variable the OS defines for it.
    """
    values = _env_example()
    assert _variables_read() - values.keys() == {_PIN}
    assert {name for name, value in values.items() if value} == {"CAMOUFOX_HEADLESS"}
    monkeypatch.delenv(_PIN, raising=False)
    for name, value in {**values, "CAMOUFOX_AUTO_UPDATE": "false"}.items():
        monkeypatch.setenv(name, value)

    async with stdio_client(XDG_DATA_HOME=str(tmp_path)) as client:
        answer = tool_text(
            await client.call_tool("navigate", {"profile": PROFILE, "url": f"{flask_server}/"})
        )

    assert answer.startswith("Navigated to: "), answer
    (log,) = tmp_path.rglob("_server.jsonl")
    start = telemetry_records(log)[0]["args"]
    assert (start["headless"], start["proxy"], start["addons"]) == ("virtual", None, 0), start


def test_a_blank_browser_version_unpins_the_browser(monkeypatch: pytest.MonkeyPatch) -> None:
    """Read off the configuration: which build an unpinned server launches depends on the
    ones this machine happens to hold."""
    monkeypatch.delenv(_PIN, raising=False)
    assert ServerConfig.from_env().browser_version == DEFAULT_BROWSER_VERSION
    monkeypatch.setenv(_PIN, "")
    assert ServerConfig.from_env().browser_version is None


async def test_unset_addon_urls_install_the_addons_of_this_project(
    monkeypatch: pytest.MonkeyPatch, data_dir: Path
) -> None:
    """The other variable whose blank is a choice: unset, the start record counts ours.

    No browser is launched, which is when they would be downloaded.
    """
    isolate_camoufox_env(monkeypatch, data_dir)
    monkeypatch.delenv("CAMOUFOX_ADDON_URLS", raising=False)
    async with Client(build_server(ServerConfig.from_env())):
        start = telemetry_records(data_dir / "logs" / "_server.jsonl")[0]
    assert start["args"]["addons"] == len(DEFAULT_ADDON_URLS) > 0


def _server_with_probe(monkeypatch: pytest.MonkeyPatch, data_dir: Path) -> FastMCP:
    """A real server, plus 1 extra tool reporting what a tool body can see.

    The probe is what any file under ``tools/`` could have written, which is the point:
    the guarantee has to hold against a tool, not against the composition root's
    intentions.
    """
    mcp = server_for(monkeypatch, data_dir)

    @mcp.tool
    def lifespan_keys(ctx: Context) -> str:
        return ",".join(sorted(ctx.lifespan_context))

    return mcp


async def test_the_lifespan_hands_a_tool_no_way_to_the_session_manager(
    monkeypatch: pytest.MonkeyPatch, data_dir: Path
) -> None:
    """The lifespan must publish nothing: ``ToolDeps`` is the only route to the manager.

    ``Context.lifespan_context`` is public FastMCP surface, and the composition root used
    to yield config, sessions and telemetry into it while nothing read them, so it was the
    last path by which a tool could reach the ``SessionManager`` outside the injected
    ``ToolDeps`` that CLAUDE.md mandates.

    Teeth: an empty answer would also be what a lifespan that never ran returns, so the
    ``server_start`` record is asserted first. That marker is written by the lifespan body,
    2 lines above the yield.
    """
    mcp = _server_with_probe(monkeypatch, data_dir)

    async with Client(mcp) as client:
        server_log = data_dir / "logs" / "_server.jsonl"
        assert "server_start" in server_log.read_text(encoding="utf-8"), (
            "the lifespan body did not run, so an empty context proves nothing"
        )

        assert (await client.call_tool("lifespan_keys", {})).data == ""
