from __future__ import annotations

import asyncio
import hashlib
import logging
import shutil
import zipfile
from functools import partial
from typing import TYPE_CHECKING
from urllib.request import urlopen

if TYPE_CHECKING:
    from pathlib import Path

    from camoufox_mcp.sessions.addons_root import AddonsRoot

logger = logging.getLogger(__name__)

# Per-socket-operation deadline on an addon download. Without one, a host that accepts
# the connection and then says nothing holds the download thread forever, and with it
# the session creation that awaits it: in daemon mode that is one unreachable addon
# host against every client the process serves. A timeout is not fatal here, it is the
# per-addon warning below, and the browser launches without that addon.
DOWNLOAD_TIMEOUT = 30.0


def _url_cache_key(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()[:16]


def download_sync(url: str, dest: Path) -> None:
    """Fetch one XPI to ``dest``, under a deadline, and only ever whole.

    The bytes land in a sibling ``.part`` file and are renamed into place at the end,
    so an interrupted download cannot leave a truncated archive that every later run
    would find in the cache and trust.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(f"{dest.name}.part")
    try:
        with urlopen(url, timeout=DOWNLOAD_TIMEOUT) as response, part.open("wb") as out:
            shutil.copyfileobj(response, out)
        part.replace(dest)
    finally:
        part.unlink(missing_ok=True)


def extract_xpi(xpi_path: Path, dest_dir: Path) -> None:
    if dest_dir.exists():
        shutil.rmtree(dest_dir)
    dest_dir.mkdir(parents=True)
    with zipfile.ZipFile(xpi_path) as zf:
        zf.extractall(dest_dir)


async def prepare_addons(
    urls: tuple[str, ...],
    *,
    cache_dir: Path,
    root: AddonsRoot,
) -> list[str]:
    """Download addons (cached in ``cache_dir``), extract them in ``root``; their folders."""
    addon_dirs: list[str] = []

    for url in urls:
        key = _url_cache_key(url)
        xpi_path = cache_dir / f"{key}.xpi"

        try:
            if not xpi_path.exists():
                logger.info("Downloading addon: %s", url)
                await asyncio.to_thread(download_sync, url, xpi_path)

            addon_dirs.append(await root.write(partial(_extract, xpi_path, key)))
        except Exception:
            logger.warning("Failed to load addon %s", url, exc_info=True)

    return addon_dirs


def _extract(xpi_path: Path, name: str, root: Path) -> str:
    extract_xpi(xpi_path, root / name)
    return str(root / name)
