# 🏗️ Architecture

A FastMCP stdio server. An MCP client spawns it as a subprocess and talks JSON-RPC
over stdin and stdout. It is never a network service.

```
src/camoufox_mcp/
  server.py            entry point: logging setup and main()
  bootstrap.py         composition root: server name, instructions, dependencies, lifespan
  background.py        start and stop of the lifespan's tasks over the sessions: the idle
                       reaper and the profile sweeper
  config.py            the only module that reads os.environ; frozen ServerConfig
  proxy_url.py         both directions of a proxy URL: parsing and redaction, in 1 place
  session_defaults.py  frozen dataclass of per-session creation options
  updater/             throttled, non-blocking, fail-open auto-update: startup (the cold
                       install, the pin, the refresh), builds (what is on disk, offline),
                       child (spawns the fetch in a subprocess), fetch (that subprocess's
                       entry), errors
  telemetry.py         per-profile JSONL logger (+ telemetry_intent.py for evaluate)
  profile_name.py      the filename-safe rule, imported by both consumers of a name
  deadlines.py         bounded(): the one way to await a Playwright call under a clock
  sessions/            SessionManager, Session, launch kwargs, browser_start (the one
                       place a browser is started), init_options (the frozen
                       SessionInitOptions), addons (fetching and unpacking extra
                       add-ons), addons_root (the temporary folder they are unpacked
                       in, deleted with its browser or by the next server), page_book (PageBook, the tab list), Page, monitors,
                       the log both monitors are built from, teardown, stdio silencing,
                       launch_locks (per-profile, dropped once unused), activity
                       (per-profile last use and in-flight calls), idle_closes (the
                       note and creation options an idle close owes the relaunch) and
                       idle_reaper (the task closing idle profiles, started by the
                       lifespan in both modes); retention: profile_lock (the
                       cross-process lock, 1 spelling), retention_store (each profile's
                       stored retention and last-use stamp, profile_meta/<name>.json),
                       profile_trash (rename into profiles/.trash, then bounded
                       removal), retention_policy (the pure due rule),
                       profile_retention (the guarded review and deletion),
                       close_outcome (what a close did to the data on disk) and
                       profile_sweeper (the hourly task); the opt-in captcha solver:
                       capmonster_refresh (the 24h check), capmonster_cache (fetch, keep,
                       refuse), capmonster_patches (the edits, all or none),
                       capmonster_settings (the keyed copy), capmonster_check over
                       capmonster_probe (a real browser proving a page can neither
                       learn the key nor have it sent elsewhere), capmonster_verdicts (what each check found) and
                       capmonster_addon (the launch seam)
  dom/                 element identity: page_protocol (the page shapes dom/ accepts),
                       registry (the handle), identity, capture, markup (the
                       selector-scoped html/text read), reads (one per element
                       property), pure_read (the retry rule shared by every read with
                       no side effect to replay), actions (fill), pointer (the
                       bounded pointer click, unconfirmed past its budget), guarded_typing,
                       waiting (the poll), scripting, errors, source;
                       upload (the set_files pipeline and its size ceiling) over
                       upload_path (a typed file_path to an absolute path, pure text),
                       upload_read (stat, the placeholder refusal and the bounded read
                       on a daemon thread) and upload_mime (magic bytes before mimetypes)
  dom/js/              numbered bundle concatenated in order: boot, visibility, names,
                       identity, walk, selector, query, geometry, actions, extract, ops;
                       reads/ holds the per-property read scripts (attribute, box,
                       state, style, text, value) that dom/reads.py runs.
                       Never names this project.
  tools/               one file per tool, plus _base (the @tool decorator and ToolDeps),
                       telemetry record, error rendering, observation, settled
                       observation, page line, target resolution with its per-call
                       notes, secret redaction, text helpers, _exact (find's
                       whole-value narrowing), _find_report (find's empty-result
                       report), _tabs (the tab line list_pages and list_sessions
                       share) and _idle_note (the line after an idle close)
  daemon/              optional shared daemon: proxy, spawn (spawn_windows: job
                       breakaway), lifecycle, routes, recovery,
                       the endpoint abstraction with its unix and loopback strategies
                       and the per-request resolving transport, proxy leases (lease
                       table, lease routes, lease client, the proxy's lease and its
                       heartbeat), suspend detection, socket path, identity, auth,
                       credential_gate (hides the credential tools unless the daemon
                       reports the proxy's own credential digest)
  config_daemon.py     pure parsers for the daemon variables
  config_sessions.py   pure parsers for the per-session variables: idle TTL, viewport
  config_bitwarden.py  pure parser for the CAMOUFOX_BITWARDEN_* variables: accounts,
                       data root, per-account expiry, allowlist name, keyring backend
  credentials/         opt-in Bitwarden filling: secret (the Secret type, repr <secret>),
                       errors, uri_match (the 6 match types, eTLD+1 offline), bw_cli (the
                       sanitised bw call), bw_output (decoding bw's stdout, 1 fixed
                       error), items, allowlist (1 name for collections and
                       folders), keystore (the OS keyring), session_keys (unlock time,
                       expiry, data dir), sync (bw sync, throttled per account), totp
                       (the code generated last, with room left in its period), vault,
                       factory (the composition), cli (mcp-camoufox bitwarden ...).
                       Nothing in it caches a secret between calls.
```

`tools/list_credentials.py` and `tools/fill_credential.py` register only when
Bitwarden is configured; `tools/_credential_notes.py` carries their
telemetry `credential` field and `tools/_credential_fill.py` the domain re-check, the
field-type check and the typing through the existing fill path, where
`dom/guarded_typing.py` checks before every key that the field holds focus and the URL
still matches (the `focusHeld` store op). See [credentials.md](credentials.md).

Dependencies point inward: `tools/` uses `sessions/`, `dom/` and `credentials/`, which use
`config.py`.
Nothing points back out. `dom/` in particular must not import from `sessions/`; it
works against a small protocol (`RegistryPage`, anything owning an `.elements` store),
which is why it can be tested and reasoned about without a browser.

## 🗂️ Sessions

`SessionManager` is the only owner of live sessions. Nothing launches at startup: the
first tool call for a profile name takes a `filelock`, launches a persistent Camoufox
context at `<data_dir>/profiles/<name>/`, and keeps it until `close_session`, process
exit, or the idle reaper closing it after `CAMOUFOX_SESSION_IDLE_TTL` seconds unused
(never with a call in flight or `keep_alive`). A browser the reaper closed relaunches on
the next call with the creation options it had, and that call's result, an error
included, says the tabs were reset. Launches are serialised per profile, never
process-wide, so one cold multi-second start does not hold up the first call of every
other client. Closing is bounded at every step: a tab that stops answering Juggler is
abandoned rather than allowed to hang the shutdown behind it.

Profile directories themselves are deleted by the retention
(`sessions/profile_retention.py`, the rule in `retention_policy.py`): after every close
for a retention of `0`, and by the sweeper task at start and hourly for the rest. The
last use is the latest of the stamp in `<data_dir>/profile_meta/<name>.json` (written at
launch, close and each sweep of an open profile), the last stamp this process attempted,
kept in memory so a failed write never ages a profile, and the mtime of the profile's
telemetry log, which servers older than the retention also write. A sweep reads the
metadata unlocked and takes the profile's file lock only when it looks due or unstamped,
then re-reads under it; unreadable metadata keeps the profile untouched. A deletion holds
the profile's launch lock and its file lock, skips a profile open here or held
elsewhere, renames the directory into `<data_dir>/profiles/.trash/` (same filesystem as
the profiles, a name no profile can take) and only then removes it, off the loop and
bounded; a failure waits for the next sweep.

A profile's creation options are resolved once into the frozen `SessionInitOptions` that
`build_launch_kwargs` reads, and `block_trackers=false` is the only one of them that reaches
Camoufox as `firefox_user_prefs`: it excludes the bundled uBlock Origin — unioned with
`CAMOUFOX_BUNDLED_ADDONS`, so neither lever cancels the other — and turns Firefox's own
tracking-protection and cookie-behaviour preferences off.
Camoufox delivers those preferences twice: as `CAMOU_PREFS_<n>` environment variables its
`camoufox.cfg` applies at startup onto the default branch, then over Juggler at
`Browser.enable` onto the user branch, where a value equal to the default is dropped. So
Firefox writes none of them into `prefs.js`, and the same profile launched again without the
flag has its protections back (measured on browser 159; 152 delivered over Juggler alone and
kept them in `prefs.js`, where a profile it wrote keeps them until 1 launch on 159 with the
flag clears them all, measured).

The console and network monitors are one type twice. Both are a `PreservingLog`: a
bounded ring of the current document's entries, a second ring holding what the previous
document left behind, and a rotation driven by the tab's own navigations. Only the main
frame counts as one, since a page whose ad or captcha iframe navigates has not itself gone
anywhere, and treating that as a navigation used to empty the live ring under the agent.

Which entries a rotation retires is the monitor's decision, not the ring's, because the
commit and the requests do not share a source: the document request and the sub-resources
it leads to are announced by the browser's HTTP layer, the commit by the content process
hosting the new document. A cold session's first navigation spawns that process, so on a
loaded machine the commit lands after the page's own load-time fetch has been captured
(measured here: 50 to 380 ms after, on 5 of 6 cold navigations under CPU contention).
Retiring the whole ring then discarded requests belonging to the document the caller was
asking about, and `list_network_requests` answered "No network requests captured." for a
page whose fetch had already been answered 200. So the network monitor retires by entry
id: everything recorded after a navigation's own document request was asked for by the
document that request delivered. Only the tab's own main-frame document requests are
candidates, since Firefox announces an embed's document under the same `document`
resource type and a boundary taken from one of those lands in the middle of the current
document's life. Of the candidates the boundary is the FIRST since the last rotation, not
the latest, because a redirect chain and a navigation superseded before it committed both
leave 2 outstanding, and the commit that lands belongs to only 1 of them. A navigation
carrying no document request of the tab's own (`about:blank`, a `data:` URL, a
same-document history move) retires the whole ring, and so does every console rotation: a
message carries no evidence of its document, and needs none, since messages and commits
are both announced by the content process.

`Page.raw` is the single escape hatch to Playwright, and it is restricted to the surface
verified to leave no trace in the page: `mouse`, `keyboard`, `screenshot`, `goto` and
`wait_for_load_state`. Banned repo-wide: `locator()`, `query_selector`,
`wait_for_selector`, `wait_for_function`, every `page.<action>(selector, ...)` form, and
every `ElementHandle` action method.

The ban has 2 independent reasons, both measured rather than assumed:

- Every one of those calls dispatches `CustomEvent("__playwright_mark_target__")` onto the
  target element before acting. It bubbles, it is composed, and any page catches it with a
  single listener and no polling.
- Creating an `ElementHandle` at all instantiates Playwright's injected script. Measured:
  13 listeners on `window`, the first of them `__playwright_global_listeners_check__`, plus
  1 `MutationObserver`. Up to the 152 build that happened in the page's own realm, where a
  hooked `addEventListener` read all of it. On the 159 build the driver evaluates in an
  isolated world and the page's hooks see nothing, but the script still dispatches its
  branded event on the real `window` whenever the root element is replaced, and a page
  listening for that name receives it.

Element actions therefore go through `page.elements`, and every screenshot passes
`caret="initial"` so Playwright stops writing `caret-color: transparent` inline onto every
field before capturing.

The keyboard has 1 door of its own, `dom/keys.py`, for a reason that arrived with browser
159: it repeats a key that stays down, as an operating system does, 500 ms after the press
and then about every 30 ms until the release (juggler `PageHandler.js`, `_holdKey`). The
driver's own `keyboard.press` and `keyboard.type` send the release only once the page has
handled the press, so a keydown the page took longer than that over, a slow handler or a
busy machine, was typed again: measured with a handler busy for 700 ms, 8 presses of 8
arrived twice. `dom/keys.py` sends both halves at once. The browser forgets the held key
the moment it receives the release, and still delivers the 2 in order, so the page sees 1
keydown and 1 keyup. What is left is a driver suspended between the 2 writes: a press that
took 450 ms or more is reported to the caller, `dom/plain_typing.py` or
`dom/guarded_typing.py`, which looks at the field and types the value again if it is wrong
(`tests/test_key_stall.py`, on a driver made to stall by `tests/driver_stall.js`). `fill`, `press_key` and the guarded typing of a vault fill all go
through it, and `tests/test_key_repeat.py` reads the source to keep the driver's 2 calls
out.

The same reason keeps the per-tab listeners to `dialog` and `domcontentloaded`, plus the
console and network monitors. A `filechooser` subscription would make a page-driven
`input.click()` inert, but the driver carries that event as an `ElementHandle` for the
input, and building one leaves exactly the second footprint above whatever the Python
handler does. So there is no subscription: a click on a site's "Add media" button opens the
native dialog on a visible window and is a silent no-op in headless, and `upload_file`
reaches the input instead, by `selector="input[type=file]"` bound without the visibility
gate. The measurement and the argument are in `docs/decisions.md`;
`tests/test_driver_footprint.py` fails if the subscription returns under any spelling: the
event name, the `expect_file_chooser` wait, or a `Page.raw` access outside the five
attributes the invariant allows.

Tools never touch Playwright any other way, and never return a raw Playwright object.

## 🌍 Two JavaScript worlds

From the 159 build the browser evaluates what the driver sends in a world of its own: a
sandbox whose prototype is the page's window, reading the DOM through Xray wrappers
(juggler `FrameTree.js`, `_createIsolatedContext`). The page cannot reach what runs there,
and nothing the page did to its own JavaScript shows from there: no global it defined, no
top-level `const`, no prototype it replaced. Up to the 152 build the driver evaluated in
the page's own world and none of this section applied.

Which world a script runs in is decided by whose script it is, never by convenience:

- **Ours runs in the driver's world.** `Page.evaluate`, the element store and its bundle
  (`dom/js/`), and the element reads (`dom/js/reads/`) are compiled there, so a page that
  replaced a built-in or a DOM accessor is not called by any of them.
- **A caller's runs in the page's world.** The script of `evaluate` and both expressions
  of `wait_for` are about the page's state (`window.__appReady === true`, a data layer),
  which the driver's world reads as `undefined` without an error.

A caller's script gets there by 2 routes, because the browser's own cannot carry a handle:

- Without uids, `Page.evaluate_in_page` sends it with Camoufox's `mw:` prefix, which a
  browser launched with `main_world_eval` evaluates in the page's own global. The prefix
  is not sent bare: the browser awaits the result through the value's own `then`, so on a
  page that replaced `Promise.prototype.then` (zone.js does, on every Angular site) an
  async script came back as the serialized wrapper and a rejection as no error. The
  runner in `sessions/page_world.py` awaits the value itself and hands back a native
  promise.
- With uids, the element store compiles the caller's function with the page's own
  `Function`, reached through the Xray waiver at that call and no earlier
  (`pageFunction` in `dom/js/70_ops.js`): the boot table reads no property of the page's
  global, so a page accessor on `window.Function` neither sees a boot nor can throw one
  down (`tests/test_page_function_trap.py`). It then calls the function with its own
  elements. The result is the page's and is serialized from the driver's
  world, where a DOM object of the page's passes no `instanceof`: the store looks it over
  first through the engine's own view of each object, and answers a result holding a
  node, the document or the window with the marker and the path to it.

A page's Content-Security-Policy binds neither route: the driver lifts it for the length of
its own call, measured under `script-src 'nonce-...'` without `'unsafe-eval'`
(`tests/test_evaluate_page_world.py`).

The split binds the tests too. A test that instruments our own code (wraps a built-in
before the bundle captures it, counts the calls the store makes) installs and reads its
hook through `tests/helpers.py:evaluate_in_driver_world`, which reaches the live session
by `deps.sessions`: the `evaluate` tool addresses the page's world, which never sees a
call of ours. Measured on 159.0-beta.43 before that change, the overlay and query-pass
counters of `tests/test_intercept.py` and `tests/test_selector_branches.py` read 0.

## 🏷️ The uid system

`snapshot` walks the visible DOM with ARIA-aware heuristics (roles, `aria-label`,
`<label for>`, computed accessible names) and mints an `eN` uid for every interactive
element. It is a DOM traversal, not the browser's own accessibility tree, and it covers
the top document only, so iframes and shadow roots are out of reach today.

**Nothing is written to the page.** The uid table is a plain JavaScript object living in
the tab's own heap, created once per document and reachable only through a single
`JSHandle` held on the Python side. Its remote type is `object` and never `node`, which is
precisely what keeps Playwright's injected script out of the page. It holds a map from uid
to a `WeakRef`, with a `WeakMap` from element back to uid as the identity index, so
nothing we do pins a removed node in memory.

A uid therefore names an **element**, not a position. An element still present in the next
capture keeps the uid it already had, whatever moved around it, and the counter only ever
goes up so a retired number is never reissued. Because the table dies with its execution
context, a cross-document navigation renumbers for free, while a same-document history
change preserves every uid. That is the only renumbering, and it needs no navigation hook.

The price is that uid numbers carry no document-order meaning: a capture can legitimately
render `e0 e1 e57 e2`. Recovering ordering would mean renumbering, which is exactly the
recycling bug this design exists to remove.

A uid that no longer resolves produces exactly:

```
Error: ValueError: unknown or stale uid 'e12'; take a new snapshot
```

That covers an unknown or malformed uid, a detached element, a table rebuilt by
navigation, and a dead execution context. A closed tab is a different thing and stays
`TargetClosedError`: telling an agent to re-snapshot a browser that is gone would be an
unbounded retry loop.

Selectors are resolved by our own engine rather than Playwright's, for the same reason:
plain CSS through the browser's native `querySelectorAll`, plus 2 extensions,
`:has-text("...")` and `text=...`, which together covered every non-CSS selector in the
measurement window. A selector list is resolved per comma branch and unioned in document
order, so `.a, .b:has-text("x")` means what it reads as. Any other special syntax raises
an error naming what is supported, rather than silently matching nothing. Note the engine
prefixes are refused only at the start of a selector, so `[role="button"]` and
`[data-testid="x"]` are ordinary CSS and work.

## 🧰 Tools

One public tool per file. Each file exports `register(mcp, deps)` and registers exactly
one handler through the `@tool` decorator. `tools/__init__.py` discovers modules with
`pkgutil` and calls each `register`, so there is no hardcoded list, and 2 people
adding tools in parallel never conflict over an index file.

`deps` is a frozen dataclass (`config`, `sessions`, `telemetry`, plus the optional
`credentials` vault the Bitwarden feature needs) injected at registration through a
closure. Tools do not reach into the lifespan context for it.

Tools never raise. The `@tool` wrapper converts every exception into a one-line
`Error: <Type>: <message>`, stripping Playwright's call-log tail and folding newlines.
A tool body is therefore pure happy path returning a string. It also emits the
telemetry record, which is why no tool logs by hand.

The wrapper binds the call's arguments once and does everything that depends on the
tool's own name from there: the post-action observation an `observe` argument asked
for, then the `[page]` line. A body that appended either would restate a name the
wrapper already knows, which is how the two drift apart. A tool that needs more in its
telemetry record declares it at registration (`@tool(mcp, deps, analytics=...)`)
instead of the wrapper testing for it. A hook runs after the body has returned and is
handed the bound arguments, so one reporting on something the body produced — which
element a click resolved — reads it from the call's own scratch list
(`tools/_target_notes.py`), opened and discarded by the wrapper around every call. Each
hook is meant to be total, and the wrapper does not take that on trust: it runs inside
the `finally` that writes the record, where a raise would escape the tool, so a failing
hook costs its own fields and a debug line, never the call.

## 🔄 Startup and auto-update

Fail-open and non-blocking. `ensure_browser_present` blocks only on a cold install with
nothing to stand in: when the pinned build is absent but an older supported one is
installed, the start runs on that one, logs both names, and the refresh fetches the pin.
Never a newer one, since a profile a build has opened refuses every older build. The
version check and refresh run in a background task, throttled to once per 24 hours
through a stamp file that only a completed refresh writes, except while the configured
build is missing, so concurrent server starts never queue behind a GitHub request and a
network failure never prevents startup. The start also names any bundled addon folder
the launch build lacks (a 152 build under camoufox 0.5.9 has no `addons/UBO`).

Every launch names its build (`updater/builds.py:launch_build`): the pin, the build
standing in for it, or under `latest` the newest installed. Unnamed, camoufox 0.5.9
launches, and downloads if missing, the build its release is stamped with
(158.0.1-beta.41), whatever is active. For the same reason the fetch child resolves
`latest` itself, to the newest build offered for the platform, and installs it by name.

Every fetch runs in a child process: `python -m camoufox_mcp.updater.fetch <browser|geoip>`,
spawned with a copy of the environment (`ServerConfig.child_env`) so it re-derives the same
config, its stdin and stdout on the null device and a bounded tail of its stderr kept as
the failure message, which the parent appends to the server log. Camoufox reports download
progress with plain `print` and rich against the live process streams, and this process
never assigns `sys.stdout` or `sys.stderr`: a redirect is process-global whichever thread
enters it, and fastmcp 4 suspends between our lifespan's `yield` and the stdio transport's
claim on fd 1, so a refresh that swapped the streams in that window handed the transport a
`StringIO` and the server died before its first reply. The parent keeps the local half:
reading the `browsers/` tree, activating the build launches select (a config write), the
stamp.
Cancelling the refresh at shutdown terminates the child under a deadline, so a black-holed
download never holds the exit; that wait keeps draining stderr, because asyncio resolves
`Process.wait()` only once every pipe has reported EOF, and a `StreamReader` paused on an
unread backlog never sees one (`tests/test_fetch_child.py` drives the real child
into that backlog). The only remaining stream swap is `sessions/quiet.py`,
around a browser launch, which is safe because the transport holds its own handle on fd 1
before any session can exist; `scripts/check_no_stream_swaps.py`, run by `make lint`,
guards both facts.

## 🧪 Testing

Full scenarios through the MCP surface, not unit tests of internals. What takes 2 processes
(a profile another server holds, a sweep, an old daemon) runs the real entry point over stdio
(`tests/stdio_server.py`), and `bitwarden unlock` runs on a pseudo-terminal
(`tests/terminal.py`). `tests/test_profile_cleanup_safety.py` holds the rule that a cleanup
never deletes a profile in use, nor anything that is not a profile. 3 files are exceptions:

- `tests/test_credentials_uri_match.py` tests alone the function that decides where a password
  may be typed.
- `tests/test_retention_sessions.py` guards the deletion of profiles from disk, which cannot be
  undone and takes the logins with it: an open profile is never deleted, and doubt keeps it.
- `tests/test_idle_reaper_logic.py` guards the automatic close of idle browsers: never during a
  call, never because the machine was suspended, and a launch racing a close succeeds.

The last 2 drive a real browser through `SessionManager` on fake clocks (`tests/fake_clocks.py`),
because days of disuse and a suspend are out of reach of a real-time test.

A few tests still reach inside, because no scenario shows what they check: which
browser a blank version selects (`test_config.py`), the release of element-store handles (`test_lifecycle.py`),
the upload read budget (`test_upload_read.py`), the shutdown race and the watchdog's probes
(`test_daemon_recovery.py`), the Windows shell and spawn flags
(`test_credentials_bw_process.py`), and the checks that read the source
(`test_driver_footprint.py`, `test_key_repeat.py`, `test_page_context.py`).

2 helpers stand in for what a test cannot wait for or reach: `tests/driver_stall.py` suspends
the driver in the middle of a key press, and `tests/local_proxy.py` is a proxy that also
answers the exit address lookup, so a launch behind a proxy runs offline. Only a failed
test keeps its folder, with its browser profile: a full run used to keep 17 GB.

Nothing on GitHub runs the suite: run `make lint test test-oldest test-latest` before
tagging a release. The suite runs an
in-memory `fastmcp.Client` against the real tool set, a real Camoufox browser, and a
local Flask server serving `tests/templates/*.html`. Nothing browser-side is mocked
and no internet access is needed.
`tests/templates/composer.html` is the LinkedIn-shaped upload page (hidden, transparent
and form-wrapped file inputs behind buttons calling `input.click()`), and
`tests/upload_helpers.py` holds the echo assertions `test_upload.py`,
`test_upload_path.py` (every path shape with a POSIX equivalent, through the tool) and
`test_upload_read.py` (the disk refusals after a passing `stat`, `READ_TIMEOUT` included)
share. The Windows-only path rules have no test: check them on Windows after a change to
`dom/upload_path.py`.

The suite's browsers hold no bundled extension unless a test asks for one
(`tests/helpers.py:isolate_camoufox_env`, which sets `CAMOUFOX_BUNDLED_ADDONS=false` where
the product's default is `true`). uBlock Origin holds every request of a tab for the first
seconds after each launch ([tools.md](tools.md) has the measurements), and a suite that
launches a browser per test and asserts on its second request would be timing that
extension rather than this server. `tests/test_block_trackers.py` and the control arm of
`tests/test_no_markers.py` are about the extension: they ask for it by name and wait for
it by appearance. `CAMOUFOX_BUNDLED_ADDONS=true make test` runs everything with it.

Every test is bounded by `pytest-timeout` at 180 seconds, using the thread method
because Windows has no `SIGALRM`. Without it, a browser dying mid-call leaves the
in-flight request waiting for a reply that never comes and the run hangs forever
instead of failing.

## 📏 Constraints

- Files stay under 300 lines. Over that, split along a domain boundary.
- `from __future__ import annotations` at the top of every module.
- Typed errors with useful messages. Nothing swallowed silently.
