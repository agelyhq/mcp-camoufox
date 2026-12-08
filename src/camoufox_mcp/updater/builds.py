"""What this process knows about the Camoufox builds on disk, without printing or fetching.

Everything here reads the ``browsers/`` tree and Camoufox's own config file, or rewrites
one key of that file. Nothing here reaches the network, and nothing here calls a
camoufox function that prints: those run in the fetch child (:mod:`.fetch`).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from camoufox.multiversion import InstalledVersion

    from camoufox_mcp.config import ServerConfig

logger = logging.getLogger(__name__)


def installed_build(version: str) -> InstalledVersion | None:
    """The local install of ``version``, or ``None`` when it is not on disk.

    Reads only the ``browsers/`` tree, so it is offline and cheap. A cache we cannot
    read is reported as "not installed", which routes into the (re)install path.
    """
    try:
        from camoufox.multiversion import list_installed

        for installed in list_installed():
            if installed.version.full_string == version:
                return installed
    except Exception:
        logger.debug("Could not enumerate installed Camoufox builds", exc_info=True)
    return None


def binary_present(config: ServerConfig) -> bool:
    """Whether the build this config asks for is on disk, decided without a fetch.

    Unpinned (``latest``), any build this camoufox version supports will do: the start
    launches the newest of them while the refresh looks for a newer one.
    """
    if config.camoufox_binary:
        return Path(config.camoufox_binary).exists()
    if config.browser_version:
        return installed_build(config.browser_version) is not None
    return newest_installed() is not None


def launch_build(config: ServerConfig) -> str | None:
    """The build a launch selects, named outright so camoufox's own pairing has no say.

    camoufox 0.5.9 is stamped with the build it was released with (``browser-pin.json``,
    official 158.0.1-beta.41) and launches that one whenever no build is named, whatever
    is active, downloading it if it is missing. So a launch always names one: the pin
    when it is installed; while it is not, the newest installed build OLDER than the pin
    (:func:`fallback_build`), which the start runs on while the pin downloads in the
    background; unpinned, the newest installed build. ``None`` only under
    ``CAMOUFOX_BINARY``, which names the executable itself, or with nothing installed.
    """
    if config.camoufox_binary:
        return None
    if config.browser_version is None:
        return newest_installed()
    if installed_build(config.browser_version) is not None:
        return config.browser_version
    return fallback_build(config.browser_version) or config.browser_version


def newest_installed() -> str | None:
    """The newest installed build this camoufox version supports, or ``None``."""
    builds = _supported_installs()
    return builds[0].version.full_string if builds else None


def fallback_build(pin: str) -> str | None:
    """The newest installed, supported build older than ``pin``, or ``None``.

    Only an older one: a profile a build has opened refuses every older build, so a
    start on a NEWER build than the pin would leave every profile it touched unusable
    once the pin lands. The pin itself is absent, so no profile here was opened by it,
    and none can have been by a build between this one and the pin unless that build
    was installed and later removed.
    """
    from camoufox.pkgman import Version

    version, _, build = pin.partition("-")
    wanted = Version(build=build, version=version)
    for installed in _supported_installs():
        if installed.version < wanted:
            return installed.version.full_string
    return None


def missing_bundled_addons(config: ServerConfig) -> list[str]:
    """The folders of camoufox's default addons the launch build does not ship.

    camoufox 0.5.9 reads each one beside the build's binary (``<build>/addons/UBO``),
    where 0.5.4 read a folder every build shared, and a build released before that
    layout (152.0.4-beta.28) has none. The browser then launches without uBlock Origin,
    and the only sign is a ``RuntimeWarning`` the quiet launch swallows. Empty when the
    addons are off server-wide, under ``CAMOUFOX_BINARY``, or when nothing is readable.
    """
    if not config.bundled_addons:
        return []
    build = launch_build(config)
    installed = installed_build(build) if build else None
    if installed is None:
        return []
    try:
        from camoufox.addons import DefaultAddons, get_addon_path
        from camoufox.pkgman import launch_path

        executable = launch_path(installed.path)
        folders = [get_addon_path(addon.name, executable) for addon in DefaultAddons]
    except Exception:
        logger.debug("Could not locate the bundled Camoufox addons", exc_info=True)
        return []
    return [str(folder) for folder in folders if not (Path(folder) / "manifest.json").exists()]


def _supported_installs() -> list[InstalledVersion]:
    """The installed builds this camoufox version can launch, newest first. Offline."""
    try:
        from camoufox.multiversion import list_installed

        builds = [build for build in list_installed() if build.version.is_supported()]
    except Exception:
        logger.debug("Could not enumerate installed Camoufox builds", exc_info=True)
        return []
    return sorted(builds, key=lambda build: build.version, reverse=True)


def activate(version: str) -> None:
    """Make ``version`` the ACTIVE install when it is on disk and not already active.

    A local, idempotent rewrite of one config key. Camoufox derives the spoofed Firefox
    version and the asset paths it reads from the active install, not from the binary a
    launch selects, so a present-but-inactive pin ships a mismatched user agent.
    """
    from camoufox.multiversion import set_active

    installed = installed_build(version)
    if installed is not None and not installed.is_active:
        set_active(installed.relative_path)
