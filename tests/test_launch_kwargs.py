from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any

import pytest

from tests.helpers import ABSENT_DISPLAY, isolate_camoufox_env

if TYPE_CHECKING:
    from pathlib import Path


def _kwargs(
    data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    viewport: tuple[int, int] | None = None,
    block_trackers: bool | None = None,
    addon_dirs: list[str] | None = None,
    **env: str,
) -> dict[str, Any]:
    """Build the Camoufox launch kwargs an isolated server would use.

    ``viewport`` goes through the per-call override rather than ``CAMOUFOX_VIEWPORT``
    because ``isolate_camoufox_env`` clears that variable last, on purpose.
    ``block_trackers`` goes the same way, and has no variable to go through at all:
    ``CAMOUFOX_BUNDLED_ADDONS`` is a different lever with a different meaning. That
    variable is unset here unless the test names it: the suite's own default keeps the
    bundled extension out of the browsers it launches, and what is built here is what
    the product hands Camoufox when nobody set anything.
    """
    isolate_camoufox_env(monkeypatch, data_dir, **env)
    if "CAMOUFOX_BUNDLED_ADDONS" not in env:
        monkeypatch.delenv("CAMOUFOX_BUNDLED_ADDONS", raising=False)

    from camoufox_mcp.config import ServerConfig
    from camoufox_mcp.sessions.init_options import SessionInitOptions
    from camoufox_mcp.sessions.launch import build_launch_kwargs

    config = ServerConfig.from_env()
    width, height = viewport or (None, None)
    opts = SessionInitOptions.resolve(
        config.session_defaults,
        viewport_width=width,
        viewport_height=height,
        block_trackers=block_trackers,
    )
    return build_launch_kwargs(config, opts, data_dir / "profile", addon_dirs or [])


def test_launch_env_is_a_private_copy(data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every launch gets its own env dict, so nothing it writes escapes the process.

    Camoufox defaults ``env`` to a reference to ``os.environ`` and stores the Xvfb
    ``DISPLAY`` in it, which is how a virtual session used to repoint the whole
    process at a 1x1 display (issue #5). Two builds must not share a dict either, or
    two concurrent sessions would trample each other's display.
    """
    monkeypatch.setenv("DISPLAY", ABSENT_DISPLAY)

    first = _kwargs(data_dir, monkeypatch)["env"]
    second = _kwargs(data_dir, monkeypatch)["env"]

    assert first is not os.environ
    assert first is not second
    assert first["DISPLAY"] == ABSENT_DISPLAY

    first["DISPLAY"] = ":99"
    assert os.environ["DISPLAY"] == ABSENT_DISPLAY
    assert second["DISPLAY"] == ABSENT_DISPLAY


def test_launch_never_sets_a_viewport(data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Neither ``viewport`` nor ``no_viewport`` may be passed.

    Camoufox defaults a window-spoofing persistent context to ``no_viewport=True``,
    but only when the caller supplied neither key. Supplying one silently opts us out
    of the guard against the unbounded Juggler resize handshake.
    """
    kwargs = _kwargs(data_dir, monkeypatch, viewport=(900, 700))

    assert "viewport" not in kwargs
    assert "no_viewport" not in kwargs
    assert kwargs["window"] == (900, 700)


def test_humanize_is_off_by_default(data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CAMOUFOX_HUMANIZE", raising=False)
    assert "humanize" not in _kwargs(data_dir, monkeypatch)


def test_humanize_reaches_camoufox_as_a_float(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When enabled, humanize must be a float and never a bool.

    Camoufox forwards the value with ``isinstance(humanize, (int, float))`` and does
    not special-case ``bool``, which subclasses ``int``. A ``True`` would therefore
    reach Firefox as ``humanize:maxTime = true`` and be rejected outright ("Value for
    key 'humanize:maxTime' is not a double"), killing the launch.
    """
    kwargs = _kwargs(data_dir, monkeypatch, CAMOUFOX_HUMANIZE="1.5")

    assert kwargs["humanize"] == 1.5
    assert isinstance(kwargs["humanize"], float)
    assert not isinstance(kwargs["humanize"], bool)


def test_humanize_rejects_a_boolean_word(data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="CAMOUFOX_HUMANIZE"):
        _kwargs(data_dir, monkeypatch, CAMOUFOX_HUMANIZE="true")


def test_camoufox_bundled_addons_stay_on_by_default(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """uBlock Origin ships in every launch unless someone asks for it to be left out.

    It is real anti-detection and ad-blocking value for a user driving a real site, so
    the marker suite's need for an empty browser must not become everyone's default.
    """
    assert "exclude_addons" not in _kwargs(data_dir, monkeypatch)


def test_camoufox_bundled_addons_can_be_left_out(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The setting excludes Camoufox's whole default set, not one named addon.

    Camoufox's ``launch_options`` calls ``add_default_addons`` unconditionally, so
    ``exclude_addons`` is the only lever; naming the set rather than a member keeps the
    setting honest if upstream bundles a second addon.
    """
    from camoufox.addons import DefaultAddons

    kwargs = _kwargs(data_dir, monkeypatch, CAMOUFOX_BUNDLED_ADDONS="false")

    assert kwargs["exclude_addons"] == list(DefaultAddons)
    assert DefaultAddons.UBO in kwargs["exclude_addons"]


def test_block_trackers_defaults_to_every_protection_on(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The default launch is byte-identical to a build that never knew about the option.

    ``block_trackers`` is inverted: true is today's behaviour. So the default must not
    merely be equivalent, it must send neither key at all -- no ``firefox_user_prefs={}``
    and no ``exclude_addons``, either of which would opt every existing profile into a
    code path nothing measured before.
    """
    kwargs = _kwargs(data_dir, monkeypatch)

    assert "exclude_addons" not in kwargs
    assert "firefox_user_prefs" not in kwargs


def test_block_trackers_false_excludes_ubo_and_sends_the_prefs(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One call asking for tracker requests to go through turns off both mechanisms."""
    from camoufox.addons import DefaultAddons

    from camoufox_mcp.sessions.launch import TRACKER_PREFS_OFF

    kwargs = _kwargs(data_dir, monkeypatch, block_trackers=False)

    assert kwargs["exclude_addons"] == list(DefaultAddons)
    assert kwargs["firefox_user_prefs"] == TRACKER_PREFS_OFF


@pytest.mark.parametrize("block_trackers", [True, False])
def test_the_two_addon_levers_union_instead_of_fighting(
    block_trackers: bool, data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Neither lever can cancel the other, whichever way they are combined.

    ``CAMOUFOX_BUNDLED_ADDONS=false`` is server-wide and means "no bundled extension at
    all", which is what the marker probes need; ``block_trackers=false`` is one session
    asking for a tracker request to go through. Each is a reason to exclude uBlock Origin
    and neither is ever a reason to keep it, so the exclusion is a union -- and only the
    per-call lever also turns Firefox's own protections off.
    """
    from camoufox.addons import DefaultAddons

    kwargs = _kwargs(
        data_dir,
        monkeypatch,
        block_trackers=block_trackers,
        CAMOUFOX_BUNDLED_ADDONS="false",
    )

    assert kwargs["exclude_addons"] == list(DefaultAddons)
    assert ("firefox_user_prefs" in kwargs) is not block_trackers


def test_tracker_prefs_are_a_fresh_dict_per_launch(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Camoufox writes into the prefs mapping it is handed, so it must never be shared.

    ``camoufox.utils`` stores ``gfx.bundled-fonts.activate``, ``permissions.default.image``
    and the cache prefs into the caller's dict. Passing the module constant by reference
    would let one launch's values accumulate in it and reach every later launch.
    """
    from camoufox_mcp.sessions.launch import TRACKER_PREFS_OFF

    before = dict(TRACKER_PREFS_OFF)
    first = _kwargs(data_dir, monkeypatch, block_trackers=False)["firefox_user_prefs"]
    second = _kwargs(data_dir, monkeypatch, block_trackers=False)["firefox_user_prefs"]

    assert first is not second
    assert first is not TRACKER_PREFS_OFF

    first["camoufox.wrote.this"] = True
    assert before == TRACKER_PREFS_OFF
    assert "camoufox.wrote.this" not in second


def test_our_own_addon_survives_block_trackers(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Excluding Camoufox's bundled set never touches the addons this server installs.

    "I Still Don't Care About Cookies" dismisses cookie banners and blocks nothing, so it
    has no business being removed by a flag about trackers. It reaches Camoufox through
    the separate ``addons`` kwarg, and this is that separation asserted.
    """
    kwargs = _kwargs(data_dir, monkeypatch, block_trackers=False, addon_dirs=["/tmp/ours"])

    assert kwargs["addons"] == ["/tmp/ours"]
    assert "exclude_addons" in kwargs


def test_the_capmonster_dir_rides_in_addons_not_in_exclude_addons(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The captcha addon is an ``addons`` entry, never a ``DefaultAddons`` exclusion.

    The per-profile disable gates whether its dir is appended upstream (Session.create),
    so the launch translator must never couple it to ``exclude_addons``, which lists only
    Camoufox's own bundled set. Even with ``block_trackers=false`` the dir stays in.
    """
    kwargs = _kwargs(
        data_dir, monkeypatch, block_trackers=False, addon_dirs=["/tmp/capmonster-copy"]
    )

    assert "/tmp/capmonster-copy" in kwargs["addons"]
    assert "/tmp/capmonster-copy" not in kwargs.get("exclude_addons", [])


def test_browser_build_is_pinned_by_default(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unconfigured server launches the build the project is validated against.

    Without this the Camoufox launcher takes whatever GitHub release matches its
    release-ordinal range, so the browser moves under a frozen Python pin.
    """
    from camoufox_mcp.config import DEFAULT_BROWSER_VERSION

    monkeypatch.delenv("CAMOUFOX_BROWSER_VERSION", raising=False)
    assert _kwargs(data_dir, monkeypatch)["browser"] == DEFAULT_BROWSER_VERSION


def test_browser_pin_is_overridable(data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    kwargs = _kwargs(data_dir, monkeypatch, CAMOUFOX_BROWSER_VERSION="135.0.1-beta.24")
    assert kwargs["browser"] == "135.0.1-beta.24"


def test_virtual_display_stays_linux_only(data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Off Linux, 'virtual' is refused before anything is launched.

    Per-launch env isolation makes display modes safe to mix in one process, but it
    does not make Xvfb portable: Camoufox's own VirtualDisplay refuses to start
    anywhere but Linux, and we say so with a better message first.
    """
    from camoufox_mcp.sessions import launch

    monkeypatch.setattr(launch, "IS_LINUX", False)
    with pytest.raises(ValueError, match="requires Linux"):
        _kwargs(data_dir, monkeypatch, CAMOUFOX_HEADLESS="virtual")


@pytest.mark.parametrize("block_trackers", [None, False])
def test_the_page_world_is_reachable_in_every_launch(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch, block_trackers: bool | None
) -> None:
    """Without the switch a caller's script cannot read one variable the page defined.

    It is not an option: ``evaluate`` and ``wait_for`` address the page's own world in
    every session, and a browser launched without it refuses each of those calls.
    """
    kwargs = _kwargs(data_dir, monkeypatch, block_trackers=block_trackers)

    assert kwargs["main_world_eval"] is True
