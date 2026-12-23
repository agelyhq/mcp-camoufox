"""The settings files of a CapMonster bundle: the solve configuration, with and without a key.

The extension re-reads its ``defaultSettings.json`` on every start, so that file is
authoritative as long as the popup is never opened. The patched bundle reads 2 of them
(``capmonster_patches``): the background script the one holding the client key, every script
running beside a page the one holding :data:`PAGE_KEY`.
"""

from __future__ import annotations

import copy
import json
import shutil
from typing import TYPE_CHECKING, Any

from camoufox_mcp.config_capmonster import CAPTCHA_LIST, CLICK_CAPTCHAS
from camoufox_mcp.sessions.capmonster_patches import KEY_FILE, SETTINGS_FILE, PatchError

if TYPE_CHECKING:
    from pathlib import Path

# What the scripts running beside a page see for a client key. They only test that there is
# one before they start solving; the background script alone sends it.
PAGE_KEY = "held-by-the-background-script"


def blank_shipped_key(bundle: Path) -> None:
    """Blank any client key the bundle ships: the shared cache carries no key at all."""
    path = bundle / SETTINGS_FILE
    path.write_text(json.dumps({**_read_settings(path), "clientKey": ""}), encoding="utf-8")


def write_keyed_copy(bundle: Path, dest: Path, key: str) -> Path:
    """Copy the cached, keyless ``bundle`` to ``dest`` and give the copy its ``key``."""
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(bundle, dest)
    shipped = _read_settings(bundle / SETTINGS_FILE)
    for name, value in ((SETTINGS_FILE, PAGE_KEY), (KEY_FILE, key)):
        settings = _solving_settings(shipped, value)
        (dest / name).write_text(json.dumps(settings), encoding="utf-8")
    return dest


def _solving_settings(shipped: dict[str, Any], key: str) -> dict[str, Any]:
    """Overlay our solve configuration onto a copy of the shipped settings.

    Only the fields that drive auto-solving are set; every other field the extension ships
    (proxy, delays, ignore list, selectors) is preserved. ``isManualResolving: false`` is
    the switch that keeps solving automatic.
    """
    settings = copy.deepcopy(shipped)
    settings["clientKey"] = key
    settings["isEnabled"] = True
    settings["isManualResolving"] = False
    settings["captchaList"] = list(CAPTCHA_LIST)
    for field in ("autoClick", "autoSolve"):
        settings[field] = {**(settings.get(field) or {}), **dict.fromkeys(CLICK_CAPTCHAS, True)}
    return settings


def _read_settings(path: Path) -> dict[str, Any]:
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PatchError(f"{path.name} is missing or does not parse") from exc
    if not isinstance(settings, dict):
        raise PatchError(f"{path.name} does not hold an object")
    return settings
