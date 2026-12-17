"""The launch seam: the per-launch, keyed copy of the CapMonster bundle.

The shared cache is keyless. Here the cached bundle is copied into the session's ephemeral
addons temp dir and the client key is written INTO THAT COPY ONLY, so the key lives exactly
as long as the launch and is removed by ``cleanup_addons`` at close. The key never reaches
the shared cache, a log or telemetry: it is config, carried into the extension's own
settings file and nowhere else.
"""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from camoufox_mcp.sessions.capmonster_cache import ensure_cache
from camoufox_mcp.sessions.capmonster_settings import build_default_settings

if TYPE_CHECKING:
    from camoufox_mcp.config import ServerConfig
    from camoufox_mcp.sessions.init_options import SessionInitOptions

logger = logging.getLogger(__name__)

Resolver = Callable[["ServerConfig"], "Path | None"]

_SETTINGS_FILE = "defaultSettings.json"


async def append_capmonster(
    config: ServerConfig,
    opts: SessionInitOptions,
    addon_dirs: list[str],
    tmp_root: Path | None,
) -> Path | None:
    """Append the keyed CapMonster dir to ``addon_dirs`` when enabled; return the temp root.

    Enabled iff a client key is configured AND the session opted in (``captcha_solver``).
    A temp root is created if the addon pipeline made none (empty ``CAMOUFOX_ADDON_URLS``),
    so the keyed copy has a home the existing cleanup removes at close. The disk work runs
    off the event loop. Fail-open: any failure (an unavailable cache, or a copy/parse error
    on a restructured or corrupt bundle) appends nothing and still returns ``root``, so the
    launch proceeds without the addon and the temp root stays referenced for cleanup.
    """
    if config.capmonster_key is None or not opts.captcha_solver:
        return tmp_root
    root = tmp_root or Path(tempfile.mkdtemp(prefix="camoufox-addons-"))
    try:
        prepared = await asyncio.to_thread(prepare_capmonster_dir, config, tmp_root=root)
    except Exception:
        logger.warning("CapMonster addon preparation failed; launching without it", exc_info=True)
        return root
    if prepared is not None:
        addon_dirs.append(prepared)
    return root


def _resolve_base(config: ServerConfig) -> Path | None:
    return ensure_cache(config)


def prepare_capmonster_dir(
    config: ServerConfig,
    *,
    tmp_root: Path,
    resolve: Resolver = _resolve_base,
) -> str | None:
    """Copy the cached bundle into ``tmp_root`` and inject the key; return the copy path.

    ``resolve`` yields the shared, keyless cache dir (fetched on a cold cache); ``None``
    means the cache is unavailable and the launch proceeds without the addon. The key is
    written only into the copy's ``defaultSettings.json`` — the cache stays keyless.
    """
    base = resolve(config)
    if base is None:
        return None
    dest = tmp_root / "capmonster"
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(base, dest)
    settings_path = dest / _SETTINGS_FILE
    existing = json.loads(settings_path.read_text(encoding="utf-8"))
    merged = build_default_settings(existing, config.capmonster_key or "")
    settings_path.write_text(json.dumps(merged), encoding="utf-8")
    return str(dest)
