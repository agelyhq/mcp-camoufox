"""The shared CapMonster cache: fetch the latest bundle from AMO, patch it, store it.

Silent (plain ``urlopen`` + ``zipfile``, prints nothing, swaps no process stream) and
keyless: the client key is NEVER written here, only into the per-launch copy made by
:mod:`camoufox_mcp.sessions.capmonster_addon`. Every network/disk boundary is an injected
callable (``query``/``download``) so the whole module is driven offline by tests.

Layout under ``<data_dir>/addons/capmonster/``: a ``VERSION`` marker naming the installed
version, and a ``<version>/`` directory holding the extracted, Turnstile-patched bundle.
"""

from __future__ import annotations

import json
import logging
import shutil
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.request import urlopen

from camoufox_mcp.config_capmonster import AMO_API_URL, AMO_QUERY_TIMEOUT
from camoufox_mcp.sessions.addons import download_sync, extract_xpi
from camoufox_mcp.sessions.capmonster_settings import (
    patch_turnstile_filter,
    without_client_key,
)

if TYPE_CHECKING:
    from camoufox_mcp.config import ServerConfig

logger = logging.getLogger(__name__)

AMOQuery = Callable[[str], "tuple[str, str]"]
Downloader = Callable[[str, Path], None]

# Serializes the download/extract/promote critical section across the whole process. The
# cold-cache launch path (``ensure_cache``) and the 24h background refresh both reach
# ``_install`` from the same process on their own worker threads; without this lock they race
# and ``promote`` rmtrees the ``<version>/`` dir the peer's copytree is reading. Public so a
# test can substitute an instrumented lock through this name rather than monkeypatch a private
# one.
INSTALL_LOCK = threading.Lock()

_CACHE_SUBDIR = "capmonster"
_VERSION_MARKER = "VERSION"
_SETTINGS_FILE = "defaultSettings.json"
_PATCH_TARGETS = ("content.js", "background.js")


def _amo_query(url: str) -> tuple[str, str]:
    """Read ``current_version`` from the AMO metadata endpoint: ``(version, file_url)``."""
    with urlopen(url, timeout=AMO_QUERY_TIMEOUT) as response:
        payload = json.loads(response.read().decode("utf-8"))
    current = payload["current_version"]
    return str(current["version"]), str(current["file"]["url"])


def _download(url: str, dest: Path) -> None:
    """Fetch one XPI to ``dest``, whole-or-nothing, under the addon-download deadline."""
    download_sync(url, dest)


# Public default seams: other modules wire these rather than importing the underscore names.
DEFAULT_QUERY: AMOQuery = _amo_query
DEFAULT_DOWNLOAD: Downloader = _download


def _cache_root(config: ServerConfig) -> Path:
    return config.addons_dir / _CACHE_SUBDIR


def cached_version(config: ServerConfig) -> str | None:
    """The version named by the on-disk marker, or ``None``. Offline, never raises."""
    try:
        return (_cache_root(config) / _VERSION_MARKER).read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def cached_base_dir(config: ServerConfig) -> Path | None:
    """The extracted bundle directory if one is cached and holds a manifest. Offline."""
    version = cached_version(config)
    if version is None:
        return None
    base = _cache_root(config) / version
    return base if (base / "manifest.json").is_file() else None


def latest_version_and_url(*, query: AMOQuery = DEFAULT_QUERY) -> tuple[str, str]:
    """The latest published ``(version, xpi_url)`` from AMO. Raises on a failed query."""
    return query(AMO_API_URL)


def refresh_cache(
    config: ServerConfig,
    *,
    query: AMOQuery = DEFAULT_QUERY,
    download: Downloader = DEFAULT_DOWNLOAD,
) -> bool:
    """Make the cache hold the latest bundle; return whether it changed. Raises on failure.

    Queries AMO, and when the latest version differs from the cached one (or no bundle is
    cached) downloads the XPI, extracts it, patches out the Turnstile filter, blanks the
    shipped demo key and promotes it under ``<version>/``. The caller decides what a
    failure means: the 24h background refresh swallows it (stamp unwritten, retried next
    start), the launch-critical :func:`ensure_cache` swallows it (launch without the addon).
    """
    version, url = latest_version_and_url(query=query)
    if version == cached_version(config) and cached_base_dir(config) is not None:
        return False
    _install(config, version, url, download)
    return True


def ensure_cache(
    config: ServerConfig,
    *,
    query: AMOQuery = DEFAULT_QUERY,
    download: Downloader = DEFAULT_DOWNLOAD,
) -> Path | None:
    """The launch-critical path: the cached bundle dir, fetching once on a cold cache.

    A present cache is returned WITHOUT any network call (the hot path never does the
    version check). A cold cache triggers exactly one refresh; any failure is swallowed and
    ``None`` returned, so a launch proceeds without the addon rather than failing.
    """
    base = cached_base_dir(config)
    if base is not None:
        return base
    try:
        refresh_cache(config, query=query, download=download)
    except Exception:
        logger.warning("CapMonster cold-cache fetch failed; launching without it", exc_info=True)
        return None
    return cached_base_dir(config)


def _install(config: ServerConfig, version: str, url: str, download: Downloader) -> None:
    """Install ``version`` into the cache, serialized process-wide and idempotent.

    The cold-cache launch path (:func:`ensure_cache`) and the 24h background refresh both
    reach here on their own worker threads in the same process. :data:`INSTALL_LOCK` makes
    the download/extract/promote critical section mutually exclusive, and the re-check under
    the lock lets a caller that waited while a peer installed this very version reuse that
    result instead of fetching a second time. Because the redundant install is skipped, the
    promote never rmtrees a ``<version>/`` directory a concurrent copy is reading: the only
    ``rmtree`` left targets a partial leftover (no manifest) that no reader is ever handed.
    """
    with INSTALL_LOCK:
        if version == cached_version(config) and cached_base_dir(config) is not None:
            return
        _download_extract_promote(config, version, url, download)


def _download_extract_promote(
    config: ServerConfig, version: str, url: str, download: Downloader
) -> None:
    """Download, extract, patch and keyless-promote the bundle into ``<version>/``."""
    root = config.ensure_addons_dir() / _CACHE_SUBDIR
    root.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix="capmonster-stage-", dir=root))
    try:
        xpi = staging / "capmonster.xpi"
        download(url, xpi)
        extracted = staging / "unpacked"
        extract_xpi(xpi, extracted)
        _patch_bundle(extracted, version)
        _strip_cache_key(extracted)
        dest = root / version
        if dest.exists():
            shutil.rmtree(dest)
        extracted.replace(dest)
        (root / _VERSION_MARKER).write_text(version, encoding="utf-8")
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def _patch_bundle(extracted: Path, version: str) -> None:
    """Strip the Firefox Turnstile filter from both scripts, warning if a file lacks it."""
    for name in _PATCH_TARGETS:
        target = extracted / name
        try:
            patched, matched = patch_turnstile_filter(target.read_text(encoding="utf-8"))
        except OSError:
            logger.warning("CapMonster bundle %s@%s missing; skipping patch", name, version)
            continue
        if not matched:
            logger.warning(
                "CapMonster Turnstile filter not found in %s@%s; Turnstile may not solve",
                name,
                version,
            )
            continue
        target.write_text(patched, encoding="utf-8")


def _strip_cache_key(extracted: Path) -> None:
    """Blank the shipped demo client key so the shared cache carries no key at all.

    An absent settings file means a restructured bundle with no key to blank: warn and
    leave it. A present-but-unparseable file might still hold the demo key and we cannot
    prove the cache keyless, so raise to refuse the bundle rather than promote it with a
    key; the caller swallows it (launch without the addon, next refresh retries).
    """
    settings = extracted / _SETTINGS_FILE
    try:
        raw = settings.read_text(encoding="utf-8")
    except OSError:
        logger.warning("CapMonster bundle missing %s; shared cache left keyless", _SETTINGS_FILE)
        return
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise ValueError(
            f"CapMonster bundle {_SETTINGS_FILE} does not parse; refusing to cache it"
        ) from exc
    settings.write_text(json.dumps(without_client_key(data)), encoding="utf-8")
