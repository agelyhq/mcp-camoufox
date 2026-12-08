"""Which build a start runs on when the configured one is missing, and what ``latest`` means.

camoufox 0.5.9 is stamped with the build it was released with (``browser-pin.json``:
official 158.0.1-beta.41) and launches that one whenever no build is named. This server
pins a newer one, so every launch names its build, and these tests pin how it is chosen:
an older installed build stands in for a missing pin without blocking the start, never a
newer one; ``latest`` is the newest build installed or offered, never the library's.
Shared stand-ins live in :mod:`tests.updater_harness`; nothing reaches the network.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

import pytest

from camoufox_mcp import updater
from camoufox_mcp.config import DEFAULT_BROWSER_VERSION
from camoufox_mcp.sessions.init_options import SessionInitOptions
from camoufox_mcp.sessions.launch import build_launch_kwargs
from camoufox_mcp.updater.builds import launch_build
from camoufox_mcp.updater.fetch import install_build
from tests.updater_harness import (
    RecordingFetcher,
    config_for,
    forbid_fetch,
    install_of,
    installs_are,
    make_installed,
)

if TYPE_CHECKING:
    from pathlib import Path

    from camoufox_mcp.config import ServerConfig

OLDER_BUILD = "152.0.4-beta.28"
NEWER_BUILD = "160.0-beta.50"


def _library_pin() -> str:
    from camoufox.browser_pin import load_pin

    pin = load_pin()
    assert pin is not None, "this camoufox release carries no browser pin"
    return pin.spec


def _launched(config: ServerConfig, data_dir: Path) -> Any:
    opts = SessionInitOptions.resolve(config.session_defaults)
    return build_launch_kwargs(config, opts, data_dir / "profile", []).get("browser")


async def test_a_missing_pin_starts_on_an_older_build_and_fetches_the_pin_behind(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The first start after a pin bump runs on yesterday's build and does not block.

    The fetcher forbids any download during the start, so a blocking cold install fails
    the test. The refresh is then due although the stamp is fresh, fetches the pin, and
    the next launch selects it: the stand-in lasts only until the pin has landed.
    """
    config = config_for(data_dir, monkeypatch, CAMOUFOX_AUTO_UPDATE="true")
    older = install_of(data_dir, OLDER_BUILD)
    pinned = install_of(data_dir, DEFAULT_BROWSER_VERSION)
    activated = installs_are(monkeypatch, older)
    updater.write_update_stamp(config)

    with caplog.at_level(logging.WARNING, logger="camoufox_mcp.updater.startup"):
        await updater.ensure_browser_present(config, fetch=forbid_fetch)

    assert activated == [older.relative_path]
    assert _launched(config, data_dir) == OLDER_BUILD
    assert any(
        DEFAULT_BROWSER_VERSION in record.message and OLDER_BUILD in record.message
        for record in caplog.records
    ), caplog.text

    fetch = RecordingFetcher(on_browser=lambda: make_installed(monkeypatch, older, pinned))
    refresh = updater.schedule_refresh(config, fetch=fetch)
    assert refresh is not None, "a missing pin must not wait out the 24h throttle"
    await refresh
    assert fetch.assets == ["browser", "geoip"]
    assert fetch.versions == [DEFAULT_BROWSER_VERSION, DEFAULT_BROWSER_VERSION]
    assert activated[-1] == pinned.relative_path
    assert _launched(config, data_dir) == DEFAULT_BROWSER_VERSION


async def test_a_newer_build_never_stands_in_for_a_missing_pin(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A profile a newer build opened refuses the pin once it lands, so the start blocks."""
    config = config_for(data_dir, monkeypatch, CAMOUFOX_AUTO_UPDATE="true")
    installs_are(monkeypatch, install_of(data_dir, NEWER_BUILD))

    with pytest.raises(updater.BrowserSetupError, match="download attempted: browser"):
        await updater.ensure_browser_present(config, fetch=forbid_fetch)


@pytest.mark.parametrize("value", ["latest", "", "LATEST"])
async def test_latest_launches_the_newest_installed_build_not_the_librarys(
    value: str, data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the library's paired build installed beside a newer one, ``latest`` is the newer.

    Left to camoufox, an unnamed build is the library's pin, older than this server's
    default: a profile the default opened would then refuse every launch.
    """
    library = _library_pin()
    config = config_for(
        data_dir, monkeypatch, CAMOUFOX_AUTO_UPDATE="true", CAMOUFOX_BROWSER_VERSION=value
    )
    newest = install_of(data_dir, DEFAULT_BROWSER_VERSION)
    activated = installs_are(monkeypatch, install_of(data_dir, library), newest)
    assert install_of(data_dir, library).version < newest.version, (
        f"the library's pin {library} is no longer older than {DEFAULT_BROWSER_VERSION}"
    )

    await updater.ensure_browser_present(config, fetch=forbid_fetch)

    assert launch_build(config) == DEFAULT_BROWSER_VERSION
    assert _launched(config, data_dir) == DEFAULT_BROWSER_VERSION
    assert activated == [newest.relative_path]


def test_latest_fetches_the_newest_offered_build_by_name(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The fetch child installs the newest build offered, named, whatever the library pairs."""
    from camoufox import pkgman

    installed: list[str] = []

    class Fetcher:
        def __init__(self, selected_version: Any) -> None:
            self._spec = selected_version.version.full_string

        def install(self) -> None:
            installed.append(self._spec)

    offered = [_offer(_library_pin()), _offer(NEWER_BUILD), _offer(OLDER_BUILD)]
    monkeypatch.setattr(pkgman, "list_available_versions", lambda **_kwargs: offered)
    monkeypatch.setattr(pkgman, "CamoufoxFetcher", Fetcher)
    make_installed(monkeypatch, install_of(data_dir, _library_pin()))

    install_build(None)

    assert installed == [NEWER_BUILD]


def _offer(spec: str) -> Any:
    from camoufox.pkgman import AvailableVersion, Version

    version, _, build = spec.partition("-")
    return AvailableVersion(
        version=Version(build=build, version=version), url="", is_prerelease=False
    )


@pytest.mark.parametrize("ships_ubo", [False, True])
async def test_a_build_without_its_bundled_addon_is_named_at_startup(
    ships_ubo: bool,
    data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A 152 pin under camoufox 0.5.9 launches without uBlock Origin: the start says so.

    camoufox reads the addon beside the build's binary, and 152 shipped none there; its
    own warning is swallowed by the quiet launch. The build that does ship it is the
    control, so a warning raised for every build cannot pass.
    """
    from camoufox.pkgman import LAUNCH_FILE, OS_NAME

    config = config_for(
        data_dir,
        monkeypatch,
        CAMOUFOX_AUTO_UPDATE="true",
        CAMOUFOX_BROWSER_VERSION=OLDER_BUILD,
        CAMOUFOX_BUNDLED_ADDONS="true",
    )
    build = install_of(data_dir, OLDER_BUILD)
    build.path.mkdir(parents=True)
    (build.path / LAUNCH_FILE[OS_NAME]).write_bytes(b"")
    if ships_ubo:
        (build.path / "addons" / "UBO").mkdir(parents=True)
        (build.path / "addons" / "UBO" / "manifest.json").write_text("{}", encoding="utf-8")
    installs_are(monkeypatch, build)

    with caplog.at_level(logging.WARNING, logger="camoufox_mcp.updater.startup"):
        await updater.ensure_browser_present(config, fetch=forbid_fetch)

    named = [record.message for record in caplog.records if "uBlock Origin" in record.message]
    if ships_ubo:
        assert named == [], named
    else:
        assert len(named) == 1, caplog.text
        assert str(build.path / "addons" / "UBO") in named[0], named[0]
