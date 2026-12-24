"""The shared CapMonster cache: fetch the latest bundle from AMO, patch it, store it.

Silent (plain ``urlopen`` + ``zipfile``, prints nothing, swaps no process stream) and
keyless: the client key is NEVER written here, only into the per-launch copy made by
:mod:`camoufox_mcp.sessions.capmonster_addon`. Every network/disk boundary is an injected
callable (``query``/``download``) so the whole module is driven offline by tests.

Layout under ``<data_dir>/addons/capmonster/patched-<revision>/``: a ``<version>/`` directory
per patched bundle, a ``<version>.json`` verdict on it (:mod:`.capmonster_verdicts`), and a
``VERSION`` marker naming the newest. A bundle some other revision prepared, or 0.9.0, which
had none and left the leak in, is therefore never read; the next install deletes it. The
bundle before the newest is kept until the newest is proven safe.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.request import urlopen

from camoufox_mcp.config_capmonster import AMO_API_URL, AMO_QUERY_TIMEOUT
from camoufox_mcp.sessions.addons import download_sync, extract_xpi
from camoufox_mcp.sessions.capmonster_patches import PATCH_REVISION, PatchError, patch_bundle
from camoufox_mcp.sessions.capmonster_settings import blank_shipped_key
from camoufox_mcp.sessions.capmonster_verdicts import (
    Outcome,
    Verdict,
    forget_verdict,
    read_verdict,
    write_verdict,
)

if TYPE_CHECKING:
    from camoufox_mcp.config import ServerConfig

logger = logging.getLogger(__name__)

AMOQuery = Callable[[str], "tuple[str, str]"]
Downloader = Callable[[str, Path], None]

# Serializes the download/extract/promote critical section across the whole process. The
# cold-cache launch path (``ensure_cache``) and the 24h background refresh both reach
# ``_install`` from the same process on their own worker threads; without this lock they race
# and ``promote`` rmtrees the ``<version>/`` dir the peer's copytree is reading.
INSTALL_LOCK = threading.Lock()

_CACHE_SUBDIR = "capmonster"
_REVISION_PREFIX = "patched-"
_VERSION_MARKER = "VERSION"
_STAGING_PREFIX = "stage-"
# A version names a directory and a file here, and it comes from the network.
_VERSION_SHAPE = re.compile(r"[0-9][0-9A-Za-z._-]*")


class SolverUnavailableError(Exception):
    """No bundle can be given the client key; the message is shown to the caller."""


def _amo_query(url: str) -> tuple[str, str]:
    """Read ``current_version`` from the AMO metadata endpoint: ``(version, file_url)``."""
    with urlopen(url, timeout=AMO_QUERY_TIMEOUT) as response:
        payload = json.loads(response.read().decode("utf-8"))
    current = payload["current_version"]
    return str(current["version"]), str(current["file"]["url"])


# Public default seams: other modules wire these rather than importing the underscore names.
DEFAULT_QUERY: AMOQuery = _amo_query
DEFAULT_DOWNLOAD: Downloader = download_sync


def cache_root(config: ServerConfig) -> Path:
    """Where this patch revision keeps its bundles and their verdicts."""
    return config.addons_dir / _CACHE_SUBDIR / f"{_REVISION_PREFIX}{PATCH_REVISION}"


def cached_versions(config: ServerConfig) -> list[str]:
    """The patched versions on disk, the newest first. Offline, never raises."""
    root = cache_root(config)
    try:
        manifests = sorted(
            root.glob("*/manifest.json"), key=lambda path: path.stat().st_mtime_ns, reverse=True
        )
        newest = _marked_version(root)
    except OSError:
        return []
    versions = [path.parent.name for path in manifests if _is_version(path.parent.name)]
    return sorted(versions, key=lambda version: version != newest)


def refresh_cache(
    config: ServerConfig,
    *,
    query: AMOQuery = DEFAULT_QUERY,
    download: Downloader = DEFAULT_DOWNLOAD,
) -> bool:
    """Make the cache hold the latest bundle; return whether it changed. Raises on failure.

    Queries AMO, and when the latest version differs from the cached one downloads the XPI,
    extracts it, patches it and promotes it under ``<version>/``. A version the patches do
    not fit is recorded as refused and raises :class:`PatchError`; one already refused is
    not downloaded again. The bundles already cached are untouched either way.
    """
    version, url = query(AMO_API_URL)
    if not _is_version(version):
        raise ValueError(f"unexpected CapMonster version {version!r}")
    if is_refused(config, version) or _is_newest(config, version):
        return False
    _install(config, version, url, download)
    return True


def ensure_cache(
    config: ServerConfig,
    *,
    query: AMOQuery = DEFAULT_QUERY,
    download: Downloader = DEFAULT_DOWNLOAD,
) -> None:
    """The launch-critical path: at least 1 patched bundle on disk, fetched on a cold cache.

    A present cache returns WITHOUT any network call (the hot path never does the version
    check). Raises :class:`SolverUnavailableError` when there is still nothing to load.
    """
    if cached_versions(config):
        return
    try:
        refresh_cache(config, query=query, download=download)
    except PatchError:
        logger.warning("CapMonster extension refused", exc_info=True)
    except Exception as exc:
        logger.warning("CapMonster cold-cache fetch failed", exc_info=True)
        raise SolverUnavailableError("its extension could not be downloaded") from exc
    if not cached_versions(config):
        raise SolverUnavailableError("its current extension was refused as unsafe for the key")


def is_refused(config: ServerConfig, version: str) -> bool:
    verdict = read_verdict(cache_root(config), version)
    return verdict is not None and verdict.outcome is Outcome.REFUSED


def refuse(config: ServerConfig, version: str, reason: str) -> None:
    """Record that ``version`` must never get the key, and delete its bundle if any."""
    root = cache_root(config)
    write_verdict(root, version, Verdict(Outcome.REFUSED, reason))
    shutil.rmtree(root / version, ignore_errors=True)


def drop_older(config: ServerConfig, proven: str) -> None:
    """Delete the bundles kept in case ``proven``, the newest, was not safe."""
    root = cache_root(config)
    with INSTALL_LOCK:
        if _marked_version(root) != proven:
            return
        for version in cached_versions(config):
            if version != proven:
                shutil.rmtree(root / version, ignore_errors=True)
                forget_verdict(root, version)


def _is_version(name: str) -> bool:
    return _VERSION_SHAPE.fullmatch(name) is not None


def _marked_version(root: Path) -> str | None:
    try:
        return (root / _VERSION_MARKER).read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def _is_newest(config: ServerConfig, version: str) -> bool:
    return _marked_version(cache_root(config)) == version and version in cached_versions(config)


def _install(config: ServerConfig, version: str, url: str, download: Downloader) -> None:
    """Install ``version`` into the cache, serialized process-wide and idempotent.

    The re-check under :data:`INSTALL_LOCK` lets a caller that waited while a peer installed
    this very version reuse that result instead of fetching a second time. Because the
    redundant install is skipped, the promote never rmtrees a ``<version>/`` directory a
    concurrent copy is reading: the only one left there is an older install of a version AMO
    went back to.
    """
    with INSTALL_LOCK:
        if not _is_newest(config, version):
            _download_patch_promote(config, version, url, download)


def _download_patch_promote(
    config: ServerConfig, version: str, url: str, download: Downloader
) -> None:
    """Download, extract, patch and keyless-promote the bundle into ``<version>/``."""
    config.ensure_addons_dir()
    root = cache_root(config)
    root.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=_STAGING_PREFIX, dir=root))
    try:
        xpi = staging / "capmonster.xpi"
        download(url, xpi)
        extracted = staging / "unpacked"
        extract_xpi(xpi, extracted)
        try:
            patch_bundle(extracted)
            blank_shipped_key(extracted)
        except PatchError as exc:
            refuse(config, version, f"the patches do not fit: {exc}")
            raise
        dest = root / version
        if dest.exists():
            shutil.rmtree(dest)
        forget_verdict(root, version)
        extracted.replace(dest)
        (root / _VERSION_MARKER).write_text(version, encoding="utf-8")
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    _delete_superseded(root)


def _delete_superseded(root: Path) -> None:
    """Delete what 0.9.0 (unpatched bundles) and older patch revisions left in the cache."""
    for entry in root.parent.iterdir():
        revision = entry.name.removeprefix(_REVISION_PREFIX)
        if entry.name.startswith(_REVISION_PREFIX) and (
            not revision.isdigit() or int(revision) >= PATCH_REVISION
        ):
            continue
        if entry.is_dir():
            shutil.rmtree(entry, ignore_errors=True)
        else:
            entry.unlink(missing_ok=True)
