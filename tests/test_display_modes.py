from __future__ import annotations

import contextlib
import os
import shutil
import subprocess
from typing import TYPE_CHECKING

import pytest
from fastmcp import Client

from tests.helpers import ABSENT_DISPLAY, server_for, tool_text

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

# Modes that need no display. The visible one is given a display of its own, below.
_HEADLESS_MODES = ["true", "virtual"]


@pytest.mark.parametrize("mode", _HEADLESS_MODES)
async def test_display_mode_launches(
    mode: str,
    data_dir: Path,
    flask_server: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The server must actually launch a browser in each shipped headless mode.

    Regression guard: the suite otherwise runs only in "true", so a break in the
    virtual (Xvfb) launch path, the mode the deployed config uses, would slip
    through. This drives a real navigate end-to-end in each mode.
    """
    if mode == "virtual" and shutil.which("Xvfb") is None:
        pytest.skip("Xvfb is not installed; cannot exercise virtual display mode")

    server = server_for(monkeypatch, data_dir, CAMOUFOX_HEADLESS=mode)
    async with Client(server) as client:
        result = tool_text(
            await client.call_tool("navigate", {"profile": "display", "url": f"{flask_server}/"})
        )

    assert "Navigated to" in result, f"navigate failed in headless={mode!r}: {result}"


@pytest.mark.parametrize("reachable", [True, False], ids=["display", "no display"])
async def test_unset_opens_a_window_on_the_display(
    reachable: bool, data_dir: Path, flask_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A blank ``CAMOUFOX_HEADLESS`` is a visible window: it needs the display it is given.

    The display is an Xvfb of this test, so no window opens on a desktop. That the same
    launch fails without one is what tells the visible mode from the 2 others, which
    start with no display at all.
    """
    if shutil.which("Xvfb") is None:
        pytest.skip("Xvfb is not installed; no display to open a window on")

    # A desktop session offers Wayland first, which would be the user's own screen.
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setenv("GDK_BACKEND", "x11")
    monkeypatch.setenv("MOZ_ENABLE_WAYLAND", "0")
    with _x_display() as display:
        monkeypatch.setenv("DISPLAY", display if reachable else ABSENT_DISPLAY)
        server = server_for(monkeypatch, data_dir, CAMOUFOX_HEADLESS="")
        async with Client(server) as client:
            result = tool_text(
                await client.call_tool(
                    "navigate", {"profile": "visible", "url": f"{flask_server}/"}
                )
            )

    assert result.startswith("Navigated to: " if reachable else "Error: "), result


@contextlib.contextmanager
def _x_display() -> Iterator[str]:
    """An X server of our own, on the first free display."""
    read_end, write_end = os.pipe()
    server = subprocess.Popen(
        ["Xvfb", "-displayfd", str(write_end), "-screen", "0", "1920x1080x24"],
        pass_fds=(write_end,),
        stderr=subprocess.DEVNULL,
    )
    os.close(write_end)
    try:
        with os.fdopen(read_end) as answer:
            yield f":{answer.readline().strip()}"
    finally:
        server.terminate()
        server.wait()


async def test_navigate_headless_param_creates_virtual(
    data_dir: Path,
    flask_server: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """headless='virtual' reaches its Xvfb without repointing the whole process at it.

    Teeth on both halves. DISPLAY is set to a display that does not exist, so a
    launch falling back to the ambient value could not start Firefox at all: the env
    mode is pinned to 'true' (which never touches a display), so a successful navigate
    proves the per-call param drove the launch into virtual mode AND that the
    throwaway Xvfb display reached the browser through the launch's own env. The pin is
    explicit because the helper otherwise inherits an ambient CAMOUFOX_HEADLESS, and an
    ambient 'virtual' would make this pass without the param doing anything.

    Then DISPLAY is unchanged afterwards. Camoufox defaults its ``env`` option to a
    reference to ``os.environ`` and writes DISPLAY into it, so before issue #5 this
    left the server process pointed at a 1x1 Xvfb for the rest of its life, and a
    visible session created later inherited it.
    """
    if shutil.which("Xvfb") is None:
        pytest.skip("Xvfb is not installed; cannot exercise virtual display mode")

    server = server_for(monkeypatch, data_dir, CAMOUFOX_HEADLESS="true")
    monkeypatch.setenv("DISPLAY", ABSENT_DISPLAY)

    async with Client(server) as client:
        result = tool_text(
            await client.call_tool(
                "navigate",
                {"profile": "vparam", "url": f"{flask_server}/", "headless": "virtual"},
            )
        )

    assert "Navigated to" in result, result
    assert os.environ["DISPLAY"] == ABSENT_DISPLAY, (
        "a virtual session must not repoint the server process at its Xvfb display"
    )


async def test_navigate_headless_invalid(
    data_dir: Path,
    flask_server: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unknown headless value is rejected before any browser launches."""
    server = server_for(monkeypatch, data_dir)
    async with Client(server) as client:
        result = tool_text(
            await client.call_tool(
                "navigate",
                {"profile": "hbad", "url": f"{flask_server}/", "headless": "bogus"},
            )
        )

    assert "Error: ValueError:" in result
    assert "invalid headless" in result


async def test_navigate_headless_creation_only(
    data_dir: Path,
    flask_server: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """headless is creation-only: a later override on an active profile is ignored.

    The env mode is pinned to 'true'; the second navigate asks for 'virtual' but the
    session already exists, so it is silently ignored (and no Xvfb is ever spawned,
    hence no Xvfb guard here). The 'options ignored' note must name headless. Pinning
    the mode keeps both halves true under an ambient CAMOUFOX_HEADLESS=virtual run,
    where the first navigate would otherwise need an Xvfb of its own.
    """
    server = server_for(monkeypatch, data_dir, CAMOUFOX_HEADLESS="true")
    async with Client(server) as client:
        first = tool_text(
            await client.call_tool("navigate", {"profile": "hco", "url": f"{flask_server}/"})
        )
        assert "Navigated to" in first

        second = tool_text(
            await client.call_tool(
                "navigate",
                {"profile": "hco", "url": f"{flask_server}/click", "headless": "virtual"},
            )
        )

    assert "Navigated to" in second
    assert "options ignored" in second
    assert "headless" in second
