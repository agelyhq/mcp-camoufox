"""The edits that make a CapMonster bundle safe to give a client key to. All of them, or none.

As shipped (measured on 1.4.6 under Camoufox 159), the extension hands its settings, the
client key included, to every page: its content script has them posted with
``window.postMessage(..., "*")`` at load, and the settings file is web-accessible at an
address any page learns from the ``<script>`` tags the extension injects. It also takes
orders from pages: a ``propertySet`` event writes any setting into the extension's storage,
the address the key is sent to among them, and that storage outlives the browser.

So the key leaves the page's side altogether. Every script but the background one keeps
reading ``defaultSettings.json``, which only ever holds a placeholder; the background
script, the only one that talks to the vendor, reads :data:`KEY_FILE`, which no page can
fetch. The relays that sent the settings to the page are removed too, at both ends, and so
are the listeners that let a page change them. The background script sends the key to the
vendor's own addresses alone, whatever a profile's storage already says. A captcha image is
read from the web or from the page itself, never from the extension's own files, whichever
script reads it, and an hCaptcha frame is known by its real address alone.

An edit that does not match exactly as often as expected means a bundle nobody has read:
:class:`PatchError`, and the bundle is never given a key. ``capmonster_check`` then proves
on a real browser what these edits are meant to do.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from fnmatch import fnmatchcase
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

# Bumped with every change to the edits or to the check: a bundle prepared under another
# revision is never read (see ``capmonster_cache``), so an upgrade re-patches or rejects it.
PATCH_REVISION = 3

SETTINGS_FILE = "defaultSettings.json"
KEY_FILE = "backgroundSettings.json"
MANIFEST_FILE = "manifest.json"

_PRIVATE_FILES = (SETTINGS_FILE, KEY_FILE)


class PatchError(ValueError):
    """The bundle is not the one the patches were written for; it must not get the key."""


@dataclass(frozen=True)
class _Edit:
    file: str
    shipped: str
    patched: str
    times: int = 1


# The Firefox build strips Turnstile from its captcha list when it reads it.
_TURNSTILE_FILTER = '.filter((e=>"Turnstile"!==e))'

# In every script that runs beside a page and holds the settings: an order from the page.
_PAGE_WRITES_SETTINGS = (
    'window&&window.addEventListener("propertySet",'
    "(e=>{this.setSetting(e.detail.property,e.detail.value)}))"
)
_SCRIPTS_TAKING_ORDERS = ("content.js", "recaptcha.js", "hcaptcha.js", "blsInterceptor.js")

_EDITS = (
    _Edit("content.js", _TURNSTILE_FILTER, ""),
    _Edit("background.js", _TURNSTILE_FILTER, ""),
    _Edit(
        "background.js",
        f'getFileURL("{SETTINGS_FILE}")',
        f'getFileURL("{KEY_FILE}")',
    ),
    # At load: every setting, sent to the page.
    _Edit(
        "content.js",
        '(0,a.invokeInRuntime)("ContextHelperService:setSettingsToGlobal",n.getAllSettings()),',
        "",
    ),
    # Later: each setting that changes.
    _Edit(
        "content.js",
        '(0,a.invokeInRuntime)("ContextHelperService:dispatchEventToPage","paramsChange",'
        "{detail:{name:t,value:n}})",
        "void 0",
    ),
    # The other end of the first one, whoever asks for it.
    _Edit(
        "pageScriptHandler.js",
        'window.postMessage({source:"CapMonsterPopup",type:"setSettingsToGlobalEvent",payload:r},"*")',
        "void 0",
    ),
    *(_Edit(file, _PAGE_WRITES_SETTINGS, "void 0") for file in _SCRIPTS_TAKING_ORDERS),
    # Where the key is sent: ``u`` and ``l`` are the vendor's standard and enterprise addresses.
    # The stored one is believed only when it is the second: a page may have written it.
    _Edit(
        "background.js",
        "return e.apiURL||(yield this.setAPIUrl(u)),e.apiURL||u",
        "return e.apiURL===l?l:u",
    ),
    # The image of a captcha, at an address the page chose. Checked on the answer, so that a
    # redirect to one of the extension's own files is refused as well.
    _Edit(
        "background.js",
        'const t=yield fetch(e,{credentials:"include"}),n=yield t.blob();',
        'const t=yield fetch(e,{credentials:"include"});if(!/^https?:/.test(t.url))return null;'
        "const n=yield t.blob();",
    ),
    # The same, for the 2 scripts that read an image themselves; they also read the page's own.
    *(
        _Edit(
            file,
            f"const t=yield fetch(e),{blob}=yield t.blob();",
            'const t=yield fetch(e);if(!/^(https?|data|blob):/.test(t.url))throw Error("not a web image");'
            f"const {blob}=yield t.blob();",
        )
        for file, blob in (("content.js", "n"), ("hcaptcha.js", "r"))
    ),
    # hCaptcha's own frames, which were recognised by an address found anywhere in the page's.
    _Edit(
        "hcaptcha.js",
        r"/https:\/\/newassets.hcaptcha.com\/",
        r"/^https:\/\/newassets\.hcaptcha\.com\/",
        times=2,
    ),
)


def patch_bundle(bundle: Path) -> None:
    """Apply every edit to the unpacked ``bundle``, or raise :class:`PatchError`."""
    for edit in _EDITS:
        _apply(bundle / edit.file, edit)
    _hide_private_files(bundle / MANIFEST_FILE)
    if (bundle / KEY_FILE).exists():
        raise PatchError(f"the bundle ships its own {KEY_FILE}")


def _apply(path: Path, edit: _Edit) -> None:
    source = _read(path)
    found = source.count(edit.shipped)
    if found != edit.times:
        raise PatchError(
            f"{edit.file}: {found} occurrences of {edit.shipped!r}, {edit.times} expected"
        )
    path.write_text(source.replace(edit.shipped, edit.patched), encoding="utf-8")


def _hide_private_files(path: Path) -> None:
    """Take the settings files out of ``web_accessible_resources``, which pages can fetch."""
    try:
        manifest = json.loads(_read(path))
        exposed = manifest["web_accessible_resources"]
    except (ValueError, KeyError, TypeError) as exc:
        raise PatchError(f"{MANIFEST_FILE}: no readable web_accessible_resources") from exc
    if not isinstance(exposed, list) or not all(isinstance(entry, str) for entry in exposed):
        raise PatchError(f"{MANIFEST_FILE}: web_accessible_resources is not a list of names")
    kept = [entry for entry in exposed if entry.lstrip("/") != SETTINGS_FILE]
    for entry in kept:
        if any(fnmatchcase(name, entry.lstrip("/")) for name in _PRIVATE_FILES):
            raise PatchError(f"{MANIFEST_FILE}: {entry!r} exposes the settings files")
    manifest["web_accessible_resources"] = kept
    path.write_text(json.dumps(manifest), encoding="utf-8")


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise PatchError(f"{path.name} is missing or unreadable") from exc
