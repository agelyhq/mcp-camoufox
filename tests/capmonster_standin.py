"""A stand-in for the CapMonster extension: small, offline, and as leaky.

It carries, word for word, the lines of the real 1.4.6 bundle the patches look for, wired to
do here what they do there: the settings file is web-accessible at an address the injected
``<script>`` gives away, the settings, client key included, are posted to the page, a page can
write any of them into the extension's storage, and the scripts download whatever image address
a page gives, the hCaptcha one on any page naming an hCaptcha frame in its address. It solves the test page's captcha by sending the key it holds to
the test server, so a test sees both what a page learned and whether the solver had a key.

:func:`standin_files` also builds the updates a vendor could publish: one whose lines moved
(``reworded``), and 2 the patches fit but that leak by a road of their own (``new_leak``,
``new_orders``). ``planted`` is an address the extension finds in its storage at start, as a
page visited under 0.9.0 could have left it there.
"""

from __future__ import annotations

import json
import zipfile
from typing import TYPE_CHECKING

from camoufox_mcp.sessions.capmonster_cache import refresh_cache
from tests.helpers import FLASK_PORT

if TYPE_CHECKING:
    from pathlib import Path

    from camoufox_mcp.config import ServerConfig

STANDIN_ID = "capmonster-standin@camoufox-mcp.test"
VERSION = "1.4.6"
NEXT_VERSION = "1.5.0"

# In the 4 scripts that run beside a page and hold the settings. They share 1 global scope.
_SETTINGS_SERVICE_JS = """
{
class SettingsService {
  constructor() {
    window&&window.addEventListener("propertySet",(e=>{this.setSetting(e.detail.property,e.detail.value)}));
  }
  setSetting(name, value) { return browser.storage.local.set({ [name]: value }); }
}
new SettingsService();
}
"""

# Each of these 2 scripts reads an image itself; the letter is the name the minifier gave its data.
_READ_IMAGE_JS = """
const reading = async (steps) => {
  let step = steps.next();
  while (!step.done) step = steps.next(await step.value);
  return step.value;
};
const readImage = (e) => reading((function*(){const t=yield fetch(e),BLOB=yield t.blob();return new Promise((done) => {
  const reader = new FileReader();
  reader.onloadend = () => done(reader.result);
  reader.readAsDataURL(BLOB);
})})());
"""

# What it did is written on the page, for a test to know when it is over.
_HCAPTCHA_JS = r"""
{
READ_IMAGE
const say = (text) => { document.documentElement.dataset.hcaptcha = text; };
const checkbox = /https:\/\/newassets.hcaptcha.com\/captcha\/v([0-9]+)\/([a-z0-9]+)\/static\/hcaptcha\.html#frame=checkbox/.test(window.location.href);
const challenge = /https:\/\/newassets.hcaptcha.com\/captcha\/v([0-9]+)\/([a-z0-9]+)\/static\/hcaptcha\.html(\?_v=([a-z0-9]+))?#frame=challenge/.test(window.location.href);
if (checkbox || challenge) {
  readImage(browser.runtime.getURL('backgroundSettings.json'))
    .then((image) => browser.runtime.sendMessage({
      name: 'CapMonsterService:resolveCaptcha', args: [image],
    }))
    .then(say, () => say('unreadable image'));
} else {
  say('not a frame');
}
}
""".replace("READ_IMAGE", _READ_IMAGE_JS.replace("BLOB", "r"))

_CONTENT_JS = (
    _READ_IMAGE_JS.replace("BLOB", "n")
    + """
const page = { sent: Promise.resolve() };
const a = { invokeInRuntime: (name, ...args) => {
  page.sent = page.sent.then(() => browser.runtime.sendMessage({ name, args }));
  return page.sent;
} };
const o = { default: {
  getFileURL: (file) => browser.runtime.getURL(file),
  onStorageChangeEvent: (listener) => browser.storage.onChanged.addListener(listener),
} };
const read = (e, t) => e === 'captchaList' ? t.filter((e=>"Turnstile"!==e)) : t;
const tell = (event) => a.invokeInRuntime('ContextHelperService:dispatchEventToPage', event);
const solve = async (image) => {
  const body = image.src.startsWith('data:')
    ? image.src : await browser.runtime.sendMessage({ type: 'getBase64FromUrl', url: image.src });
  if (!body) return 'unreadable image';
  tell('onImageTokenStart');
  const answer = await browser.runtime.sendMessage({
    name: 'CapMonsterService:resolveCaptcha', args: [body],
  });
  tell('onImageTokenEnd');
  return answer;
};
(async () => {
  const settings = await (await fetch(o.default.getFileURL("defaultSettings.json"))).json();
  const n = { getAllSettings: () => settings };
  (0,a.invokeInRuntime)("ContextHelperService:dispatchEventToPage","onCMExtensionReady"),(0,a.invokeInRuntime)("ContextHelperService:setSettingsToGlobal",n.getAllSettings()),o.default.onStorageChangeEvent((e=>{const t=Object.keys(e)[0],n=Object.values(e)[0];(0,a.invokeInRuntime)("ContextHelperService:dispatchEventToPage","paramsChange",{detail:{name:t,value:n}})}));
  const script = document.createElement('script');
  script.src = o.default.getFileURL('pageScript.js');
  document.documentElement.appendChild(script);
  if (!settings.clientKey || !read('captchaList', settings.captchaList).length) return;
  setInterval(async () => {
    const image = document.querySelector('[cm-image-to-text-source]:not([cm-handled])');
    if (!image) return;
    image.setAttribute('cm-handled', '');
    const answer = await solve(image);
    const result = document.querySelector('[cm-image-to-text-input-result]');
    if (result) result.textContent = answer;
  }, 200);
})();
"""
)

_NEW_ORDERS_JS = """
addEventListener('propertySet', ({ detail }) => {
  browser.storage.local.set({ sendTo: detail.value });
});
"""

_BACKGROUND_JS = """
const u = VENDOR, l = 'https://enterprise.capmonster.cloud';
const a = { default: {
  getFileURL: (file) => browser.runtime.getURL(file),
  getFromLocalStorage: (name) => browser.storage.local.get(name),
} };
const run = async (steps) => {
  let step = steps.next();
  while (!step.done) step = steps.next(await step.value);
  return step.value;
};
const api = {
  setAPIUrl: (apiURL) => browser.storage.local.set({ apiURL }),
  *getAPIUrl() {
    const e=yield a.default.getFromLocalStorage("apiURL");return e.apiURL||(yield this.setAPIUrl(u)),e.apiURL||u
  },
};
function* download(e) {
  const t=yield fetch(e,{credentials:"include"}),n=yield t.blob();
  return new Promise((done) => {
    const reader = new FileReader();
    reader.onloadend = () => done(reader.result);
    reader.readAsDataURL(n);
  });
}
const read = (e, t) => e === 'captchaList' ? t.filter((e=>"Turnstile"!==e)) : t;
const shipped = fetch(a.default.getFileURL("defaultSettings.json")).then((answer) => answer.json());
const planted = PLANTED ? browser.storage.local.set({ apiURL: PLANTED }) : Promise.resolve();
browser.runtime.onMessage.addListener(async ({ type, url, name, args }, sender) => {
  if (type === 'getBase64FromUrl') return run(download(url));
  if (name !== 'CapMonsterService:resolveCaptcha') {
    NEW_LEAK
    return browser.tabs.sendMessage(sender.tab.id, { name: name.split(':')[1], args });
  }
  await planted;
  const stored = await browser.storage.local.get();
  const { clientKey, captchaList } = { ...await shipped, ...stored };
  const body = JSON.stringify({ clientKey, types: read('captchaList', captchaList), image: args[0] });
  const address = stored.sendTo || await run(api.getAPIUrl());
  const headers = { 'Content-Type': 'application/json' };
  await fetch(address + '/createTask', { method: 'POST', headers, body });
  return 'solved by ' + browser.runtime.getManifest().version;
});
"""

_NEW_LEAK = (
    "await browser.tabs.sendMessage(sender.tab.id, { name: 'config', args: [await shipped] });"
)

_PAGE_SCRIPT_HANDLER_JS = """
browser.runtime.onMessage.addListener(async ({ name, args: [r, n] }) => {
  if (name === 'setSettingsToGlobal') {
    window.postMessage({source:"CapMonsterPopup",type:"setSettingsToGlobalEvent",payload:r},"*");
  } else if (name === 'dispatchEventToPage') {
    const detail = { dispatchEvent: r, dispathParams: n };
    window.dispatchEvent(new CustomEvent("dispatchEventToPageEvent", { detail }));
  } else if (name === 'config') {
    document.documentElement.dataset.config = JSON.stringify(r);
  }
});
"""

# The same message with its fields in another order: what a new minifier run could do.
_POSTED = 'source:"CapMonsterPopup",type:"setSettingsToGlobalEvent",payload:r'
_POSTED_REWORDED = 'type:"setSettingsToGlobalEvent",source:"CapMonsterPopup",payload:r'

# Where the stand-in sends its solves, as the real one does to the vendor.
VENDOR_API = f"http://127.0.0.1:{FLASK_PORT}/captcha/vendor"

_OTHER_SCRIPTS = ("hcaptcha.js", "recaptcha.js", "blsInterceptor.js")

_EVERY_PAGE = ["http://*/*", "https://*/*"]


def standin_files(
    version: str = VERSION,
    *,
    reworded: bool = False,
    new_leak: bool = False,
    new_orders: bool = False,
    planted: str = "",
) -> dict[str, str]:
    """The unpatched extension, as its file names and their text."""
    background = _BACKGROUND_JS.replace("VENDOR", json.dumps(VENDOR_API))
    background = background.replace("PLANTED", json.dumps(planted))
    handler = _PAGE_SCRIPT_HANDLER_JS
    if reworded:
        assert _POSTED in handler
        handler = handler.replace(_POSTED, _POSTED_REWORDED)
    manifest = {
        "manifest_version": 2,
        "name": "CapMonster Stand-In",
        "version": version,
        "browser_specific_settings": {"gecko": {"id": STANDIN_ID}},
        "permissions": ["storage", "tabs", *_EVERY_PAGE],
        "background": {"scripts": ["background.js"]},
        "content_scripts": [
            {"matches": _EVERY_PAGE, "js": ["pageScriptHandler.js"], "run_at": "document_start"},
            *(
                {"matches": _EVERY_PAGE, "js": [script], "run_at": "document_end"}
                for script in ("content.js", *_OTHER_SCRIPTS)
            ),
        ],
        "web_accessible_resources": ["defaultSettings.json", "pageScript.js"],
    }
    return {
        "manifest.json": json.dumps(manifest),
        "defaultSettings.json": json.dumps({"clientKey": "vendor-demo-key", "captchaList": []}),
        "content.js": _SETTINGS_SERVICE_JS + _CONTENT_JS + (_NEW_ORDERS_JS if new_orders else ""),
        **dict.fromkeys(_OTHER_SCRIPTS, _SETTINGS_SERVICE_JS),
        "hcaptcha.js": _SETTINGS_SERVICE_JS + _HCAPTCHA_JS,
        "background.js": background.replace("NEW_LEAK", _NEW_LEAK if new_leak else ""),
        "pageScriptHandler.js": handler,
        "pageScript.js": "/* runs in the page */",
    }


def install_standin(config: ServerConfig, files: dict[str, str]) -> None:
    """Install ``files`` as the version AMO currently publishes, through the real refresh."""

    def download(_url: str, dest: Path) -> None:
        with zipfile.ZipFile(dest, "w") as archive:
            for name, text in files.items():
                archive.writestr(name, text)

    version = json.loads(files["manifest.json"])["version"]
    refresh_cache(config, query=lambda _url: (version, "local"), download=download)
