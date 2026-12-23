# 🛡️ Why sites stop blocking the browser

This page explains what actually happens, so you can predict when it will work and
when it will not. If you want the short version: the browser is patched at the C++
level rather than at the JavaScript level, which is why the usual detection checks
come back clean.

## ❌ What normal automation gets wrong

A page can tell it is being automated in 3 broad ways.

**The automation flag.** Chrome and Firefox both expose `navigator.webdriver` when
driven by a test framework. Stealth plugins delete or redefine it from JavaScript, but
the redefinition is itself detectable: a property that should be a native getter comes
back as a plain value, `Function.prototype.toString` no longer returns `[native code]`,
and the same check run inside a Web Worker sees the original value because the patch
only ran in the main world.

**The injected agent.** Playwright and Puppeteer inject a script into every page to do
their work. That script lives in the same JavaScript environment as the site, so the
site can see it.

**Fingerprint incoherence.** A headless browser tends to report a screen the size of
its viewport, no fonts, a software WebGL renderer, a timezone that does not match its
IP, and a user agent that contradicts its own `navigator.platform`. Any single one of
those is a signal. Together they are conclusive.

## ✅ What Camoufox does instead

[Camoufox](https://camoufox.com) is a Firefox fork, driven over a patched Juggler
protocol (Firefox's own automation protocol, not CDP).

**The automation agent is sandboxed.** Camoufox patches Juggler so the automation code
gets its own isolated copy of the page. From the Camoufox documentation: "websites can
no longer see any JavaScript that Playwright would typically inject". The real page is
untouched, and input events go through Firefox's original user input handlers rather
than through synthetic JavaScript events.

**The fingerprint is set below JavaScript.** Values are injected through a config that
is, again quoting the documentation, "intercepted at the C++ implementation level,
making the changes undetectable through JavaScript inspection". So
`Object.getOwnPropertyDescriptor` returns what it should, `toString` returns
`[native code]`, and a check run inside a worker agrees with the same check run in the
main window. There is nothing to catch, because nothing was redefined at runtime.

**The fingerprint is coherent by construction.** Camoufox generates a complete,
internally consistent profile rather than patching individual values: navigator and
hardware properties, screen and window geometry, WebGL vendor and renderer with
matching shader precision, canvas output (jittered at the rasterizer level, not with
JavaScript noise), AudioContext characteristics, an OS-appropriate font set with
randomised letter spacing, timezone and locale, WebRTC candidate IPs, speech voices,
battery, and HTTP headers that match the declared navigator.

That coherence is the part that matters. Spoofing a Windows user agent while shipping
Linux fonts and a Mesa WebGL renderer is worse than not spoofing anything.

## 🚫 What it does not do

Being honest here saves you hours of debugging the wrong thing.

**It does not solve CAPTCHAs on its own.** Off by default, no CAPTCHA solving is
attempted: if a site presents a challenge that requires human input, you solve it by
hand in the visible window, which with a persistent profile you do once. Optionally,
setting `CAMOUFOX_CAPMONSTER_KEY` (a paid CapMonster Cloud key) loads the CapMonster
extension, which auto-solves reCAPTCHA, hCaptcha and Turnstile in the background;
`navigate(captcha_solver=false)` opts a profile out. It is best-effort and needs the key.
A browser whose result says `captcha solver off: <reason>` runs without it: no version of the
extension at hand was safe to give the key to.

**It does not fix your IP.** Bot detection weighs IP reputation heavily, and a
datacenter IP is a strong signal regardless of how good the fingerprint is. Camoufox is
designed to be used with residential proxies. If a site blocks you from a cloud VM,
try the same site from your laptop before blaming the fingerprint.

**It does not defeat behavioural analysis.** Detection systems also watch how you move,
type and scroll. From the Camoufox README: "Anti-bot systems also run client-side
scripts to monitor your behavior. This isn't perfect. It may still be detected." A
humanised cursor exists (see `CAMOUFOX_HUMANIZE` in
[configuration.md](configuration.md)) but the pinned 159 build ignores it, and it is off by default
because it can wedge the browser with no timeout and no recovery. The mechanism, and why
the upstream fixes do not cover it, are in [decisions.md](decisions.md).

**It does not change the TLS handshake.** Firefox's TLS stack is used unmodified, so
JA3 and similar transport-level fingerprints identify it as Firefox. That is fine
because it identifies it as a *real* Firefox, but it means you cannot pretend to be
Chrome at the network level.

**It cannot impersonate Chrome.** SpiderMonkey and V8 differ in ways that JavaScript
can observe, so a Chromium fingerprint is not something Camoufox tries to fake. A site
that hard requires Chrome will not work here.

**It does not protect your account.** Sites also score behaviour at the account level:
volume, timing, and what you actually do. Passing the browser check is not permission
to hammer an API through the UI.

## 🫥 What this layer adds to the page: nothing

Camoufox does the hard part, patching Firefox so nothing observable is injected. A server
sitting on top of it can undo all of that in 1 line, so this one holds a contract:

- No element carries an automation attribute, at any point. Element identity is a plain
  object in the tab's own heap, held from the Python side through a single handle. Its
  remote type is a plain object and never a DOM node, which is what keeps the driver's
  injected script out of the page.
- A `MutationObserver` watching `documentElement` for attributes, child lists and subtree
  changes records nothing attributable to us.
- No automation event is dispatched on any element, on any path.
- No listener is added to `window`, no `MutationObserver` is constructed, and
  `Object.getOwnPropertyNames(window)` and `getOwnPropertySymbols(window)` gain nothing.
- Built-ins are captured when our code first runs and called through saved references, so
  a page that replaces `Map`, `Event`, `DataTransfer`, `getSelection` or an iterator after
  that point counts nothing.

This is checked by `tests/test_no_markers.py` on every path that consumes a uid, in a session
launched with no extension at all. That matters: Camoufox ships uBlock Origin in every
browser it starts, and uBO writes a `<script>` into `<head>` then removes it. Counted without
the exclusion, those 3 records read as ours, which is precisely how a release run failed.
`CAMOUFOX_BUNDLED_ADDONS=false` is what removes it, and every mutation the probes record
names its target, because a bare count cannot tell our leak from the browser's own work.

The test carries 2 controls, so nothing here can pass because an instrument is broken. One
deliberately triggers each of the 4 signals and proves the probes see them. The other proves
the extension reading really finds uBlock Origin when it is left in place, since a reading
that always came back empty would certify every browser as clean.

### The limits, stated rather than glossed over

**A page no longer sees our own scripts. It does see yours.** From the 159 build the
browser evaluates what the driver sends in a world of its own, a sandbox over the page's
window that reads the DOM through the engine's own wrappers. Everything this server runs
for itself lives there: the element store, the snapshot walk, the focus check of a vault
fill. A page that replaced a built-in or a DOM accessor is not called by any of it, whether
it did so before or after our first script: measured with a page that replaces
`Document.prototype.activeElement` to throw before a vault fill starts, the trap is never
sprung (`tests/test_credentials_hostile.py`).

A script you pass to `evaluate` or `wait_for` is the opposite case, on purpose. It is about
the page's own state (`window.appState`, a readiness flag), which only the page's world
holds, so that is where it runs, as it always did. The page can observe it like any script
of its own: a hooked `eval` reads its text, a patched prototype counts its calls. What you
run there is yours to keep quiet.

Up to the 152 build there was only 1 world. Our JavaScript executed in the page's own
realm, a page hooking `window.eval` read our source verbatim, and the boot-time capture
defeated patches installed after us, not before us. A pinned 152 build still behaves that
way, which is why the capture stays and why no file in that source names this project. It
is not otherwise the browser it was: under camoufox 0.5.9 it launches without uBlock
Origin, because that build has no `addons/UBO` folder and 0.5.9 reads the addon from
there (the start logs a warning naming it).

**Logging a DOM node to the console materialises the driver's injected script.** If page
code runs `console.log(document.body)`, the driver builds a handle for the console
argument in order to preview it, and that handle instantiates its injected script. On the
159 build the script lives in the driver's isolated world, so a page hooking
`addEventListener` or `MutationObserver` no longer sees it being installed, which it did up
to the 152 build. 1 trace still reaches the page: when the root element is replaced, the
script dispatches `__playwright_global_listeners_check__` on `window`, and a page listening
for that name receives it. So a page can still tell in 3 lines: log a node, swap the root,
listen. This is a property of the driver, not of this server, and it happens whether or not
anything subscribes to console messages. We could only avoid it by dropping console capture
entirely, which would remove a capability with 302 real calls behind it. Both halves are
pinned by a test, so that a release closing the hole, or reopening the old one, does not go
unnoticed.

**A screenshot materialises it too.** Before it captures, the driver reads the viewport
size, the scroll offset or the full page's size through its injected script, in its own
utility world, so the first screenshot of a document builds the script even on a page that
logs nothing, and from then on a root swap delivers the same branded event. Every capture
the driver offers makes 1 of those reads, and none can be turned off through its API, so
the only way out would be to give up screenshots. Measured on 159.0-beta.43 and
pinned by `tests/test_driver_footprint.py`; every other page path is shown not to build
the script by `tests/test_no_markers.py`, which swaps the root after driving them all.

**File uploads produce untrusted events.** Attaching a file without marking the target is
only possible through a synthetic `DataTransfer`, so the resulting `input` and `change`
events carry `isTrusted: false`. Every native path needs an element handle, which is the
thing we refuse to create. A site gating uploads on `event.isTrusted` will reject us. This
is the one realism regression in the design, it affects `upload_file` alone, and reversing
it is a single call if that trade ever stops being worth it.

## 🎯 What this means in practice

**Prefer a visible window over headless.** Headless modes carry additional tells even
in Camoufox. On Linux, `CAMOUFOX_HEADLESS=virtual` runs the browser inside an Xvfb
display: invisible to you, but a real windowed browser as far as the page is concerned.
That is the best combination of the 2 and it is what the E2E suite runs. On Windows
and macOS, where Xvfb does not exist, `true` is the fallback.

**Sign in by hand, once.** The most reliable pattern is a visible window, a human
sign-in including any 2FA, then a persistent profile for everything after, opened with
`retention_days=-1` so it is never deleted (an unused profile otherwise goes after 2
days). See [profiles.md](profiles.md). This also means the agent never handles your credentials.

**Use a residential proxy for hostile targets.** `CAMOUFOX_PROXY` takes a full proxy
URL and turns on GeoIP, so timezone, locale and geolocation are derived from the proxy
exit IP instead of contradicting it.

## 🔎 Checking it yourself

Point the browser at a fingerprint test page and read the result, rather than trusting
this document:

- [CreepJS](https://abrahamjuliot.github.io/creepjs/), the most thorough of the 3
- [BrowserLeaks](https://browserleaks.com/)
- [BrowserScan](https://www.browserscan.net/)

```
navigate(profile="fingerprint-test", url="https://abrahamjuliot.github.io/creepjs/")
screenshot(profile="fingerprint-test", full_page=true)
```

## 🩹 When a site still blocks you

Work through it in this order, because the cheapest checks eliminate the most cases:

1. Open the same site in a normal browser, on the same machine and the same
   connection. If it also fails there, the problem is your IP, not the browser.
2. Switch from `headless=true` to a visible or `virtual` window.
3. Sign in by hand in the visible window, opened with `retention_days=-1`, then let the
   agent reuse the profile.
4. Try a residential proxy.
5. Check whether the site is one of those that genuinely require Chrome.

If none of that works, open a [blocked site
report](https://github.com/agelyhq/mcp-camoufox/issues/new?template=blocked_site.yml).
The template asks for the things needed to tell a fingerprint problem apart from an IP
problem. Fingerprint gaps get reported upstream to Camoufox, where they belong.

## 🙏 Credit where it is due

None of this is our work. Camoufox is built and maintained by
[daijro](https://github.com/daijro), on top of Firefox, with fingerprint data from
[BrowserForge](https://github.com/daijro/browserforge) and a humanised cursor ported
from [HumanCursor](https://github.com/riflosnake/HumanCursor). This project is a thin
MCP server on top. If the anti-detection is what you are here for, the thanks go
upstream.
