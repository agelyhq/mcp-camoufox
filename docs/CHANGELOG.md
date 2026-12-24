# 📝 Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[semantic versioning](https://semver.org/spec/v2.0.0.html).

## [0.9.1] - 2026-12-24

**Security release. If you ran 0.9.0 with `CAMOUFOX_CAPMONSTER_KEY` set, upgrade, restart every
running server, then replace the key in your CapMonster account.**

### Security

- **0.9.0 exposed the CapMonster client key to the pages visited.** The CapMonster extension, as
  shipped by its vendor and loaded by 0.9.0, does not keep its settings from web pages, so a
  malicious page could obtain the key. Without a key, with `captcha_solver=false`, or on a
  release before 0.9.0, nothing was exposed.

  The key now reaches the extension's background script alone, and is sent to CapMonster's own
  addresses alone. Profiles used with 0.9.0 are safe again and need not be deleted.
- **The key no longer stays on disk after a crash.** A server that was killed left its temporary
  `camoufox-addons-*` folder behind, the key in it, readable by your user account only. The next
  server to start now deletes such folders. It does not recognise those of 0.9.0: once every
  0.9.0 server is stopped, delete the `camoufox-addons-*` folders of your system's temporary
  directory.

### Changed

- **A CapMonster version is given the key only once proven safe.** The extension still updates
  itself from addons.mozilla.org, so each version is first patched, then checked with a made-up
  key in a throwaway headless browser with no network. A version that fails is refused and the
  last safe one stays in use. This adds 5 to 10 s to the first launch after an update, more on a
  loaded machine.
- **A browser with no captcha solver says so.** With no safe version at hand the browser
  starts without the extension, and `navigate` (at launch) and `list_sessions` add
  `(captcha solver off: <reason>)`. Before, the only trace was a line in the server log.
- Bundles cached by 0.9.0 are never loaded: the extension is downloaded again and they are
  deleted. The cache is now `<data_dir>/addons/capmonster/patched-<revision>/`.

### Fixed

- `close_page` on the last tab left a session nothing could use: the browser drops its window
  with that tab and refuses to open another, so `new_page` and `navigate` failed until
  `close_session`. A blank tab now replaces it, and the result names its index.
- Ctrl-C at the `mcp-camoufox bitwarden unlock` prompt was swallowed and the prompt stayed. It
  now ends the command in 1 line, the vault left locked.
- **A character typed twice by a stalled machine is noticed and typed again.** Since 0.8.0, whose
  browser repeats a key that stays down 500 ms, a machine that suspended the browser driver
  between the press of a key and its release could leave a field with 1 character too many, and
  the tool still answered `Filled` or `ok`. 0.8.0 listed this as a limit; it was then seen in a
  full test run, on a password field. A press that takes that long is now followed by a look at
  the field. `fill`, `fill_form` and `fill_credential` clear and type again, 3 attempts in all,
  then say so: a note for the first 2, `refused: a key may have been typed twice; the field may
  hold a wrong value` for the vault. `fill(clear_first=false)` and a value holding a line break,
  which the page may have sent already, are not typed again: they only get the note.
  `press_key` is not covered. No value was ever shown by this defect.
- `CAMOUFOX_PROXY` with an IPv6 address, `http://[::1]:3128`, started a server on which no page
  could load: the browser looks the bracketed address up as a name. It is now refused at
  startup. A host name that resolves to the address works.
- The daemon's Unix socket could stay writable by every local user (`0o666`) for the daemon's
  life: it was tightened once, sometimes just before the HTTP server set its own mode. The mode
  is now held for 10 s. Its directory was and is `0o700`, so no other user could reach it.

### Known issue

- `CAMOUFOX_HUMANIZE` has no effect on the pinned 159.0-beta.43 build
  ([decisions.md](decisions.md#humanized-cursor-off-by-default)).

## [0.9.0] - 2026-12-17

**Optional CapMonster captcha solving, off by default.** Setting `CAMOUFOX_CAPMONSTER_KEY`
to a CapMonster Cloud client key loads the CapMonster browser extension, which auto-solves
reCAPTCHA, hCaptcha and Turnstile in the background. Unset or blank, the feature is entirely
off: no addon is fetched, no instruction block is advertised to agents, nothing changes. The
addon is enabled by default for every session once the key is set; `navigate` gains a
`captcha_solver` session-creation option (default `true`, first launch only, reported in the
"options ignored" note on an already-active profile) to opt one profile out.

The extension is downloaded from addons.mozilla.org (the `capmonster-cloud` slug) and cached
at runtime under `<data_dir>/addons/capmonster/`, never bundled in the wheel. Its version is
checked against AMO at most once per 24h (a `.capmonster_check` stamp, like the browser
updater's), and a new version is re-downloaded, re-patched and swapped in. The whole fetch is
silent, in-process on a worker thread (no child process, no stdout/stderr swap) and fail-open:
any failure logs a warning and the browser launches without the addon. The Firefox build of
the extension strips Turnstile from its captcha list at read time, so the unpacked bundle is
patched (the `.filter((e=>"Turnstile"!==e))` call removed from `content.js` and
`background.js`) on every refresh; if an upstream minifier change moves that snippet the patch
warns and continues, and every other captcha type still solves.

The client key never reaches the shared cache, a log or telemetry: the cache is kept keyless
(the vendor demo key shipped in the bundle is blanked on install), the key is written only
into a per-launch copy of the extension under the session's temp dir and removed with it at
close, and `_server.jsonl` records a `"captcha": true` flag rather than the key. To restore or
remove this capability: the env var is read in `config.py:from_env`, the option flows through
`session_defaults.py` / `sessions/init_options.py` / `tools/navigate.py`, the download/patch/
inject pipeline is `config_capmonster.py` plus `sessions/capmonster_{settings,cache,refresh,
addon}.py`, wired at `sessions/session.py:Session.create` and in `bootstrap.py` (lifespan task,
opt-in instructions, start flag).

**Auto-update trade-off, recorded on purpose.** The 24h refresh pulls whatever version AMO
publishes as current and installs it without a human re-audit of the new bundle's code. This
is deliberate (the alternative is pinning a version that silently stops solving as sites
evolve), but it means a future CapMonster release could ship behaviour this project has not
reviewed. Pin or disable by not setting the key if that matters for an engagement.

## [0.8.0] - 2026-12-08

**The default browser moves from Firefox 152 to Firefox 159, and a profile only moves
forward.** Firefox upgrades a profile's data the first time a newer build opens it, and the
older build then refuses to start on it: "This profile was last used with a newer version
of this application. Please create a new profile." (measured: 152.0.4-beta.28 on a profile
159.0-beta.43 had opened). So a profile this release has launched cannot go back to an
earlier release of this server, nor to `CAMOUFOX_BROWSER_VERSION=152.0.4-beta.28`: its
logins stay with the new browser. Upgrade every server sharing a data dir together, since
one left on the old release can no longer open what an upgraded one launched.

**The first start after the upgrade downloads browser 159, about 1.3 GB, and no longer
waits for it.** A server whose pinned build is absent while an older one is installed (152,
from the previous release) starts on that build, logs a warning naming both, and fetches
159 in the background, retried at every start until it lands whatever the 24h throttle
says; sessions launched once it has landed use it. Before, that download ran before the
MCP `initialize` was answered, so a client's startup timeout killed it and the next start
began again from 0, and a failed download refused the start with a working 152 on disk. A
machine with no older build still blocks on the download, as on any first install.

**Pinning `CAMOUFOX_BROWSER_VERSION=152.0.4-beta.28` now loses uBlock Origin.** camoufox
0.5.9 reads the addon from `<build>/addons/UBO`, and the 152 build has no such folder:
0.5.4 read it from a folder every build shared. The browser launches without it, and the
start logs a warning naming the missing folder. On that pin `block_trackers=false` is also
still written into the profile's `prefs.js`, for good, as before.

### Changed

- **The default Camoufox build is `159.0-beta.43`** (was `152.0.4-beta.28`), driven by the
  `camoufox` launcher 0.5.9 (was 0.5.4), Playwright unchanged at 1.60 (#36).
  `pyproject.toml` now requires `camoufox[geoip]>=0.5.9,<0.6`: the floor moved with the pin
  because the launcher decides more than the launch. 0.5.9 reads the bundled uBlock Origin
  from the build's own `addons/UBO` and hands `firefox_user_prefs` to the build's
  `camoufox.cfg`, and 0.5.4 did neither. `camoufox` 0.5.9 declares `playwright<1.63`; the
  bound here stays `<1.61`, the only version the pinned build was validated on. Upstream
  pairs 0.5.9 with official 158.0.1-beta.41: 159.0-beta.43 is pinned past that pairing on
  purpose, validated by this suite, so the launcher's warning that a build "selected
  explicitly ... may not be compatible" is expected (silenced during the launch), and its
  advice, `camoufox set --release`, must not be followed.
- **Every launch names its build, and `latest` means the newest build published.** camoufox
  0.5.9 launches, and downloads if missing, the build its release is stamped with
  (`browser-pin.json`: 158.0.1-beta.41) whenever no build is named, whatever is active,
  and its updater fetches only that one. Left to it, `CAMOUFOX_BROWSER_VERSION=latest`
  would have meant a build older than this server's default, and a profile 159 had opened
  would then have refused every launch. The launch now always passes the build:
  the pin, the older build standing in for it while it downloads, or under `latest` the
  newest installed build. The fetch child resolves `latest` itself, to the newest build
  offered for the platform, and installs it by name. Nothing is written into camoufox's
  own config but the active build, as before.
- **Cross-site iframes get partitioned storage by default.** Browser 152's `camoufox.cfg`
  set `network.cookie.cookieBehavior` to 4; browser 159's sets nothing, so it is Firefox's
  own 5, dynamic first-party isolation: a cross-site iframe (an embedded login, payment or
  comment widget) gets cookies and `localStorage` partitioned under the top-level site,
  and `document.hasStorageAccess()` resolves false there. It is a default-branch value, so
  it applies to every profile, existing ones included. `block_trackers=false` brings
  unpartitioned cookies back for 1 session, and also removes uBlock Origin and Firefox's
  tracking protection for it. Pinned by the control arm of `tests/test_block_trackers.py`.
- **`evaluate` and `wait_for` still read the page's own JavaScript, by a new route.**
  Browser 159 evaluates what the driver sends in a world of its own, a sandbox over the
  page's window: there a global the page defined reads `undefined` without an error, a
  top-level `const` is a ReferenceError, and `wait_for`'s own example
  (`window.__appReady === true`) never turns true. Everything this server runs for itself
  stays in that world, where the page cannot reach it. A caller's script is sent to the
  page's world instead, so what a caller gets is what it got on browser 152:
  - `evaluate` without uids and both `wait_for` expressions go through Camoufox's `mw:`
    prefix, which every launch now enables (`main_world_eval`, nothing evaluated in the
    page until a script asks). The prefix is not sent bare: on a page that replaced
    `Promise.prototype.then`, as zone.js does on every Angular site, it returned an async
    script's serialized wrapper instead of its value and a rejection as no error
    (measured). `sessions/page_world.py` awaits the value itself.
  - `evaluate` with uids compiles the caller's function with the page's own `Function`,
    through the Xray waiver, so the 2 forms share `window`. A result holding a DOM node,
    the document or the window is still refused with the path to it. That `Function` is
    read at that call only, never when the element store boots: a page accessor on
    `window.Function` sees no snapshot, read or action of ours, and one that throws breaks
    `evaluate` with uids alone (`tests/test_page_function_trap.py`).
  - A page's Content-Security-Policy binds neither route: measured under
    `script-src 'nonce-...'` without `'unsafe-eval'`, with the page itself refused both
    `eval` and `Function`.

  What a page sees of this server shrank: a built-in or a DOM accessor it replaced is no
  longer called by the snapshot walk, the element reads or the focus check of a vault
  fill, whether it replaced it before or after our first script. What it sees of a
  caller's script is unchanged, since that script runs in the page. In the code,
  `Page.evaluate` is now for this server's own scripts only; a caller's goes through
  `Page.evaluate_in_page` or `evaluate_with_uids(..., in_page_world=True)`.
- **A key the page is slow to handle is typed once.** Browser 159 repeats a key that stays
  down, as an operating system does: 500 ms after the press, then about every 30 ms, until
  the release. The driver's own press sends the release only once the page has handled the
  press, so a keydown the page took longer than that over, a slow handler or a busy
  machine, arrived twice. Measured with a handler busy for 700 ms: `fill` typed `ab` as
  `aabb`, and a vault fill into a one-time-code widget typed its first digit again into the
  next box, past the check that binds each key to its field. `fill`, `fill_form`,
  `press_key` and `fill_credential` now send each key's release together with its press
  (`dom/keys.py`): the browser forgets the held key the moment the release arrives and
  still delivers the 2 in order, so the page sees 1 keydown and 1 keyup.
  `tests/test_key_repeat.py` pins it on a page that keeps every key 700 ms and reads the
  source to keep `keyboard.press` and `keyboard.type` out;
  `tests/test_credentials_hostile.py` pins the widget. The 2 halves are still 2 driver
  calls, so a stall of more than 500 ms between them still lets the browser repeat a key.
  Observed once, on a machine with its swap nearly full and a load average above 60: 1
  character of a vault fill came out 5 times in the same field.
- **uBlock Origin's hold on a tab's requests now catches a session's first calls.** While
  it loads its filter lists, at every launch, the bundled extension suspends every request
  of every tab, and the browser installs it without waiting for it. That is true of both
  browsers; on 159 it begins soon enough after the launch to catch what follows a
  session's first `navigate`, which browser 152 let through: the tests that click a link
  right after a first `navigate` passed on 152, failed on each run on 159 with the
  extension, and pass without it. A `navigate` still loading when the hold begins absorbs
  the wait; a page that had already finished loading is caught afterwards, and for the
  length of the hold a click that navigates returns without its `[page]` line (and
  `observe` describes the page it left), a fetch shows in no listing, and another
  `navigate` waits or runs out of its 30 s. Held requests are released, never dropped.
  Measured with a bare driver, no code of ours, and a tab fetching every 100 ms, on a
  16-core machine under a load average of 57 to 74: on 159 the hold began 1 to 17 s after
  the launch returned and lasted 24 and 33 s on a new profile, 10 and 12 s on a relaunched
  one; on 152 it began 7 and 79 s after and lasted 19 and 31 s; nothing was held without
  the extension, and an idle machine was not measured. Nothing in the client says when the
  hold ends: the driver announces a request only once extensions have released it.
  `block_trackers=false` for 1 session, or `CAMOUFOX_BUNDLED_ADDONS=false` for the server,
  removes the extension and the hold.
- **`block_trackers=false` lasts for the session, no longer for the profile's life.** Browser
  159 applies the 7 preferences at startup onto Firefox's default branch (`CAMOU_PREFS_<n>`,
  read by its own `camoufox.cfg`), where browser 152 received them over Juggler onto the user
  branch and wrote them into `prefs.js`. Measured on 159.0-beta.43: `prefs.js` names none of
  them after a clean shutdown, and 1 profile launched with the flag then without lets a
  cross-site cookie into its site's own jar the first time and partitions it again the
  second. A profile browser 152 already launched this way keeps those values in its
  `prefs.js` until it is launched on 159 with `block_trackers=false`: that single launch
  clears every one of them (measured), because 159 then sets the same values as defaults
  first and Firefox drops a user value equal to the default; every later launch is
  per-session. The uBlock Origin exclusion is unchanged,
  still per launch; Camoufox now reads that addon from `<build>/addons/UBO`. `navigate`'s
  `block_trackers` description says "for this session" where it said "for this profile, for
  good"; `tests/payload_baseline.json` re-measured (-10 payload chars).
- **The driver's injected script no longer shows in the page's realm, and still leaves 1
  event there** (#22). When a page logs a DOM node, the driver builds its injected script,
  as before. On browser 152 a page hooking `addEventListener` and `MutationObserver` read
  the whole of it; on 159 the same hooks, installed by the page before anything else,
  count nothing. What remains: once the script exists, replacing the root element makes it
  dispatch `__playwright_global_listeners_check__` on the real `window`, exactly once, and
  a listener of the page's receives it; the same swap before the node is logged delivers
  nothing. `tests/test_driver_footprint.py` pins both halves from a page that tallies its
  own realm, and the refusal to subscribe to `filechooser` stands for the same event. A
  screenshot builds the same script, on a page that logs nothing: the driver reads the
  viewport size and the scroll offset through it, in its utility world, and no viewport is
  emulated to skip that read. After any screenshot a root swap gets the event (measured,
  pinned in the same file). `tests/test_no_markers.py` now reads that event too, after
  every other page path, because on 159 the page's hooks it watched cannot see the
  script; `tests/test_driver_footprint.py` refuses the driver calls that build an element
  handle by name, anywhere under `src/`.
- **The suite's boundary probes moved to the element store's world.**
  `tests/test_observability_boundary.py` installed its hooks through `evaluate`, which on
  159 runs in the page's world, where the store never resolves a name: its zero counts
  were 0 by construction. The hooks now go beside the store
  (`evaluate_in_driver_world`), and each test ends on a control that fires its counter.
- The suite launches its browsers without any extension unless a test asks for one
  (`tests/helpers.py:isolate_camoufox_env`): neither the bundled uBlock Origin nor the
  cookie banner blocker of `CAMOUFOX_ADDON_URLS`. `CAMOUFOX_BUNDLED_ADDONS=true make test`
  runs everything with the first, an ambient `CAMOUFOX_ADDON_URLS` with what it names.
  With the hold above, a suite that launches a browser per test and asserts on its second
  request was timing uBlock Origin: under the load measured, a second `navigate` ran out
  of its 30 s and a fetch out of a 15 s poll. The cookie extension acts on a page in its
  own time too: 2 `get_html` reads of 1 static page, after `navigate` returned, differed
  by the class it adds to `<html>`. It was also downloaded into each test's data dir, by
  a suite meant to run offline. `tests/test_block_trackers.py` and the control arm of
  `tests/test_no_markers.py` ask for uBlock Origin by name.
- **The tests of an action that navigates no longer have to win a race** (#37). On a
  busy machine 5 of 160 runs of 1 observed click returned the page being left, and in
  each of the 6 such results that were timed the request for the new page arrived after
  the result was built, from 1 ms to 2 s after: the documented deferral, which 5 tests
  asserted as a defect. They now repeat the action until the browser announces its
  navigation in time, fail on a run of lost attempts no waiting product was measured
  near, and hold every attempt to a result that never describes 1 page while naming
  another. Each order of events is a fixture in `tests/test_observation_interleavings.py`,
  whose scripted tab hands control back to the event loop only where the driver does.
  `docs/decisions.md`, "No wait for a navigation the browser has not announced", records
  the measurements and why the window stays where it is, and `docs/tools.md` states the
  limit under `observe`.

### Fixed

- **An observed action could read through a second navigation it already knew about.**
  When an action's navigation committed after the 1.5 s the `[page]` line waits, an
  `observe` block waited for that commit, then for the new document to get ready. A
  document request the new page made in that time, a redirect from its head, was folded
  into the position the read is compared with: nothing waited for its commit, and the
  result described a page about to be left. A request announced while the new document
  gets ready is now waited for like the first one. This is not what issue #37 met: on a
  loaded page nothing can be announced between the evidence window and the read.
- **An observed action could name the page it led to twice.** The `[page]` line was
  compared whole with the observation's own header, so a title read that ran out of its
  3 s added a second line for the same page, under `(title unavailable: the page did not
  answer)`. A result that already names the page gets no second line, and its title is
  no longer read at all.

## [0.7.0] - 2026-12-06

**Upgrading deletes unused profiles.** Every profile already on disk, signed-in ones
included, gets the new 2-day default: once unused for 2 days after the upgrade, it is
deleted. To keep one, call `navigate(profile=<name>, url=..., retention_days=-1)` within
that window; to keep the old never-delete behaviour for every profile, set
`CAMOUFOX_PROFILE_RETENTION_DAYS=-1` (it also protects profiles stamped before you set
it). Restart every server sharing the data dir, so each one stamps the profiles it uses.

### Added

- **Unused profile directories are deleted after a retention period** (#34). Counted from
  the profile's last use, never its creation: `0` deletes it as soon as its browser
  closes (`close_session`, idle close, shutdown, or the next sweep if the process died),
  `N` once unused for more than `N` days, `-1` never. `CAMOUFOX_PROFILE_RETENTION_DAYS`
  sets the server default (`2`; blank means unset; a whole number from `-1` up, anything
  else refused at startup). `navigate` takes `retention_days` (`null`/omitted keeps the
  stored value; a strict integer, so `true` or `"2"` is refused by the schema and `-2` by
  the tool, before any side effect): profile metadata, not a creation option, so it is
  stored whenever passed, on an open profile too, never listed as "options ignored", and
  kept across restarts in `<data_dir>/profile_meta/<name>.json` (`retention_days`, null
  meaning the server default; `default_days`, the default of the process that wrote it;
  and `last_used`, wall-clock seconds stamped at launch, at close and by each sweep of an
  open profile; written atomically and fsynced, by the lock holder only). A profile that
  never chose is held to the most conservative of `default_days` and the sweeping
  process's default, so servers sharing a data dir never delete what one of them keeps.
  The last use is the latest of that stamp, the last stamp this process attempted (so a
  write failing on a full disk never ages a profile just used) and the mtime of
  `logs/<name>.jsonl` (so a pre-retention server still using the profile counts).
  Unreadable or invalid metadata keeps its profile and is never rewritten, except by an
  explicit `retention_days`. A profile already on disk without metadata is stamped by the
  first sweep that sees it, so the earliest deletion after the upgrade is 2 days later. A
  sweeper task, a sibling of the idle reaper started by the server lifespan (so in daemon
  mode only the daemon sweeps), runs at start and hourly; it takes a profile's file lock
  only when the profile looks due or unstamped, so it never refuses another process's
  launch of a kept profile. A deletion holds the profile's launch lock and file lock,
  skips a profile open in this process or locked by another, refuses symlinks and invalid
  names, renames the directory into `<data_dir>/profiles/.trash/` (the profiles' own
  filesystem, a name no profile can take) and then removes it off the event loop under a
  30 s bound; the `.lock` file is never deleted; a failure is logged and retried at the
  next sweep, never raised into a tool call. `close_session`
  replies `profile data deleted: retention 0` when it deleted the profile, and says the
  data is still on disk, retried at the next sweep, when that deletion failed; the first
  call after an idle close that deleted one says the profile was deleted and relaunched
  fresh, signed out; that relaunch keeps the retention the profile had chosen. Each
  deletion writes a `profile_deleted` record to `_server.jsonl` with `profile`, `reason`
  (`retention_0` or `expired`) and `unused_days`. `SERVER_INSTRUCTIONS` now names the
  retention and `retention_days=-1` instead of promising the profile stays on disk;
  `tests/payload_baseline.json` re-measured (+223 payload chars, +122 instruction chars).
- `sessions/errors.py:ProfileClosedError`, raised when a profile closes under a
  `navigate` that was about to store its retention.

### Changed

- `bootstrap.py`'s `start_idle_reaper` and `stop_idle_reaper` moved to the new
  `background.py`, as `start_idle_reaper` and `stop_task`, next to
  `start_profile_sweeper`.
- `SessionManager.close_session` returns whether it deleted the profile, and
  `take_idle_close` returns an `IdleCloseNote` (`idle_s`, `profile_deleted`) instead of a
  float.

### Fixed

- `docs/telemetry.md` said `session_closed` lands in `_server.jsonl`; it is written to the
  profile's own log.

## [0.6.0] - 2026-12-03

### Added

- **Idle profiles are closed.** A profile unused for `CAMOUFOX_SESSION_IDLE_TTL` seconds
  (default 1800; `0` turns it off; blank means unset; anything else is refused at startup)
  has its browser closed with telemetry reason `idle`, in stdio and daemon mode alike: the
  reaper task is started by the server lifespan and checks every quarter TTL (between
  0.5 and 15 s). Activity is stamped per profile on entry and exit of every tool call,
  with an in-flight count, so a profile with a call in flight is never closed. A detected
  suspend counts every profile as used at the wake. The close runs under the profile's
  launch lock, so a call arriving mid-close waits and relaunches instead of being refused
  as `ProfileInUseError`. The profile directory is never touched; tabs are not persisted.
  The relaunch reuses the creation options the closed browser had (fingerprint OS,
  locale, window, headless mode, blocking), whichever tool triggers it; options a
  `navigate` names override them one by one. The first result on a profile after an idle
  close says `session closed after <n> min of inactivity; browser relaunched, tabs reset`:
  on its own line after a success, in parentheses at the end of an error, as a text part
  of a screenshot; later ones do not, and an explicit `close_session` clears it.
  `navigate` takes `keep_alive` (default false, applied at first launch only, like the
  other creation options) to exempt a profile. `SERVER_INSTRUCTIONS` gains 1 bullet about
  it. The reaper re-anchors its suspend detector after each pass, so a pass slow to close
  its browsers is not mistaken for a suspend. Per-profile launch locks are now dropped
  once nobody holds or awaits them, the idle close included. `list_sessions` leaves out a
  profile the reaper closes while it is being listed instead of failing the whole call.

### Changed

- **Decision superseded: "No session TTL".** `docs/decisions.md` now records why an idle
  browser is closed (forgotten `close_session`, about 1 GiB per browser, a profile seen
  idle 35 h in daemon mode). To restore the old behaviour, set
  `CAMOUFOX_SESSION_IDLE_TTL=0`.

## [0.5.1] - 2026-12-02

### Fixed

- **Bitwarden credentials work on Windows.** `bw` is spawned with `CREATE_NO_WINDOW`, so
  a console-less MCP client no longer flashes a console window on every call; a timed-out
  call kills the whole process tree (an npm `bw.cmd` runs node under `cmd.exe`, which
  kept the pipe open), through System32's `taskkill`; any `bw` argument outside
  `[A-Za-z0-9_-]` is refused before spawning, since `cmd.exe` re-parses `bw.cmd`'s
  arguments; and the `not logged in` hint uses PowerShell syntax and plain `bw login`.
- **`list_credentials` lists accounts concurrently**, so it costs the slowest account's
  `bw` calls instead of the sum of all of them.
- **A click under a native OS dialog is bounded.** A WebAuthn security-key prompt held
  the driver's click acknowledgement for minutes; `click` and `click_at` now report an
  unconfirmed click after their budget, and the page line's title read falls back to
  `(title unavailable: the page did not answer)`.
- **The daemon leaves the client's Windows Job Object when allowed.** It is spawned with
  `CREATE_BREAKAWAY_FROM_JOB`, so a client exit no longer kills it and its browsers; a
  job that forbids breakaway keeps it, and the daemon log warns about it.
- The loopback daemon's startup line names its real address, not `127.0.0.1:8000`.

### Changed

- The credential test suite runs on Windows, through a `bw.cmd` fake launcher.

## [0.5.0] - 2026-11-04

### Added

- **Credential filling from a Bitwarden vault, opt-in.** Off unless
  `CAMOUFOX_BITWARDEN_ACCOUNTS` lists account names (`agely,perso`); unset or blank, the
  2 tools are not registered, `bw` never runs and `keyring` is never imported, so the
  default `tools/list` and `tests/payload_baseline.json` are unchanged. Each account's
  `bw` data directory is `<CAMOUFOX_BITWARDEN_DATA_ROOT>/<name>` (default
  `~/.config/bitwarden-cli`); sessions expire 12 h after unlock, overridable per account
  with `CAMOUFOX_BITWARDEN_EXPIRY_HOURS=name=hours,...`; `bw` is taken from `PATH`;
  `CAMOUFOX_BITWARDEN_KEYRING` names another keyring backend class. Needs the
  `mcp-camoufox[bitwarden]` extra (`keyring`, `publicsuffixlist`).
  `list_credentials(profile)` answers 1 line of `<account>/<item-id>` refs, item names,
  usernames and field names for the current page across every listed account, plus
  `| locked: <accounts>` and `| unavailable: <accounts>` (a failing account never hides
  the others). `fill_credential(profile, ref, field, uid | selector)` types the username,
  password or a TOTP with real key events through the fill path into a text field only (a
  select, checkbox, radio, colour, range, button or disabled field is refused before any
  key; a password only into `<input type=password>`, a TOTP only into an `<input>` of
  type `text`, `number`, `tel` or `password`), 1 key at a time, each preceded by a check
  that the field still holds focus and the URL still matches the item (a page moving focus
  to a decoy or an `<iframe>`, a multi-box OTP widget, a URL change: a refusal, no key
  leaves the field). The TOTP comes from `bw get totp` run last, right before typing, never
  with under 5 s left in its period (the next one is waited for, bounded). It answers
  `ok`, `refused: <reason>` (`account <name> unavailable` when `bw`, `bw sync` or the
  keyring fails; `focus left the field while typing`; `page changed while typing`) or
  `locked: <account>`. The field typed into is marked in the element store, never its
  value, so `snapshot`, `find`, `observe` and `get_element` render it `<redacted N chars>`
  with N the value's length; the tab's network log is marked too, and every request issued
  after the first credential fill has its POST body withheld by `get_network_request` and
  its query string by `list_network_requests` and `get_network_request` (a GET form puts
  the secret in the URL; the page line, `list_pages` and telemetry `url` still show it, a
  stated limit). Every profile
  reaches every listed account. Only items in an organisation collection or an
  individual-vault folder named `CAMOUFOX_BITWARDEN_ALLOWLIST` (default `Agents`,
  resolved by name, after a `bw sync` at most 60 s old so a revocation in Bitwarden applies
  within a minute; a failed sync fails the call) are reachable; the rest read as absent.
  Domain binding follows Bitwarden's 6 URI match types on the current main-frame URL,
  re-checked right before typing and before every key, eTLD+1 from the bundled Public
  Suffix List; Starts with and Exact compare scheme, host and port parsed, then the path,
  so `https://bank.com` never matches `https://bank.com.evil.example`; an item without a
  URI is never fillable, the page must be https unless the URI is http, and a regex
  reaches an http page only when it starts with `http:`. `SERVER_INSTRUCTIONS`
  gains a CREDENTIALS block only when configured.
- **`mcp-camoufox bitwarden unlock <account>`, `lock <account>|--all` and
  `status [account ...]`.** `unlock` and `lock` take any valid account name, listed or
  not, and print the bw data dir they used. Unlock first locks and forgets an expired key,
  then reads the master password with `getpass`, runs `bw unlock --raw --passwordenv`,
  and stores `{"v": 2, "session", "unlocked_at", "appdata_dir"}` in the OS keyring (service `mcp-camoufox-bitwarden`, username the account); a wrong password
  says so; Ctrl-C or EOF at the prompt prints one line, no traceback. The server never
  prompts. Past expiry, or with an unlock time in the future, the next call, or the
  server's own sweep (at start, every 5 minutes, at shutdown), runs `bw lock` and deletes
  the entry, only while it is still the expired or rejected key (re-read before `bw lock`,
  compare-and-delete, so an `unlock` from another process mid-call survives); a missing,
  unparsable, version-1 or other-format entry reads as locked, and so does a key unlocked
  in another bw data dir than the server's (logged with both dirs); `lock` runs `bw lock`
  even when the keyring cannot be read; and one stored by hand with `secret-tool store
  service=bitwarden-cli` is never read. Every `bw` call gets that account's
  `BITWARDENCLI_APPDATA_DIR` and `BW_SESSION` in its environment only, every ambient
  `BW_*`/`BITWARDENCLI_*` removed, and `--nointeraction`; never `bw serve`, never a write.
- **No secret cache.** Secrets are held as `Secret` (repr `<secret>`) for the one call
  that uses them; `bw` and the keyring are asked again on every listing and fill.
  Redaction is by construction: no vault value is ever written into a returned or logged
  string, and every exception raised while typing is replaced by one naming its type. A page
  that echoes a typed value back is read like any other content (a stated limit).
  Telemetry gains a `credential` field (`ref`, `account`, `domain`, `field`, `result`, or
  `count`, `locked` and `unavailable`), never a value. `ToolDeps` gains the optional
  `credentials`. With the daemon on, `bw` and the keyring run in the daemon, and its
  identity includes a digest of the parsed variables; a proxy strips the 2 tools and
  refuses their calls unless the daemon's `/health` reports the proxy's own digest, so a
  reused busy daemon never serves a client another client's accounts or allowlist. Vault URIs of a non-web scheme
  (`androidapp://`, `iosapp://`) never match a web page, and hosts are compared in
  punycode. Code: `config_bitwarden.py`,
  `credentials/`, `tools/list_credentials.py`, `tools/fill_credential.py`,
  `tools/_credential_notes.py`, `tools/_credential_fill.py`, `dom/guarded_typing.py`,
  `daemon/credential_gate.py`. Docs: `docs/credentials.md`.

### Fixed

- **`snapshot` dropped every control inside a `display: contents` wrapper.** Such an
  element has no box, so its 0x0 rect failed the visibility test and the walk pruned its
  whole subtree: on the OVHcloud sign-in page, whose `<form>` is `display: contents`, the
  inputs and the Login button were missing while `find` returned them. The walk now passes
  through a boxless element to its children (an `aria-hidden` one still hides them).

## [0.4.5] - 2026-10-07

### Fixed

- **The shared daemon exited under connected proxies.** Its idle TTL counted only requests,
  so a proxy whose user was quiet for 30 minutes lost its daemon, and the next proxy to
  start spawned another. Each proxy now holds a lease it renews every 30 s and releases on
  exit; the daemon exits only once no lease is live, TTL seconds after the last one went,
  and forgives the overdue leases a machine suspend leaves behind.
- **A Windows proxy kept calling a dead daemon after any respawn.** It stored the first
  daemon's port and token. Every request now resolves the advertised address and token.
- **A daemon killed mid-request and replaced at once left the call hanging for 300 s.** A
  different daemon answering is now proof that the call's daemon is gone.
- **An observed action could read the page it was leaving.** When a navigation committed
  late, `observe` returned the departing document without a `[page]` line, or an
  "Execution context was destroyed" note. The observation now waits for the commit, bounded.
- **A cancelled session close leaked the Playwright driver.** Its subprocess and the browser
  behind it outlived the close ("Event loop is closed" at exit). The driver stop now
  finishes even when the close is cancelled.

### Changed

- **The daemon serves stateless HTTP.** No MCP session id exists, so a replaced daemon can
  no longer answer a proxy with 404 ("Unknown tool"). A replacement is reported once, from
  the daemon identity each lease renewal returns, before the call is sent rather than after
  it failed, and only by a call whose error the model reads: a list request never consumes
  it. Every call in flight on the dead daemon fails with it, parallel calls included.
- **A daemon with a connected proxy is never shut down unforced**, even when it holds no
  browser: an upgraded proxy reuses it instead of replacing it, and `/shutdown` refuses.

### Added

- **`CAMOUFOX_DAEMON_LEASE_INTERVAL`** (default `30`), and `leases` and `closing` on
  `/health`. A daemon that has decided to exit refuses new leases at once.

## [0.4.4] - 2026-10-07

### Fixed

- **A proxy stayed broken after another proxy respawned the shared daemon.** When the daemon
  exited (idle TTL, crash) and a second proxy spawned a new one first, the new daemon
  answered `/health`, so the first proxy took every later failure as genuine and kept the
  backend MCP session id of the dead process: each call drew a 404, surfacing as
  "Unknown tool", for the rest of the conversation. The proxy now remembers the daemon
  instance (`pid` plus `started_at` from `/health`) its backend session was opened against;
  a failure against a different live instance drops the stale backend session and reports a
  restart once, and the next call works. The failed request is not retried, as with a
  respawn.

## [0.4.3] - 2026-09-16

`upload_file` attaches a file from a Windows desktop again. The report was "cannot attach a
file from disk" on Claude Desktop; the diagnosis found 3 confirmed defects, none of them
Windows-specific in the code, that a visible-window Windows session trips over far more often
than a Linux one, plus 5 Windows edge cases the read path could not prove correct. All are
addressed but one, which is argued shut instead.

### Fixed

- **A hidden `<input type=file>` was unreachable.** Every uid mint runs the visibility gate,
  so a site's `display:none` or `opacity:0` file input (the LinkedIn shape, where the "Add
  media" button is a sibling of the input) never got a uid, `upload_file` took `uid` only,
  and the only uid the agent could obtain answered `no file input found`. `upload_file` now
  takes `uid` XOR `selector`, resolved through the same `tools/_target.py` rule as `click`
  and `fill`, and its selector arm binds the first match WITHOUT the visibility gate, so
  `selector="input[type=file]"` attaches to an input the site keeps hidden. `find`,
  `click` and `fill` keep the gate.
- **The path was taken literally.** No strip, quote removal, `~`/`%VAR%` expansion, `file:`
  conversion or absolute-path check existed, and `Path.is_file` swallowed ENOENT, ENOTDIR
  and the Win32 invalid-name errors alike, so Explorer's "Copy as path" (double quotes),
  `%USERPROFILE%\...`, `file:///C:/...`, `/mnt/c/...` and a bare relative name all collapsed
  into `'<path>' is not a readable file`. `dom/upload_path.py` now resolves, in order:
  surrounding whitespace, one pair of matching quotes, a `file:` URI, `%VAR%`/`$VAR`, `~`;
  then refuses a relative path naming the server's working directory (with a WSL hint on
  Windows for `/mnt/<letter>/`); `dom/upload_read.py` reports every `stat` refusal with its strerror, errno
  and winerror, the checked path when it differs from the typed one, and the length once
  it is at or past Win32's 260-character ceiling.
- **A read that failed after a passing `stat` was off-contract.** The bytes were read
  synchronously on the event loop with no `OSError` handling, so a OneDrive placeholder
  that OneDrive could not hydrate or a file another program holds exclusively rendered as
  `Error: PermissionError: [Errno 13] ...` (or `OSError: [Errno 22]`) with a traceback in
  the server log, and a slowly hydrating file froze every in-flight call. The read now runs
  on a daemon thread under `READ_TIMEOUT` (30 s), every `OSError` is a one-line
  `ValueError`, `EACCES` on Windows carries the open-in-another-program hint, and a
  placeholder (`FILE_ATTRIBUTE_OFFLINE` or `RECALL_ON_DATA_ACCESS`) is refused before the
  read that would block on it.
- **A trailing space in the path was silent on Windows.** Win32 strips trailing spaces and
  periods before NTFS, so the read succeeded while `path.name` kept the space, the MIME
  guess failed and the page received a `File` named `post.png ` of type
  `application/octet-stream`. The path is stripped first, `payload_name` applies the same
  Win32 rule lexically to the last component of a Windows path (never through `resolve()`,
  which would follow a symlink or junction and name its target; a `\\?\` path keeps its
  name as typed, since the prefix turns that normalisation off), and the confirmation line
  now states the name, type and size the page received (see Changed).
- **The MIME type came from the Windows registry.** `mimetypes` loads `HKCR\.ext` on
  Windows with nothing after it to re-assert the standard values, so a third-party
  installer's `image/pjpeg` or `image/x-png` reached the page verbatim. `dom/upload_mime.py`
  sniffs the magic bytes of PNG, JPEG, GIF, WebP and PDF first, then falls back to
  `mimetypes`, then `application/octet-stream`.
- **A path of 260 characters or more failed `stat` on Windows** with the generic line unless
  the `LongPathsEnabled` policy was on. Such a path is stat'ed and read in the `\\?\` form
  (`\\?\UNC\...` for a share), normalised with `ntpath.normpath` first because the prefix
  turns Win32 normalisation off; messages keep the typed spelling.

### Added

- `upload_file(profile, file_path, uid=None, selector=None)`: the `selector` parameter,
  with the `provide exactly one of uid or selector` rule `click` and `fill` already apply.
- An `UPLOADING` block in the server instructions and a rewritten `upload_file` docstring:
  never click a site's "Add media" / "Upload" button (it opens an OS dialog no tool can
  drive), call `upload_file` with `selector="input[type=file]"` or the label's uid,
  `file_path` is an absolute native path on the machine running the server, and a file
  attached to the chat has no disk path. `tests/payload_baseline.json` is re-baselined
  for it (`tools/list` 22,792 → 23,346 bytes, instructions 2,629 → 3,115).
- `tests/templates/composer.html` (`/composer`), a LinkedIn-shaped page: `display:none`
  and `opacity:0` sibling inputs, a form-wrapped one, buttons calling `input.click()`.
  `tests/test_upload_path.py` drives every path shape with a POSIX equivalent through the
  tool, `tests/test_upload_read.py` every disk refusal after the path resolved, and
  `tests/test_upload_win32.py` the Windows-only rules (`%USERPROFILE%`, `file:///C:/`, UNC,
  `C:foo` and `/mnt/c/` shapes, `\\?\` prefixing, the placeholder attribute,
  trailing-space stripping, the length note, the `EACCES` lock hint and the `winerror`
  rendering) as focused tests on `PureWindowsPath`: `resolve_upload_path` takes the path
  flavour as a public keyword and every Windows rule keys on it, never on `os.name`.
  `tests/upload_helpers.py` holds the Flask echo assertions the suites share.

### Changed

Every public string that moved, old → new, so the previous behaviour can be restored:

- Success line: `Uploaded {file_path} to {uid}` → `Uploaded {name} ({mime}, {size} bytes)
  to {uid}`, e.g. `Uploaded post.png (image/png, 48213 bytes) to e12`. The three values are
  what the page's `File` was built with, so a wrong name or type shows without a second
  call.
- `no file input found for uid '{uid}'` → `no file input found for uid '{uid}'; pass
  selector="input[type=file]" (a hidden input is accepted) or the uid of the input's
  <label>`.
- `'{file_path}' is not a readable file` splits into: `cannot read '{raw}': {strerror}
  (errno N[, winerror N])[ (checked '{path}')][; the path is L characters, past Win32's 260
  limit[, tried in the \\?\ form]]` for a missing file, a bad name or a denied directory;
  `'{raw}' is not a regular file[ (checked '{path}')]` for a directory, device or socket;
  `file_path must be an absolute path on this machine; got '{raw}'[ (expanded to '{text}')]
  (server working directory: {cwd})[; that is a WSL path: on Windows use C:\...]` for a
  relative path, which was previously tried against the working directory; the expansion
  is named when it changed the text, so a `$HOME/...` typed on Windows shows what it became.
- New strings with no predecessor: `cannot read '{raw}': {strerror} (errno N)[; the file may
  be open in another program: close it and retry]` (a read failing after `stat` passed,
  previously an off-contract `PermissionError`/`OSError` line); `'{raw}' is a OneDrive/cloud
  placeholder not downloaded on this machine; right-click it > 'Always keep on this device'
  and retry`; `Timeout: reading '{raw}' did not finish within 30s; a cloud-synced or network
  file may still be downloading`.
- `upload_file`'s telemetry record carries the `targets` list `click` and `fill` already
  write, since it now goes through the same target resolution.

### Decided

- **No `filechooser` interception**, although subscribing at tab creation would make a
  page-driven `input.click()` inert on every OS. It was implemented and measured with the
  suite's own probes: every delivered chooser event makes the driver build an
  `ElementHandle` for the input (`coreBundle.js:43499`, playwright 1.60), whose constructor
  instantiates the injected script in the page's main world, 1 `MutationObserver` plus the
  13-listener branded set on `window`, with nothing at all as the control. That is the
  footprint the "nothing is written to the page" invariant forbids, regardless of what the
  Python handler does, so the listener was removed before shipping. A click on "Add media"
  therefore still opens the native dialog on a visible window (a silent no-op in headless);
  the answer is the UPLOADING guidance and the selector route. Argued in
  `docs/decisions.md`, "No file chooser interception"; `tests/test_driver_footprint.py`
  fails if the subscription comes back.

### Validation on Windows

Only a Windows box proves the trailing-space stripping, the `\\?\` `stat` difference, the
placeholder and sharing-violation errnos and the actual `HKCR` MIME values. Install by git
ref (`uvx --from git+https://github.com/agelyhq/mcp-camoufox@v0.4.3 mcp-camoufox`, a new tag
is a new uv cache key), fully quit and relaunch Claude Desktop, confirm `selector` is listed
on `upload_file`, then upload a clean `C:\...` path, the same path as Explorer's "Copy as
path" quotes it, and a wrong name: expect `Uploaded post.png (image/png, N bytes) to eN`
twice and the `cannot read` line naming the checked path once.
`%LOCALAPPDATA%\camoufox-mcp\logs\<profile>.jsonl` holds the `args.file_path` and result
of every call.

## [0.4.2] - 2026-09-15

The release pipeline publishes again, and 3 findings from the 0.4.1 review are closed: the
fetch child can no longer hold a shutdown, the guard against a process-global stream swap
reads the syntax tree instead of the text, and the fetch child's docstring says what it
really does to the active build.

### Fixed

- **Neither 0.4.0 nor 0.4.1 ever reached PyPI.** `release.yml` checked the wheel's
  `Metadata-Version` as the literal text `2.4`; uv's build backend moved to 2.5 (uv 0.11),
  so the "Check the metadata" step refused both tags after `twine check --strict` had
  passed them, and PyPI stayed on 0.3.x. The version is now parsed and required to be
  2.4 or newer, which is what PEP 639's `License-Expression` actually needs.
- **A cancelled fetch could hang the shutdown.** asyncio resolves `Process.wait()` only
  once every pipe has reported EOF, and a `StreamReader` holding more than 128 KiB unread
  pauses its pipe, so a fetch child that printed a backlog after the parent stopped
  reading, then died, left `updater/child.py` awaiting an exit it could never observe:
  the terminate deadline expired, and the wait after `kill()` had no deadline at all.
  Terminating now drains stderr while it waits, and every step of the path is bounded
  (`TERMINATE_TIMEOUT_S`, then `KILL_TIMEOUT_S`, then a logged warning rather than a
  hang). `tests/test_fetch_child_teardown.py` drives the real child into that backlog
  through the environment it inherits and waits for the cancellation to complete.
- The fetch child's module docstring no longer claims it never activates a build:
  camoufox's `install_versioned` calls `set_active` on every install. Unpinned, that
  activation stands; pinned, the parent re-asserts the pin after every browser fetch.

### Changed

- `tests/test_no_stream_swaps.py` parses each source file with `ast` instead of matching
  5 substrings per line. It now catches `setattr(sys, ...)`, annotated, augmented and
  tuple targets, `with ... as sys.stdout`, `del`, writes into `vars(sys)` or
  `sys.__dict__`, `sys` imported under another name, and `contextlib.redirect_stdout` /
  `redirect_stderr` under any import alias; a docstring naming the swap is no longer a
  hit. Every spelling has a control proving it is detected, and every read a control
  proving it is not.

## [0.4.1] - 2026-09-15

A fresh install answers its first request again: the startup crash under fastmcp 4 / mcp 2
is fixed at its root, this process never touches the process-global streams any more, the
scenario that reproduces it runs in CI on the stack users actually install, and the
dependency policy stops letting an untested major reach users before it reaches the suite.

### Fixed

- **Startup crash on a fresh install under fastmcp>=4 / mcp>=2.** Every start died before
  `initialize` was answered, the host reporting "Connection closed" and the server log
  `AttributeError: '_io.StringIO' object has no attribute 'buffer'` from
  `mcp/server/stdio.py`. Root cause: the auto-updater ran camoufox's downloads under a
  process-global `sys.stdout`/`sys.stderr` redirect, entered from a worker thread, to keep
  the download's progress output off the wire; fastmcp 4 suspends between our lifespan's
  `yield` and the stdio transport's claim on fd 1, so a refresh that was due at that moment
  handed the transport a `StringIO` instead of the real stream. The stamp that throttles
  the refresh is written only by a completed one, so a crashed start re-armed the race on
  every restart. The fix: every fetch now runs in a child process
  (`python -m camoufox_mcp.updater.fetch <browser|geoip>`, spawned by `updater/child.py`
  with stdin and stdout on the null device and a bounded stderr tail as the failure
  message), the parent keeps the offline half (disk reads, activating the pin, the stamp)
  and terminates the child under a deadline at shutdown, and this process never assigns
  `sys.stdout` or `sys.stderr`: `tests/test_no_stream_swaps.py` reads the source to prove
  it, with `sessions/quiet.py` as the single exemption, safe because a session can only be
  created by a tool call, which can only arrive over a transport that already owns fd 1.
  `tests/test_stdio_startup.py` drives the real entry point over a real stdio transport
  with an empty data dir, the one scenario the in-process suite could not see; it is red on
  the pre-fix updater under fastmcp 4 and runs in `release.yml` through `make test-latest`,
  on the unlocked resolution `uv tool install` gives users, because the locked stack passes
  it with the bug present.
- A failed refresh no longer writes the 24h stamp, so a missing asset is retried at the
  next start instead of parked behind the throttle; the failure is one line in the server
  log, the child's own error rather than a traceback.

### Changed

- **Dependency policy: `fastmcp>=3.4.4,<4`.** `uv.lock` binds only `uv sync`; `uv tool
  install`, which is how users install, ignores it and resolves the pyproject bounds
  fresh. Unbounded above, that resolution shipped fastmcp 4.0.3 / mcp 2.2.0 to users on
  2026-08-31 while the lock, and so every test run, sat on fastmcp 3.4.4 / mcp 1.26.0: an
  untested major reached users before it reached CI. The upper bound makes the installed
  stack the tested one; the lock stays at fastmcp 3.4.4 / mcp 1.26.0, unchanged. The full
  suite measured on fastmcp 4 fails 6 tests, none environmental (the daemon's undeclared
  `httpx` import and 2 payload tests reading a client field the new client no longer
  populates); `docs/decisions.md` records them and the migration that has to land before
  the bound moves.
- `make test-latest` (new, also in `release.yml` after the full suite on both matrix
  legs) builds its own `.venv-latest` through `uv pip`, the one uv path that neither reads
  nor writes `uv.lock`, and runs `tests/test_stdio_startup.py` on the newest fastmcp/mcp
  the bounds allow with `--no-sync`, so uv cannot repair the environment back to the lock.
- `ServerConfig.child_env()` is the one way a subprocess (the daemon, the fetch child)
  learns its environment; `daemon/spawn.py` no longer reads `os.environ` itself, so
  `config.py` is the only reader again with no sanctioned exception.

## [0.4.0] - 2026-09-10

A way to let a page's own trackers through when they are the thing under test, telemetry that
names what a call addressed while refusing to write down the secret it carried, and a build
target that stopped stripping the dev dependencies out of the environment everything else runs
in.

### Added

- **A record now says WHAT was clicked or filled, not just which uid.** A uid names one
  element in one document, so `uid=e6600005` means nothing to anything reading the log
  afterwards, and a recipe generated from one could not name the button it was about. The
  `click`, `fill` and `fill_form` records carry a `targets` list, one entry per element the
  call ADDRESSED, in the order it addressed them and whether or not it was found: `uid`,
  the `selector` when that was the address, `tag`, `role`, `input_type`, `label` (the first
  of aria-label, the bound `<label>`, placeholder and form name that answers), the
  element's own `text`, and `secret: true` when a value must not be written down for it.
  An address is noted before any page work, so a stale uid and a selector that matched
  nothing each still get an entry — what was attempted is what a log is read for, and it is
  what the value redaction below is keyed on; `resolved` states in as many words whether
  the address found an element, rather than leaving a reader to infer it from which fields
  only the page can write. Every string among them is capped at the argument ceiling, since
  this object is flattened onto the line without passing through the argument truncation
  and the selector a caller sends and a custom element's `tag` are as long as whoever wrote
  them makes them; the names the page writes, the `role` attribute included, are capped at
  80 in the page instead, so a 65,000-character attribute never crosses the protocol at
  all — once per poll iteration is what it cost before. It costs no extra
  page call: the fields ride the `resolve` payload that every click and fill already
  measures, and the accessible-name computation that used to travel there — a walk
  collecting the whole subtree's text, per poll iteration, on the hottest path in the
  product — is still not run. One walk is kept and named: the text of the bound `<label>`,
  bounded by that label's own subtree and skipped for an element that has none, because it
  is the only visible name most form fields have. Declared per tool at registration, so the
  wrapper never learns a tool's name; carried from the body to the record through one
  scratch list per call, discarded with it.
- `block_trackers` on `navigate`, `false` to let tracker requests through. It defaults to
  `true`, so nothing changes unless you pass it: the default launch is byte-identical to a
  build that never knew the option, no `exclude_addons` and no `firefox_user_prefs`. It
  exists because a page's own analytics is sometimes the thing under test — Google
  Analytics, the Facebook pixel — and until now every profile blocked it with no way to ask
  otherwise. `false` turns off all 4 protections that can block or neuter such a request:
  Camoufox's bundled uBlock Origin, via `exclude_addons`; Firefox's Enhanced Tracking
  Protection, via `privacy.trackingprotection.enabled`, `.annotate_channels`,
  `.fingerprinting.enabled`, `.cryptomining.enabled`, `.socialtracking.enabled` and
  `.emailtracking.enabled`; cookie partitioning, via `network.cookie.cookieBehavior=0`,
  which is what leaves a tracker its identity across sites and which `camoufox.cfg` itself
  defaults to 4, not 0; and SafeBrowsing, which needs no preference of ours because `camoufox.cfg`
  already disables all 5 of its `.enabled` toggles on every launch — `blockedURIs`, `downloads`,
  `passwords`, `malware`, `phishing` — and blanks a 6th key, the Mozilla provider update URL.
  That browser therefore warns about
  no malicious page, on any value of the flag, and that price was accepted knowingly. It is
  a session-creation option like the others: it applies at a profile's first launch and is
  named in the ignored-options note afterwards. It is a tool parameter and nothing else, no
  environment variable: `CAMOUFOX_BUNDLED_ADDONS` keeps its own meaning, the server-wide
  "no extension at all" the marker probes need. The 2 levers are unioned — either one
  excludes uBlock Origin, neither can cancel the other, and only `block_trackers=false` also
  sends preferences. This project's own addon is untouched, since a cookie-banner dismisser
  blocks nothing. One consequence to know before using it: Playwright pushes those
  preferences onto the profile's user branch after startup, so Firefox writes them into
  `prefs.js` at shutdown and they stay off for every later launch that sends nothing. Only
  the uBlock Origin exclusion is per launch. One key was dropped from the set before it ever
  shipped and must not be re-added: `privacy.partition.network_state`, measured DEAD on the
  pinned Camoufox 152.0.4-beta.28 build. `camoufox.cfg` line 338 sets it, which is why it
  looked real, but nothing in the build reads it: `libxul` holds no NUL-terminated copy of
  the name (only the longer `.connection_with_proxy`), and with that cfg line commented out
  an int fed to the name through `user.js` survives into `prefs.js` exactly like two
  invented control names, where the real prefs in the same file — `.serviceWorkers`,
  `privacy.trackingprotection.enabled`, `network.cookie.cookieBehavior` — all reject the
  wrong type and vanish. Sending it therefore guaranteed nothing, and it carried a live
  hazard: an unregistered name takes the type of its first setter, so a bool from us against
  the cfg's `defaultPref` agrees only by luck, and the disagreeing case aborts browser
  startup outright (reproduced 3 times, 180 s launch timeout, no Juggler handshake). To
  re-check after a Firefox major bump: comment out that cfg line, feed the name an int,
  look for it in `prefs.js`. The cross-site-identity claim is unaffected — it was always
  carried by `network.cookie.cookieBehavior=0`, which is real and did bite.

### Changed

- **Tool arguments are kept up to 10,000 characters instead of 200.** Measured over the
  whole production history: the longest argument string ever recorded is 6,375 characters
  and the 99th percentile is 906, so the new ceiling keeps 100% of real arguments intact
  while still bounding a pathological one. The old 200 destroyed 60.4% of every `evaluate`
  script on disk, which is the single argument these logs are read for. Keeping the entire
  history untruncated measures 2.2 MB.
- **Results are kept up to 10,000 characters instead of 200.** Median 84, p95 3,085, p99
  7,743, max 353,120 (one snapshot): over 99% of results are now recorded whole and only
  the giant captures are clipped. The `...[N chars]` suffix and `result_chars` keep their
  meaning exactly. The 2 ceilings are 2 named constants rather than one shared number,
  because they answer different questions and will diverge.

### Fixed

- **`result_chars` was 1 character short per line of a multi-part result.** It summed the
  parts while the note it describes joins them with a newline, so a length that is read as
  "how much was clipped" disagreed with the string it was about. It is now measured on the
  joined note. It is still absent from a record with no text at all — a bare image, and a
  call cancelled before it returned — which is what `UsageRecord` has always documented and
  what `docs/telemetry.md` now says instead of claiming the field is always present.
- **`make build` broke `make test` on the next invocation.** It ran `uv sync --no-dev`
  against the shared `.venv`, which uninstalls pytest, pytest-timeout, flask and ruff. The
  damage was not a clean failure: `uv run pytest` finds no pytest in the project
  environment, falls through to the first one on `PATH`, and collects this repository under
  a foreign interpreter's site-packages — reported as
  `ModuleNotFoundError: No module named 'fastmcp.server.providers'` plus two
  `Unknown config option` warnings for the timeout keys, all of which look like a
  dependency regression and none of which are. `build` now syncs into its own
  `.venv-build`, the pattern `test-oldest` already used, and `lint`, `format`, `test` and
  `test-oldest` each pass `--extra dev` so uv restores anything missing rather than
  deferring to `PATH`.

### Security

- **A password typed into a page was written to disk in clear text.** 573 fill values were
  on disk unredacted and there was no redaction anywhere in `src/`; a password under 200
  characters was fully logged. It would have got worse the moment a workflow read these
  logs to generate a skill, since the secret would have been copied into the generated
  file. The value of a fill is now replaced by `<redacted N chars>` when the resolved field
  is an `<input type="password">`, when ANY of the names it carries — aria-label, bound
  `<label>`, placeholder, form name — or the selector that addressed it matches a short
  closed list of whole words in English and French, or when the call resolved nothing at
  all. That last case is the retry an agent makes after a navigation invalidated its uids,
  which is exactly when a password gets re-typed; the value reached no page, so it is worth
  nothing to a future recipe while a leak is permanent. All 4 names are tested rather than
  the one that wins the race to be the recorded `label`, because
  `<label for="cvc">Security code</label>` hides a `cvc` that nothing else would catch.
  Redaction runs before truncation, is decided per field (one password in a 6-field form
  does not cost the other 5 their values), and deliberately does not fire on search terms,
  filters, dates or discount codes: those are the substance of the log, and `code`, `key`
  and `pin` are not on the list for that reason — "PIN Code" is the Indian postal code and
  sits on every shipping form. The residual false positives it does accept are named in
  `docs/telemetry.md` rather than hidden, along with the field content that still reaches
  the log by other routes.
- **A password was rendered in clear text by `snapshot`, by `find`, by the observation
  a fill appends and by `get_element(prop="value")`.** The walk printed a `value=` part for
  any input holding a value, the password type included, so
  `fill(uid=<password>, observe="snapshot")` wrote the secret into `result` at offset 225
  of the note — redacted out of `args` by the change above and put straight back by the one
  that raised the result ceiling from 200 to 10,000 characters, which is where that byte
  used to be cut off. The value of an `<input type="password">` is now elided at every
  renderer that can reach it, as `<redacted N chars>`: the first 3 share one walk, and the
  property read answers off its own script in the page, which runs in the page's global
  scope and so restates the rule rather than sharing it. An agent asking what a password
  field holds has no more business with the cleartext than the log does. The elision
  covers both shapes the walk renders: the input's own line, and the description a
  `<label>` carries on behalf of a control the page hides behind it.
- **Two ways the secret test could be handed the wrong names.** It reads every name a
  field carries, joined into one string, and both halves of producing that string were
  defeasible. The names were capped at 80 characters BEFORE the test saw them, which is
  the cap the rendered line owes, not the test: "Pour valider la création de votre compte,
  veuillez confirmer ci-dessous votre mot de passe" says "passe" at offset 85, so the one
  word making the field a secret was cut off and the password was logged in clear. And the
  names were assembled with `Array.prototype.join`, which resolves on the page's own
  prototype at call time: a page replacing it decided what the test read. Both are fixed
  where they happen — the cap now applies only to the name that is rendered, and every
  string the bundle builds is concatenated in the index loop that built it — and the
  source guard that exists to catch the second now covers `join` and every other array
  method a string does not also carry, which is why it never fired.
- **The same array-method defect, unguarded, in the read behind
  `get_element(prop="value")`.** The guard above scanned the top level of `dom/js/` only,
  so `dom/js/reads/` was outside it — and that is the MORE exposed half, not the less: a
  read is compiled by the page's own `Function` constructor and runs in the page's global
  scope, where not even the boot-time built-in table is reachable. `value.js` decided
  inside `els.map(...)` whether an `<input type="password">` has its value elided, so a
  page replacing `Array.prototype.map` chose what a security-relevant read returned;
  `text.js` collected a `<select>`'s selected options with `for...of`, `push` and `join`;
  `style.js` consulted the computed-style enumeration through
  `Array.prototype.indexOf.call`. All 6 reads now collect by index into
  `out[out.length] = x`, the redundant `toLowerCase` on the IDL-lowercased `el.type` is
  gone, and the guard recurses into the subdirectory. Its banned-method list also grew the
  6 `Array.prototype` names it was missing (`findLastIndex`, `copyWithin`, `toSorted`,
  `toReversed`, `toSpliced`, `with`) and now states why `entries`, `keys` and `values` are
  deliberately not on it.
- **A fill quoted the value it was given back into its own message.** Redaction
  rewrites `args`; `result` and `error` are written as the tool produced them, and three
  messages interpolated the typed text: a `<select>` matching no option, a checkbox handed
  something that is not a state, and — on the success path — the `Selected '<value>' in
  <select>` a `<select>` returns. All three are reachable on a field the word list calls
  a secret — `fill(uid=<select name="token">, value=<credential>)` — so the value redacted
  out of `args` was written back onto the same line in clear. The 2 refusals name the
  length instead (`<N chars>`) and keep their diagnosis, the options that do exist and the
  states that are accepted; the success line now echoes the option the PAGE matched, as the
  page spells it, which is page content rather than caller input and also tells the reader
  what was actually picked when the match was case-insensitive. Fixed in `dom/`, which
  cannot tell a credential from a search term (that test reads the 4 names a field carries
  and lives a layer out), so it now writes no caller-supplied value into any message at all.
  The list of options that refusal names is bounded too, at 20 plus a `... (N more)` tail:
  capping each label at 80 characters bounds a LABEL and not the list, so a `<select>`
  holding thousands of options was still a page sizing a line that is handed to the model
  and kept whole as the record's `error`, which nothing truncates.
- **A captured request handed over the credentials of the profile that made it.**
  `get_network_request` rendered the raw request and response headers — `Cookie`,
  `Set-Cookie`, `Authorization`, `Proxy-Authorization` — and the raw POST body straight
  into its result, which is also the record's `result`. Pre-existing, but this release
  made it real: the POST section sits after a header block that routinely runs past 200
  characters, so raising the result ceiling to 10,000 turned a body that was usually cut
  off before it reached disk into one recorded in full, and a sign-in body carries the very
  password the redaction above was built to remove. The `Cookie` of a profile signed in by
  hand is a session credential, and this product's whole premise is that such a profile
  exists. Those 4 header values are now elided at the renderer — name and
  `<redacted N chars>` kept, matched without regard to case since Firefox lowercases them —
  and a POST body loses its credential-looking FIELDS one at a time, judged by name against
  the same closed word list a typed value is judged by and substituted in place, so every
  other byte of the payload is rendered exactly as captured. Dropping or truncating the
  body was rejected: inspecting an API payload is what the tool is for. What is
  deliberately still rendered whole — an unparseable body shape, the response body, the
  URL — is named in `docs/telemetry.md` rather than left to be discovered.

## [0.3.5] - 2026-08-06

What a read-only audit found once 0.3.4 was out. Nothing here was reported by a user, and
most of it could not have been: the sharpest 2 are a page able to defeat a tool it asked for
help from, and a server that refuses to start if you copy the example file this project ships.

### Fixed

- **A page could defeat `strip_scripts` and keep its own scripts in the answer.** `get_html`
  was the only tool that built its own page script instead of going through the element layer,
  so `document.querySelector`, `cloneNode`, `querySelectorAll` and `NodeList.prototype.forEach`
  all resolved on the page's own prototypes when the call was made. Replacing that last one
  with a no-op made the removal pass visit nothing, and the caller was handed the `<script>`
  elements it had asked to have removed. The read is now an `extract` operation in the bundle:
  7 more accessors are captured at boot, and the removal is an index loop with no array method
  at all. The marker test drives `get_html` 3 ways now, which is the coverage hole that let
  this live: that test walks every path consuming a uid, and `get_html` consumes none.
- **Copying `.env.example` stopped the server from starting.** An empty value meant "unset"
  for 11 of the 13 variables and an error for the other 2, and the shipped example ships 1 of
  those 2 empty, under a header promising every variable is optional. The failure landed
  before logging exists, so a client saw a dead server and no reason. Blank now means unset
  everywhere except the 2 places where blank means something real, and those 2 are named in
  the file, in the docs, and in a test that fails if a third joins them quietly.
- **A typo in `CAMOUFOX_BINARY` changed which browser build every other tool on the machine
  got.** A path that does not exist read as "no browser present", so the cold-install branch
  ran, downloaded the pinned build and activated it machine-wide, an activation the launch
  then ignored because an explicit binary wins. The error at the end never named the bad path.
  It is refused up front now, naming both the path and the variable.
- **A GeoIP download failure refused the start and blamed the browser.** It sat in the same
  `try` as the browser install, so a MaxMind hiccup produced "build 152.0.4-beta.28 is not
  present" about a build sitting on disk. GeoIP matters only when a proxy is configured, so a
  proxy-less user was blocked by an asset they never use. It is fail-open now, warns, and
  leaves the stamp unwritten so the next check retries instead of parking for 24h.
- **Proxy URLs lost IPv6 brackets and never decoded credentials.** `http://[::1]:3128` became
  `http://::1:3128`, which no browser can parse, and a password written `p%40ss` was sent
  literally, so every request 407'd. Percent-encoding is the only way to spell a password
  containing `@` or `:`, so those passwords could not be configured at all. Both directions of
  a proxy URL live in 1 module now. A literal `%` must be written `%25`, which the URL grammar
  always required, and that cost is pinned by its own test.
- **`CAMOUFOX_VIEWPORT=1280x0` passed startup validation** and failed at every session launch
  with a message about something else.
- **A navigation could keep the old page's requests and drop the new page's.** The rotation
  boundary added in 0.3.4 was set by any request of type "document", an iframe's included, so
  an embed loading mid-page moved the boundary and the next navigation retired the wrong side.
  The boundary is the tab's own main frame now, checked against Playwright's source and against
  the pinned build rather than assumed, and a request whose frame cannot be read counts as not
  the tab's rather than raising inside a listener.
- **`fill_form` turned every failure into a `ValueError`.** A timeout stopped rendering as
  `Timeout: ...`, and an off-contract exception stopped leaving a traceback in the server log,
  which is exactly how a `UnicodeDecodeError` went unexplained for a month. The field index it
  adds is kept, by rewriting the exception's arguments instead of replacing it.
- **`click_at` with an empty `points` list reported a click that never happened**, answering
  `Clicked 0 points at`.
- **`scroll` launched a browser before rejecting a bad `direction`**, and never rejected it at
  all on the uid path.
- **A corrupt `daemon.endpoint` file crashed the proxy** instead of reading as no daemon: the
  JSON guard caught a bad parse but not a valid parse of the wrong shape.

### Changed

- **The release suite runs on both Python versions this project supports**, 3.12 and 3.13, in
  parallel and without fail-fast, and the upload still waits for all of it. The 2 have already
  differed in a way that hid a defect for a whole release, so testing 1 of them was testing
  half of what people install. `make test-oldest` runs 3.12 locally.
- **5 assertions that could not fail were replaced**, each replacement proved able to go red by
  breaking the thing it is about on purpose. The largest was a session-id check satisfied by
  any non-empty string, the word "Error" included, which left a cookie-persistence claim
  asserting nothing. Another found that 1 of the 3 channels watching for an unread asyncio
  error is blind by construction, because pytest's logging plugin takes the record before it
  reaches the file descriptor being watched. That channel is gone and the reason is written
  where the claim is.
- **The `tools/list` budget was re-measured at 22,592 chars**, up 329 from the recorded 22,263.
  The tool count never moved, so the extra bytes are parameters an earlier release added
  without re-measuring; the 5 percent margin absorbed it, which is the margin working and also
  why nobody noticed. The number records what is actually served now.
- Test guardrails smaller than the product's own budget now import that budget instead of
  copying a number: a daemon has 10 seconds to tighten its socket and the test waited 2, so a
  loaded machine could fail a daemon that was still inside its contract.
- Dead code removed with a per-name search behind each removal: 3 re-exports in the element
  facade, an unused field left by the endpoint split, and a paging pair on the console monitor
  no caller ever reached. The atomic advert write, which sets `0o600` on a control channel's
  address, existed in 2 copies and is 1 now: a security property in 2 places drifts.
- Two comments stating the opposite of their code were corrected, both in buffer-retirement
  logic. A comment that lies about a pruning rule is how the defect above comes back.

## [0.3.4] - 2026-08-06

A release pipeline that runs the tests, a suite that no longer measures the machine, a daemon
that cleans up after itself, and a network listing that stops losing the page's own first
request.

0.3.1, 0.3.2 and 0.3.3 carry the same work and were all tagged, and none of them reached
PyPI: the pipeline ran the entire suite each time and stopped, on the daemon defect, then the
marker test, then the network rotation below. Each of those was a real defect that thousands
of green runs on a workstation had never caught, so the 3 tags stay where they are as the
record of what the gate is for, and this is the version you can install.

### Added

- `CAMOUFOX_BUNDLED_ADDONS`, `false` to launch without the extensions Camoufox ships. It
  defaults to `true`, so nothing changes unless you set it. It exists because the marker test
  needs a browser with no extension in it at all, and because until now there was no way to
  ask for one: `CAMOUFOX_ADDON_URLS` only ever governed this project's own list.

### Changed

- **The marker test says what it saw.** A release run failed on it with
  `['childList:', 'childList:', 'childList:']`: 3 mutations, and nothing about whose they
  were, which is unactionable for the one test carrying this project's central claim. Every
  record now names its target (node name, id, class) and, for a child-list change, the nodes
  added and removed. That alone named the culprit on the very next run, in 1 line, and it is
  the second entry under Fixed. The probes also refuse any `readyState` but `complete`, since
  an unfinished parse appends the rest of the page while they record and those appends cannot
  be told from a leak of ours by count. That was not the cause here, but it was a second way
  to be misled and it is closed. Nothing was relaxed, the tally still has to be empty. The
  instrument moved to `tests/probes.py` and the driver artifact it pins to
  `tests/test_driver_footprint.py`, the module having outgrown 300 lines.
- **Publishing now runs the whole test suite first.** 0.3.0 was uploaded on the word that
  the suite passed locally: the workflow built and published without executing a single
  test. It is now build, then the entire suite against a real browser on the runner, then
  the upload behind a manual approval, each stage needing the one before it. The build also
  refuses a tag that disagrees with the version inside the wheel, and `workflow_dispatch` is
  gone, since it allowed publishing from any branch and emptied "tags only" of its meaning.
- **No test waits a duration before asserting.** 6 assertions in this project measured how
  fast a machine is rather than whether the code was right, and each cost a debugging cycle:
  a latency compared against an absolute threshold, a 1 second sleep before checking a
  captured request, an advert asserted gone the instant a process was reaped, 2 tools
  compared on a page where neither actually waited, a race asserted to resolve the way the
  product explicitly does not promise, and 1 that could not fail at all. Every wait is now a
  poll for the condition being asserted, with a deadline only as a guardrail, through a
  single `poll_until`. About 18 seconds of unconditional sleeping went with them.
- Several tests were strengthened while being made deterministic rather than merely
  stabilised: the network tests now target the request the action caused instead of
  whichever landed first on the tab, the double-click test counts the events the page
  received instead of matching a word in the result string, the infinite-scroll test waits
  for the page to be quiescent so its baseline is a settled number, and 8 assertions of the
  form "error appears somewhere in the output" now pin the exact one-line error.
- Downloaded addon archives are cached under `<data_dir>/addons/` (`CAMOUFOX_DATA_DIR`)
  instead of `~/.cache/camoufox-mcp/addons`, like every other path the server owns. They
  are re-downloaded once.
- One cold browser launch no longer blocks the first call of every other profile: launch
  locking is per profile, which matters most in daemon mode.

### Fixed

- **`list_network_requests` answered "No network requests captured." for a page whose request
  it had already recorded and seen answered.** On the first navigation of a session, and only
  there, because that navigation is what spawns the content process. The commit reaches us
  from that process while the requests reach us from the browser's HTTP layer, 2 sources with
  no order between them, so a page's load-time fetch could be recorded, answered 200, and
  then retired wholesale by a commit arriving up to 380 ms later. The listing hides preserved
  entries by default, and a page that fills its viewport issues no second fetch, so the answer
  stayed empty for good. The network monitor now retires by entry id, keeping everything
  recorded after the navigation's own document request, and prunes only what it retired, so a
  request still in flight when a late commit lands still gets its status instead of reading
  `pending` for ever. The interleaving is now a fixture rather than a race: a fake tab emits
  the protocol events in the damaging order, and that test fails on the old code.
- **The marker test counted uBlock Origin's DOM writes as ours.** It failed a release run with
  3 `childList` records, which were uBO adding a `<script>` to `<head>`, removing it, and
  removing its text node. The test's own docstring claimed the session ran with no browser
  extension, which was false: Camoufox adds its addons on every launch and nothing could
  opt out. The session now launches with none, proved by reading the profile's extension
  records rather than by trusting a green test, and a second control proves that reading finds
  uBO when it is left in.
- **The daemon never withdrew its address advert, on any exit.** Not intermittently: the
  code that removed it had never run. Every exit the daemon has is a signal, since the idle
  watchdog and `/shutdown` both raise SIGTERM at themselves, and uvicorn answers a signal by
  shutting down, restoring the handler installed before it, then re-raising. The process
  died inside the serve call, so nothing after it ran, `finally` blocks included. Withdrawal
  now happens in a handler installed around that call, which is the one uvicorn restores,
  and the proof that the advert is this daemon's own is read back synchronously at `bind()`
  instead of coming from a background task that a signal could cancel before it produced
  one. Left behind, a stale advert costs the next proxy a failed probe before it recovers.
- The test that should have caught the line above passed here and failed only on the release
  runner, because Python 3.13's asyncio unlinks a closed Unix socket by itself and 3.12 does
  not. The assertion was being satisfied by the standard library rather than by this
  project's code, on 1 of the 2 interpreter versions it supports. Both advert files, the
  socket and the pointer, are now asserted on.
- A duplicated block at the head of a test module shadowed its own helpers, so 3 functions
  were defined twice and the first definition of each was dead.
- `list_network_requests` and `list_console_messages` no longer go blank on a page that
  holds an iframe. Both monitors rotated their buffers on `framenavigated`, which fires
  for every frame, so an ad, a captcha or any embed navigating after load moved the
  document's own entries out of the default listing ("No network requests captured." on a
  page that had just loaded) and left every in-flight request reading `pending` forever.
  Only the tab's main frame rotates them now.
- A browser that fails to open its first tab is stopped instead of being left running.
  The failure used to escape between the launch and the bookkeeping, so the Camoufox
  process and its driver stayed alive holding the profile directory, while the server
  released the lock and reported an error.
- `close_session` and process shutdown are bounded at every step. Closing a tab, a
  context or the driver had no deadline, and Firefox can stop answering Juggler while
  its process stays alive, so one wedged tab could hang the exit forever.
- An addon download now has a timeout. An addon host that accepted the connection and
  then said nothing blocked session creation for the whole process, and a download cut
  short no longer leaves a truncated archive in the cache for every later run to trust.
- Answering a dialog with a word other than `accept` or `dismiss` no longer dismisses it
  anyway; the error is now `NoPendingDialogError` rather than a bare `RuntimeError`.
- A `viewport_width` supplied without a `viewport_height` (or the reverse) is refused
  instead of being silently dropped.

## [0.3.0] - 2026-08-05

Identity that leaves nothing in the page, 2 new tools, and 37% fewer tokens at session
start.

### Added

- `find(profile, role=None, name=None, text=None, label=None, placeholder=None,
  test_id=None, css=None, exact=False, limit=5)` locates elements without paying for a
  full snapshot, and mints real uids that `click`, `fill` and `get_element` accept with no
  snapshot in between. It is read-only and never activates anything. When a query matches
  nothing it reports what it did see, so a typo becomes a fix rather than a blind retry:
  asking for a heading named "Skillz" answers that 2 headings exist and names them.
- `get_element(profile, prop="text", uid=None, selector=None, limit=1, max_chars=4000,
  name=None)` reads one property of one element without writing JavaScript. `prop` is one
  of `text`, `value`, `attribute`, `state`, `box`, `style`, `count`; `attribute` and
  `style` take a `name`. A value never comes back blank: a property that does not apply
  raises and names the tag, a real but empty value reads `(empty)`, an absent attribute
  reads `(not set)`, and a selector that matched several elements says so instead of
  hiding it.
- `evaluate` accepts `uids`, passing resolved elements straight into the script as
  arguments, so a script no longer has to re-find by selector an element the agent already
  holds. `querySelector` appeared in 60% of measured scripts largely for that reason.
- `evaluate` gained `max_chars` and `max_items`. It was the only tool returning page
  content with no cap at all: 1 real call returned 353,120 characters, and 3 calls out of
  2,339 accounted for 45% of all its output. An array is cut at the element boundary so
  the result still parses, and every truncation now states the total and names the
  parameter to raise.
- `click`, `click_at`, `fill`, `go_back` and `reload` append a `[page]` line when the page
  actually moved. 91 measured `evaluate` calls existed only to read the current URL. The
  line is one-directional evidence: its presence means the tab moved, its absence proves
  nothing, since a navigation can commit after the confirmation window.

### Changed

- **Element identity no longer touches the page.** `snapshot` used to stamp
  `data-mcp-uid="eN"` on every interactive element and leave it there until the next
  capture, which is an unambiguous automation marker for a project whose whole argument is
  that pages cannot tell. Identity now lives in a table inside the tab's own heap, held
  from Python through a single handle. Measured on a live browser, across every path that
  consumes a uid: 0 attributes written, 0 mutations observed, 0 listeners added, 0
  observers constructed, 0 globals or symbols added.
- **A uid names 1 element, in 1 tab, in 1 document.** The counter used to restart at 0 on
  every capture, so `e5` in 2 consecutive snapshots could be 2 different elements and an
  agent acting on a recycled uid got a success report for the wrong thing. An element still
  present keeps the uid it already had, whatever moved around it. Carrying a uid to another
  tab or across a navigation now raises the stale-uid error instead of resolving to
  something else: each document gets its own numbering block, so a foreign uid is simply
  absent rather than valid-but-wrong. The visible price is that uid numbers no longer follow
  document order and grow wider after the first document.
- **Clicking by uid verifies its target.** It used to resolve a centre point and click the
  coordinates blind, so a cookie banner absorbed the click and the tool still reported
  success. A covered element now raises an error naming what is in the way.
- **Actions no longer go through Playwright selectors, locators or element handles.** Every
  one of those dispatches an automation event on the target before acting, and creating any
  element handle installs 13 listeners plus an observer in the page's own realm. Measured
  before the change: a `fill` fired 2 such events, a selector-based `click` fired 1.
  `wait_for` and `screenshot` were leaking the same way and were rewritten too.
- **Selectors are ours now:** plain CSS, plus `:has-text("...")` and `text=...`, which
  together covered every non-CSS selector in the measurement window. A list is resolved per
  comma branch and unioned in document order. Any other special syntax raises an error
  naming what is supported rather than silently matching nothing.
- `snapshot` defaults to `interactive_only=True`, and computes a real accessible name.
  `<button><span>Send</span></button>` used to render with no name at all, which is the
  most common shape on the modern web.
- `wait_for(condition="predicate")` reports the last value the expression returned when it
  times out. It failed 23.8% of 189 real calls and always burned the full timeout with
  nothing to diagnose.
- One truncation note across the product, stating the total and naming the parameter to
  raise. The old `[truncated N chars]` said something was lost but not how much or what to
  do about it.
- **BREAKING: the distribution and both console scripts are renamed to `mcp-camoufox`.**
  `camoufox-mcp` was published on PyPI by an unrelated author in January 2026, so the name
  this project used up to 0.2.0 is not available and the rename is forced rather than
  cosmetic. The commands are now `mcp-camoufox` and `mcp-camoufox-daemon`, with no alias:
  an existing MCP client config naming `camoufox-mcp` stops working and needs 1 line
  changed. The on-disk paths deliberately did NOT move: the data directory is still
  `camoufox-mcp`, so every existing profile and its logins keep working. That mismatch
  between the package name and the directory name is intentional.
- **The tool surface costs 37% fewer tokens at session start.** Doctrine that was repeated
  in 27 docstrings, uid lifetime, the observe modes, the selector syntax, profile isolation
  and the error contract, is now stated once in the server instructions. Measured on the
  serialised `tools/list` payload: 38,843 characters before this release, 22,263 after,
  about 10,800 tokens down to about 6,200. Tool descriptions alone fell 79%. Nothing
  documented was dropped: what left a docstring reappears in a parameter description or in
  the instructions. `tests/payload_baseline.json` records the number and a test fails when
  it grows past the margin, because that number had never been measured and was how it got
  to 38,843 unnoticed.
- The server instructions now teach the 5 behaviours the usage data showed were missing:
  1 profile per conversation named for the work, closing tabs (`close_page` had 0 calls
  against 7 `new_page`), `observe` to collapse a round trip (ignored on 70% of actions),
  reaching for a tool before `evaluate` (31.6% of all calls), and preferring a snapshot to
  a screenshot (images outnumbered snapshots 2.3 to 1, for 751,062 estimated image tokens).
- Camoufox moves to 0.5.4 and Playwright to 1.60. The previous bound was believed to hold
  the browser on Firefox 135; it never did, because the launcher resolves the newest
  browser release matching a release-ordinal range rather than a Firefox version. What the
  upgrade actually buys is the Python half: the guard against the `new_page()` deadlock
  under a spoofed window, which is exactly how this server launches, plus speech-voice
  spoofing, architecture and screen-geometry fixes, media-device defaults and fingerprint
  presets. Playwright 1.61 is excluded deliberately: it sends a viewport field the bundled
  protocol schema does not know, which is the failure that first put these 2 pins in
  lockstep.
- The browser build is pinned with `CAMOUFOX_BROWSER_VERSION` instead of following
  whatever the upstream project published last. A launcher silently moving from one
  Firefox major to another underneath a running install is the same class of incident the
  Playwright bound exists to prevent.
- Each browser launch gets its own environment, so `CAMOUFOX_HEADLESS=virtual` no longer
  repoints the display for every other session in the process. A visible session created
  after a virtual one used to inherit the throwaway 1x1 display.
- The daemon control socket moved from the data directory to the runtime directory, with a
  digest of the data directory in its name. A Unix socket path is capped near 108 bytes, so
  a long data directory made the daemon unbindable with an opaque error; the digest keeps 2
  configurations from meeting on 1 channel now that the path no longer contains the data
  directory. A running daemon records the address it bound so discovery still works when 2
  processes disagree about the runtime directory. The length is validated at bind time and
  raises an error naming the limit. Windows is unaffected.
- The daemon proxy re-checks health on a request failure and respawns once, with a bounded
  retry, so a daemon that dies mid-conversation costs 1 slow call instead of every call
  that follows. Live sessions are gone either way, and the error says so.
- An advert is never removed without proving it belongs to the daemon being shut down. A
  session landing between the health probe and the shutdown call used to leave a live
  daemon serving with no reachable control channel and its browsers orphaned.

### Removed

5 tools retired after the measurement window closed on 8,795 real tool calls across 158
profiles and 20 days. Each entry below carries the signature, the behaviour and the
substitute, so any of them can be restored from this changelog alone without reading git
history. The reasoning, and the condition that would reopen each one, is in
[decisions.md](decisions.md).

- `drag(profile, from_uid, to_uid)`, 0 calls. Resolved both centres and drove
  `mouse.move` / `mouse.down` / `mouse.move` / `mouse.up`, returning
  `Dragged <tag> to <tag>`. Substitute: `evaluate` dispatching the drag event sequence
  the page actually listens for. A synthetic pointer drag rarely satisfies a real
  drag-and-drop implementation anyway, which is part of why nobody reached for it.
- `go_forward(profile, timeout=30000)`, 0 calls. Re-navigated to the next URL on the
  per-tab history stack, returning `Went forward to <url>` or an error when there was
  nothing ahead. Substitute: `navigate` with the URL. The stack was fed only by
  `navigate`, so forward could only ever replay a URL the agent had itself supplied.
  `go_back` stays, at 15 calls, and is the natural way out of a wrong click.
- `hover(profile, uid)`, 1 call. Resolved the element centre and issued `mouse.move`,
  returning `Hovered <tag> at (x, y)`. Substitute: `evaluate` dispatching a `mouseover`
  event, or `click` where the menu also opens on click. This is the one whose removal is
  least obvious, since a hover-only menu has no clean substitute.
- `performance_summary(profile)`, 0 calls. Read W3C Navigation and Resource Timing for
  the active tab and formatted a report: DNS, TCP, TLS, TTFB, DOM content loaded, load
  event, plus the 10 largest resources by transfer size. Substitute: `evaluate` over
  `performance.getEntriesByType("navigation")` and `("resource")`. Only the formatting
  was ours.
- `type_text(profile, text, delay=0, press_enter=False)`, 7 calls. Typed into whatever
  had focus using `keyboard.type`, optionally pressing Enter, returning
  `Typed <n> chars`. Substitute: `fill`, which targets explicitly and is far more used at
  103 calls, combined with `press_key` at 903. Typing into an implicit target depends on
  focus state the agent cannot see, which is the less reliable pattern.

`Page.forward_url()` was deleted with `go_forward`, its only caller.

### Fixed

- A uid carried to another tab, or across a navigation, used to resolve to a different
  element and report success. Each document now numbers from its own block, so a foreign
  uid is absent rather than valid-but-wrong and raises the stale-uid error. This was the
  same silent-wrong-element failure the release set out to remove, surviving in another
  dimension, and it was found by an independent revalidation rather than by the suite.
- A daemon killed while a request was in flight wedged the conversation with no timeout to
  rescue it, because nothing raises when a response simply never arrives. The proxy now
  watches outstanding requests and cancels only on proof of death, confirmed twice. A
  timeout is deliberately not proof: a cold browser launch can block the daemon longer than
  a probe, and cancelling a healthy call is worse than waiting for a slow one.
- Accessible names no longer fold a control's own data into its name (a label wrapping a
  select rendered as the label text followed by every option), and an icon control now
  takes its name from the image's alternative text instead of having none.
- `get_element(prop="box")` scrolls its target into view before measuring, so the
  coordinates it hands to `click_at` reach the element instead of pointing below the fold.
- `get_element` with a limit above 1 no longer discards every good match because 1 match
  does not support the property.
- `find(exact=True)` compares against the real accessible name instead of re-parsing its
  own rendered output, which returned the wrong element for a name ending in parentheses.
- An observed action that navigates no longer returns 2 contradictory page lines with a
  uid tree belonging to the document that just died.
- A pinned browser build is re-asserted as active on startup instead of only during the
  24 hour update check, so a pinned but inactive install can no longer spoof a Firefox
  version that is not the one running.

- `TypeError: function takes exactly 5 arguments (1 given)`, the most frequent error in
  real usage at 133 occurrences across 9 tools. The network monitor read
  `request.post_data`, which Playwright implements as a strict utf-8 decode of the raw
  body, so any page posting a binary body raised `UnicodeDecodeError` inside Playwright's
  event dispatch. Playwright stashes such an error on the connection and re-raises it on
  the next API call, where it rebuilds the exception with a single argument, and
  `UnicodeDecodeError` needs 5. The result landed on an unrelated tool, before any I/O,
  with no traceback anywhere. The body is now read from the raw buffer and decoded
  defensively, and a binary body is reported as its byte count.
- Unexpected exception types now leave a full traceback in the server log while the tool
  result stays exactly 1 line. This covers the tool wrapper and the observation path, the
  latter of which had been hiding a failure behind an `ok: true` record.
- Browser launch failures under `CAMOUFOX_HEADLESS=virtual`. Camoufox 0.4.11 guessed an
  Xvfb display number in userspace, started the server and returned without waiting for
  it to be ready, leaving the lock file behind on teardown. 0.5.4 lets Xvfb pick the
  display atomically and report back, with a deadline and a hard kill. Combined with the
  per-launch environment fix below, this closes the 21 launch failures recorded over 6
  separate days.

### Security

- Profile names are validated before they reach a disk path. A name was previously taken
  verbatim, so `../../pwned` wrote the profile directory and the telemetry log 2 levels
  above the data root, an absolute name wrote wherever it pointed, and a name of `..`
  resolved the profile directory to the data root itself, which was then handed to Firefox
  as a profile directory containing every other profile. A name must now match
  `[A-Za-z0-9][A-Za-z0-9._-]{0,63}`, checked on both paths that consume it, because the
  tool wrapper logs even a call the session layer has just rejected. Nothing is silently
  sanitised: an agent that asks for a bad name gets a one-line error saying what is
  allowed, never a different profile than the one it asked for.

## [0.2.0] - 2026-08-04

Windows support, and a documentation set worth reading.

### Added

- Windows support for both the stdio server and the optional daemon. The daemon
  control channel is now platform-abstracted: a Unix domain socket on POSIX, and a
  `127.0.0.1` loopback socket guarded by a per-daemon bearer token on Windows.
- `snapshot` surfaces a form control's associated `<label for>` text as `label=<text>`.
  Without it, a `<select>` or an input with no `name` and no `placeholder` could not be
  targeted by its visible name, which is how most real forms are written.
- Documentation in `docs/`, one page per task: getting started, profiles, anti-bot,
  isolation, tools, configuration, daemon, telemetry, architecture and decisions, plus
  contributing guidelines and this changelog. Issue templates for bug reports and for
  sites that still block the browser.
- `CAMOUFOX_HUMANIZE`, which takes a duration in seconds, enables Camoufox's humanised
  mouse movement.
- Every test is bounded by `pytest-timeout`, so a browser dying mid-call fails the run
  instead of hanging it forever.

### Changed

- The humanised cursor is now opt-in and off by default. With it enabled, Firefox
  intermittently stops answering the Juggler protocol part-way through a mouse event
  while the process stays alive, so the pending click never returns. Every E2E run with
  it on froze at a random test; every run without it passed the whole suite.
- `CAMOUFOX_HEADLESS=virtual` is rejected at launch on Windows and macOS. Xvfb does not
  exist there, so use `true` instead.

### Fixed

- `fill` on a `<select>` now picks the matching option instead of typing into it. It
  matches on option value, then on visible label, then case-insensitively, and lists the
  available options when nothing matches. Typing relied on Firefox type-ahead matching,
  which silently selected the wrong option whenever the value was not a unique prefix.
- The daemon proxy is imported lazily, so the server starts on Windows.
- The daemon bearer token is compared as bytes.
- `humanize` reaches Camoufox as a float. Python's `bool` subclasses `int`, so passing
  `True` sent `humanize:maxTime = true`, which Firefox rejects as "not a double".

## [0.1.1] - 2026-08-03

### Added

- E2E coverage for several profiles driven simultaneously from one process.

## [0.1.0] - 2026-07-17

First usable release: a FastMCP stdio server exposing 30 browser-automation tools
backed by Camoufox, with per-profile session isolation.

### Added

- 30 tools covering navigation, tabs, inspection, interaction, scripting, network,
  console and performance. Every tool takes a mandatory `profile` argument.
- Per-profile session manager: a session is created lazily on first use, backed by a
  persistent on-disk Camoufox context and a cross-process lock, so 2 conversations
  never share a browser by accident.
- UID snapshot system: `snapshot` walks the visible DOM with ARIA heuristics and stamps `eN` uids on
  interactive elements, which the interaction tools then target.
- Optional shared daemon (`CAMOUFOX_DAEMON=true`) so several conversations can share
  one set of browsers through a thin stdio proxy. Off by default, and the default path
  is unchanged when it is off.
- Per-profile JSONL telemetry with measurable records: result sizes, image token
  estimates for screenshots, and `evaluate` intent buckets.
- `observe` on `click`, `click_at`, `fill` and `navigate`, which appends a post-action
  snapshot or text dump to the result and saves a round trip.
- `screenshot` downscaling through `max_width`, which returns the coordinate multiplier
  alongside the image.
- Env-driven configuration: headless mode, proxy with GeoIP, fingerprint OS, viewport,
  locale, data directory, addons, auto-update.
- Throttled, non-blocking, fail-open auto-update of the browser binary and GeoIP
  database. Only a cold install blocks startup.
- Full E2E suite against a real Camoufox browser and a local Flask server. Nothing
  browser-side is mocked and no internet access is needed.

### Changed

- `scroll` moves the viewport with `window.scrollBy` instead of `mouse.wheel`, which is
  inert on headless Firefox.
- Tool errors render as a single line. The Playwright call log tail is stripped and
  newlines are folded.
- `camoufox` and `playwright` are version-bounded together. An unbounded transitive
  Playwright once drifted ahead of the installed browser binary's protocol schema and
  every launch failed.

### Fixed

- Profile directories are created owner-only.

### Removed

- The S3 profile sync stack. Profiles are local-disk only.

[0.9.1]: https://github.com/agelyhq/mcp-camoufox/compare/v0.9.0...v0.9.1
[0.9.0]: https://github.com/agelyhq/mcp-camoufox/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/agelyhq/mcp-camoufox/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/agelyhq/mcp-camoufox/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/agelyhq/mcp-camoufox/compare/v0.5.1...v0.6.0
[0.5.1]: https://github.com/agelyhq/mcp-camoufox/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/agelyhq/mcp-camoufox/compare/v0.4.5...v0.5.0
[0.4.5]: https://github.com/agelyhq/mcp-camoufox/compare/v0.4.4...v0.4.5
[0.4.4]: https://github.com/agelyhq/mcp-camoufox/compare/v0.4.3...v0.4.4
[0.4.3]: https://github.com/agelyhq/mcp-camoufox/compare/v0.4.2...v0.4.3
[0.4.2]: https://github.com/agelyhq/mcp-camoufox/compare/v0.4.1...v0.4.2
[0.4.1]: https://github.com/agelyhq/mcp-camoufox/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/agelyhq/mcp-camoufox/compare/v0.3.5...v0.4.0
[0.3.5]: https://github.com/agelyhq/mcp-camoufox/compare/v0.3.4...v0.3.5
[0.3.4]: https://github.com/agelyhq/mcp-camoufox/compare/v0.3.0...v0.3.4
[0.3.0]: https://github.com/agelyhq/mcp-camoufox/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/agelyhq/mcp-camoufox/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/agelyhq/mcp-camoufox/releases/tag/v0.1.1
[0.1.0]: https://github.com/agelyhq/mcp-camoufox/tree/1798b33940fd8d0c51c3491db2d98f6d5a79b8a2
