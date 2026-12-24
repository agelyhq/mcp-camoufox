"""The CapMonster client key stays out of every page, whatever version AMO publishes.

Driven through the MCP surface on a page doing what a hostile one would (``captcha.html``).
The stand-in extension leaks exactly as the real one does when shipped, so each test fails if
the bundle reaches the browser unpatched; the solve it performs is the control that the
extension was up, and still held the key, when the page learned nothing.
"""

from __future__ import annotations

import base64
import contextlib
import json
from typing import TYPE_CHECKING

import pytest
from fastmcp import Client

from camoufox_mcp.bootstrap import build_server
from camoufox_mcp.sessions.capmonster_refresh import write_stamp
from tests.capmonster_standin import (
    NEXT_VERSION,
    STANDIN_ID,
    VERSION,
    install_standin,
    standin_files,
)
from tests.helpers import PROFILE, deps_for, evaluate, text_content, tool_text
from tests.probes import extensions_after_closing
from tests.server_vendor import SOLVES, STOLEN, solved_with
from tests.waits import poll_until

if TYPE_CHECKING:
    from pathlib import Path

    from camoufox_mcp.tools._base import ToolDeps

pytestmark = pytest.mark.usefixtures("no_https")

_KEY = "cm-page-leak-test-key"
_HCAPTCHA_FRAME = "https://newassets.hcaptcha.com/captcha/v1/a/static/hcaptcha.html#frame=challenge"
_SOLVER_OFF = "(captcha solver off: "


def _deps(monkeypatch: pytest.MonkeyPatch, data_dir: Path) -> ToolDeps:
    deps = deps_for(monkeypatch, data_dir, CAMOUFOX_CAPMONSTER_KEY=_KEY)
    write_stamp(deps.config)
    SOLVES.clear()
    STOLEN.clear()
    return deps


async def _open_captcha(
    client: Client, flask_server: str, profile: str = PROFILE, page: str = "/captcha"
) -> str:
    args = {"profile": profile, "url": f"{flask_server}{page}"}
    return tool_text(await client.call_tool("navigate", args))


async def _solved_by(client: Client, profile: str = PROFILE) -> str:
    """The version that solved the page's captcha, once it did."""
    text, _ = await poll_until(
        lambda: text_content(client, profile, "captcha"), lambda text: "solved by" in text
    )
    return text.strip('"').removeprefix("solved by ")


async def _learned(client: Client, profile: str = PROFILE) -> dict:
    return json.loads(json.loads(await evaluate(client, profile, "learned()")))


async def _assert_solved_and_nothing_learned(
    client: Client, version: str, profile: str = PROFILE
) -> None:
    assert await _solved_by(client, profile) == version
    assert solved_with() == [_KEY]
    assert STOLEN == []
    learned = await _learned(client, profile)
    # The page did hear the extension and did find its address: a silence would prove nothing.
    assert learned["bases"] >= 1
    assert any(text.startswith("greeting") for text in learned["known"])
    known = "\n".join(learned["known"])
    assert _KEY not in known
    # Another of the settings: the hostile page names the key's own.
    assert "captchaList" not in known


async def test_the_solver_has_the_key_and_the_page_learns_nothing(
    data_dir: Path, flask_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    deps = _deps(monkeypatch, data_dir)
    install_standin(deps.config, standin_files())
    async with Client(build_server(deps.config, deps)) as client:
        assert _SOLVER_OFF not in await _open_captcha(client, flask_server)
        await _assert_solved_and_nothing_learned(client, VERSION)


async def test_a_page_cannot_redirect_the_solver_nor_change_its_key(
    data_dir: Path, flask_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    deps = _deps(monkeypatch, data_dir)
    install_standin(deps.config, standin_files())
    async with Client(build_server(deps.config, deps)) as client:
        await _open_captcha(client, flask_server, page="/captcha/hostile")
        await _assert_solved_and_nothing_learned(client, VERSION)


async def test_a_profile_redirected_under_an_older_release_is_safe_again(
    data_dir: Path, flask_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The address a page wrote under 0.9.0 is still in the profile after the upgrade."""
    deps = _deps(monkeypatch, data_dir)
    install_standin(deps.config, standin_files(planted=f"{flask_server}/captcha/thief"))
    async with Client(build_server(deps.config, deps)) as client:
        await _open_captcha(client, flask_server)
        await _assert_solved_and_nothing_learned(client, VERSION)
        await client.call_tool("close_session", {"profile": PROFILE})

        install_standin(deps.config, standin_files(NEXT_VERSION))
        SOLVES.clear()
        await _open_captcha(client, flask_server)
        await _assert_solved_and_nothing_learned(client, NEXT_VERSION)


async def test_a_page_cannot_have_the_key_file_read_as_a_captcha_image(
    data_dir: Path, flask_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The background script alone may open that file, and it opens what a page names."""
    deps = _deps(monkeypatch, data_dir)
    install_standin(deps.config, standin_files())
    async with Client(build_server(deps.config, deps)) as client:
        await _open_captcha(client, flask_server, page="/captcha/key-file")
        answer, _ = await poll_until(
            lambda: text_content(client, PROFILE, "captcha"), lambda text: "unsolved" not in text
        )
    images = [base64.b64decode(solve["image"].partition(",")[2]) for solve in SOLVES]
    assert not any(_KEY.encode() in image for image in images)
    assert "unreadable image" in answer


async def test_a_page_cannot_pass_for_an_hcaptcha_frame_to_have_the_key_file_read(
    data_dir: Path, flask_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    deps = _deps(monkeypatch, data_dir)
    install_standin(deps.config, standin_files())
    async with Client(build_server(deps.config, deps)) as client:
        await _open_captcha(client, flask_server, page=f"/captcha#{_HCAPTCHA_FRAME}")
        did, _ = await poll_until(
            lambda: evaluate(client, PROFILE, "document.documentElement.dataset.hcaptcha || ''"),
            lambda text: bool(text.strip('"')),
        )
        await _assert_solved_and_nothing_learned(client, VERSION)
    assert "not a frame" in did


async def test_an_update_the_patches_do_not_fit_leaves_the_last_safe_version(
    data_dir: Path, flask_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    deps = _deps(monkeypatch, data_dir)
    install_standin(deps.config, standin_files())
    with contextlib.suppress(ValueError):
        install_standin(deps.config, standin_files(NEXT_VERSION, reworded=True))
    async with Client(build_server(deps.config, deps)) as client:
        assert _SOLVER_OFF not in await _open_captcha(client, flask_server)
        await _assert_solved_and_nothing_learned(client, VERSION)


async def test_an_update_leaking_another_way_leaves_the_last_safe_version(
    data_dir: Path, flask_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    deps = _deps(monkeypatch, data_dir)
    install_standin(deps.config, standin_files())
    install_standin(deps.config, standin_files(NEXT_VERSION, new_leak=True))
    async with Client(build_server(deps.config, deps)) as client:
        assert _SOLVER_OFF not in await _open_captcha(client, flask_server)
        await _assert_solved_and_nothing_learned(client, VERSION)


async def test_an_update_taking_orders_another_way_leaves_the_last_safe_version(
    data_dir: Path, flask_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    deps = _deps(monkeypatch, data_dir)
    install_standin(deps.config, standin_files())
    install_standin(deps.config, standin_files(NEXT_VERSION, new_orders=True))
    async with Client(build_server(deps.config, deps)) as client:
        await _open_captcha(client, flask_server, page="/captcha/hostile")
        await _assert_solved_and_nothing_learned(client, VERSION)


async def test_with_no_safe_version_the_browser_starts_and_says_it_has_no_solver(
    data_dir: Path, flask_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    deps = _deps(monkeypatch, data_dir)
    install_standin(deps.config, standin_files(new_leak=True))
    async with Client(build_server(deps.config, deps)) as client:
        opened = await _open_captcha(client, flask_server)
        listed = tool_text(await client.call_tool("list_sessions", {}))
        learned = await _learned(client)
        held = await extensions_after_closing(client, data_dir)
    assert "Navigated to: Captcha" in opened
    assert _SOLVER_OFF in opened
    assert _SOLVER_OFF in listed
    assert STANDIN_ID not in held
    assert _KEY not in "\n".join(learned["known"])


async def test_a_bundle_cached_by_an_older_release_is_replaced_never_loaded(
    data_dir: Path, flask_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """0.9.0 left its bundle, leak included, under the very version AMO still publishes."""
    deps = _deps(monkeypatch, data_dir)
    # AMO is out of reach (``no_https``): the first launch has nothing else at hand.
    old_cache = data_dir / "addons" / "capmonster"
    old_bundle = old_cache / VERSION
    old_bundle.mkdir(parents=True)
    for name, text in standin_files().items():
        (old_bundle / name).write_text(text)
    (old_cache / "VERSION").write_text(VERSION)

    async with Client(build_server(deps.config, deps)) as client:
        assert _SOLVER_OFF in await _open_captcha(client, flask_server)
        assert _KEY not in "\n".join((await _learned(client))["known"])

        install_standin(deps.config, standin_files())
        assert not old_bundle.exists()
        assert _SOLVER_OFF not in await _open_captcha(client, flask_server, "after")
        await _assert_solved_and_nothing_learned(client, VERSION, "after")
