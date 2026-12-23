# 🧭 Decisions

Things this project will not do, and why. Most of these come up as "why not just
add X", so the reasoning lives here instead of being re-litigated in every issue.

## Firefox, not Chrome

Chrome-based automation is easier to build (CDP is a richer protocol than Firefox's
Juggler) and it covers a larger share of real browsing. We still picked Firefox,
because the whole point of the project is the part Chrome cannot give us: Camoufox
patches the browser at the C++ level so the fingerprint is coherent before any page
script runs. A Chrome-based server can inject JS to hide `navigator.webdriver`, but
the injection itself is detectable, and the sites we care about detect it.

Practical consequence: sites that genuinely require Chrome will not work here. In
several months of daily use that has not been a problem, but it is a real trade-off,
not a detail.

## No CDP-only capabilities

These are asked for from time to time and will never exist here, because they are V8 or
CDP features with no Firefox equivalent:

- Heap snapshots (`take_heapsnapshot`): V8-specific memory profiling.
- Chrome performance tracing (`performance_start_trace`, `performance_stop_trace`,
  `performance_analyze_insight`): the CDP trace format does not exist on Firefox, and
  there is no equivalent. This project shipped `performance_summary` for a while as a
  W3C Navigation and Resource Timing report, which is a different and much smaller thing
  than a trace, and it was called 0 times in 8,795 calls. It was removed in 0.3.0. Those
  APIs are still in the page, so `evaluate` reaches them in 1 expression on the rare
  occasion anyone wants them.
- Lighthouse audits: built on Chrome's CDP auditing pipeline.
- Screencast, CPU throttling, device emulation presets: CDP session features with no
  Playwright/Firefox equivalent worth faking.

Emulating these badly would be worse than not having them.

## No `resize_page` or `emulate`

These are the last 2 capabilities a CDP-based server offers that this one does not, once
the V8 and CDP-only ones above are set aside. They will not be implemented as specified.

Camoufox has no equivalent primitive. Window resize is deliberately blocked, and
Playwright's `set_viewport_size` on Firefox moves the content viewport while
`screen.width` and `screen.height` stay at the launch fingerprint. That reintroduces
exactly the viewport-versus-screen mismatch that Camoufox's launch-time coherence
exists to prevent, which is to say it makes the browser detectable again.

The real motivation behind `resize_page` was cutting image tokens, and that is already
served at creation time through `CAMOUFOX_VIEWPORT` or the `viewport_width` and
`viewport_height` arguments of `navigate`.

If this is ever revisited, any viewport lever must be creation-only (rejected on an
active profile) and shrink-only within the launch-fingerprinted screen. Never a live
CDP-style resize.

## 5 tools removed after the measurement

The telemetry work of July 2026 existed to answer one question: which tools does an agent
actually reach for. The window closed on **8,795 real tool calls across 158 profiles over
20 days**, and it settled it.

Removed in 0.3.0: `drag` (0 calls), `go_forward` (0), `performance_summary` (0),
`hover` (1), `type_text` (7).

The earlier argument for keeping everything was that MCP schemas sit in the prompt-cached
prefix, so a wide surface is nearly free. That is still true, and it is still not the
reason these went. A tool an agent never calls is not a cost problem, it is a signal that
the capability is unreachable, already covered, or imaginary. 3 of them were called 0
times in 20 days of daily real use. Keeping them means maintaining, testing and
documenting behaviour that nothing exercises, which is how a surface rots without anyone
noticing.

What did not go, and why the same argument does not reach it: `handle_dialog` and
`upload_file` also see little use, but neither has an `evaluate` fallback, so removing
them removes the capability outright. Low usage justifies removal only when the capability
survives elsewhere. `close_page` sees 0 calls, and that is the problem rather than the
justification: agents open tabs and never close them, so the fix is to teach the practice
in the server instructions. `list_sessions` is a diagnostic for the human, not a workflow
tool for the agent, so agent call counts are the wrong measure for it.

Each removal carries the condition that would reopen it:

- `drag`: a blocked-site report showing a pointer-drag control with no keyboard path, a
  slider captcha being the obvious case. That sits squarely on the anti-detection thesis
  and would justify a real-mouse drag rather than a synthetic one.
- `go_forward`: only if back and forward ever become real Firefox session history. Today
  the stack is a per-tab list fed only by `navigate`, so forward could only replay a URL
  the agent supplied itself and still holds.
- `performance_summary`: only if page-speed auditing becomes a stated use case.
- `hover`: real failures on hover-only menus with no click fallback. 1 call in 20 days
  says they are rare in practice, and this is the least obvious of the 5.
- `type_text`: a field `fill` cannot write, meaning one that reacts only to per-key events
  and that a snapshot cannot address by uid. `fill` already focuses and types key by key,
  so the gap is narrow.

Exact signatures, return formats and substitutes are in the
[changelog](CHANGELOG.md), written so any of them can be restored from that entry alone.

## Humanized cursor off by default

Camoufox can move the mouse along a human-looking path (`humanize`). It is real
anti-detection value and it is disabled by default, because it intermittently wedges the
browser and there is no recovery: synthesised mouse events are serialised on a
process-global promise chain, and each dispatch waits for an acknowledgement from the
renderer. A missed acknowledgement never arrives, the chain never advances, and every
later input event in that process queues behind it forever.

The timeline matters, because it is easy to assume this is already fixed upstream. The 2
known triggers were fixed upstream in July 2026, and our browser build carried both fixes
when we measured the freeze on 2026-08-03. So the freeze we see is the residual class, not
the triggers: upstream says as much, and tracks it as still open with no timeline. It has
also happened in production rather than only under test, where 1 `click_at` ran for
2,004,856 ms, which is 33 minutes.

**On the pinned build it does nothing.** Measured on 2026-12-23, counting the moves the page
sees for 1 `click_at`: 1 on 159.0-beta.43 with the setting or without, a full path on
158.0.1-beta.41 with it. The 159 build no longer ships the code that drew the path.
`tests/test_launch_options.py` expects that failure strictly, so it turns red the day a pinned
build honours the setting again.

Set `CAMOUFOX_HUMANIZE` to a duration in seconds if you want it and can tolerate a hang
with no timeout. When it is set, the value reaches Camoufox as a float on purpose:
Camoufox up to 0.5.4 tested `isinstance(humanize, (int, float))`, and because Python's `bool`
subclasses `int`, a bare `True` sent `humanize:maxTime = true`, which Firefox rejects as "not
a double". From 0.5.9 upstream excludes `bool` and casts the value to float itself. Our own
float conversion stays, so the guarantee does not depend on upstream.

## Camoufox and Playwright are pinned together, and so is the browser build

`pyproject.toml` bounds both (`camoufox[geoip]>=0.5.9,<0.5.10`, `playwright>=1.60,<1.61`) and
that is deliberate. An unbounded transitive Playwright once drifted ahead of the installed
Camoufox binary's Juggler schema and started emitting a `Browser.setDefaultViewport`
payload the binary rejected. Every launch failed until the binary auto-updated. It was a
cross-version protocol mismatch, not a bug in the launch code. Camoufox 0.5.9 itself
declares `playwright<1.63`, which is wider than what was measured here: the pinned build
is validated on 1.60 alone, so the upper bound stays ours until a newer one is. The
Camoufox floor is the launcher the pinned build was validated with, because the launcher
decides more than the launch: 0.5.9 reads the bundled addon from the build's own folder
and hands `firefox_user_prefs` to the build's `camoufox.cfg`, and 0.5.4 did neither.
Upstream pairs camoufox 0.5.9 with official 158.0.1-beta.41; 159.0-beta.43 is pinned past
that pairing on purpose, validated by this suite. The launcher's warning that a build
"selected explicitly ... may not be compatible" is therefore expected, is silenced during
the launch, and its advice, `camoufox set --release`, must not be followed: it would make
158 active, and the next start re-asserts 159.

The pip version does not decide which browser runs, and neither does the launcher. Left to
itself, 0.5.4 resolved the newest upstream build inside a release-ordinal range, which is
how this project silently moved from one Firefox major to another under a launcher from the
previous year, and 0.5.9 resolves the build its release is stamped with, older than ours.
So every launch names its build (`updater/builds.py:launch_build`):
`CAMOUFOX_BROWSER_VERSION` pins the build we actually test against, and `latest` is the
newest build published for the platform, resolved and installed by name by this server.
Leave it at `latest` only if you want that drift.

The ceiling on camoufox is `<0.5.10` because 0.5.11 (2026-12-13, there is no 0.5.10) is not a
patch of that launcher. It is a shim over the renamed `camoucat`, which it requires with no upper
bound, so every new camoucat release would reach users under an unchanged camoufox pin. It also
keeps its browsers in its own cache: it reads `~/.cache/camoucat` as soon as that folder exists,
and `~/.cache/camoufox` only while it does not. With `<0.6`, `uv tool install` resolved 0.5.11,
and `make test-latest` failed on every machine holding both folders, because the pinned build sat
in the one the new launcher no longer reads. Moving to `camoucat` is a migration of its own, with
its own bounds and the full suite run on it.

When bumping any of the 3, bump them consciously and re-run the full E2E suite.

## fastmcp stays below 4 until the suite is green on 4

`pyproject.toml` declares `fastmcp>=3.4.4,<4`, and the upper bound is deliberate. `uv.lock`
binds only `uv sync`; `uv tool install`, which is how users install, ignores it and resolves
the pyproject constraints fresh. With fastmcp unbounded above, that resolution shipped
fastmcp 4.0.3 / mcp 2.2.0 to users on 2026-08-31 while the lock, and so every test run,
sat on fastmcp 3.4.4 / mcp 1.26.0: an untested major reached users before it reached CI.
The bound makes the installed stack the tested one. It was introduced in the 0.4.1 commits,
but neither 0.4.0 nor 0.4.1 reached PyPI (both release runs failed the metadata check), so
0.4.2 is the first release that ships it, on fastmcp 3.4.4 / mcp 1.26.0, unchanged.

The full suite measured on fastmcp 4.0.3 / mcp 2.2.0 fails 6 tests, none environmental:

- `tests/test_daemon.py`, `tests/test_daemon_recovery.py`
  and `tests/test_daemon_socket_path.py` fail at collection: mcp 2.2.0 depends on `httpx2`
  (module `httpx2`), so `httpx` is no longer installed transitively, and
  `daemon/spawn.py`, `daemon/endpoint_loopback.py`, `daemon/recovery.py` and
  `daemon/endpoint.py` import it directly. That import was never declared in
  `pyproject.toml`; the opt-in daemon only worked because httpx 0.28.1 arrived through
  fastmcp 3.
- `tests/test_tool_payload.py::test_server_instructions_are_served` and
  `tests/test_tool_payload.py::test_the_observe_bullet_states_the_cost_not_only_the_win`
  assert on `client.initialize_result`, which the fastmcp 4 `Client` leaves `None` in its
  default `auto` mode. The wire initialize result still carries the 2,629-character
  instructions, and `client.instructions` exposes them, so the doctrine is served: the
  test reads a field the new client no longer populates.

**Follow-up, "fastmcp 4 migration"**: move the daemon's HTTP clients (including
`daemon/endpoint_resolving.py` and `daemon/lease_client.py`) to what mcp 2 ships
(or declare the client it needs, as pydantic is declared, never rely on a transitive
again), read instructions through the fastmcp 4 client API in the 2 payload tests, run the
whole suite on the new stack on 3.12 and 3.13, then raise the bound to `<5` and re-lock in
the same change. Until that lands, `make test-latest` proves the newest 3.x users get, and
`fastmcp<4` is not a pin to relax casually.

## stdio only

The client-facing transport is stdio. The server is spawned as a subprocess by an MCP
client and is never exposed on a network port.

The optional shared daemon does speak HTTP internally, but over a private Unix domain
socket on POSIX (mode `0600`, in a `0700` directory) or a token-guarded `127.0.0.1`
loopback socket on Windows. Neither is a routable service. A browser holding your
authenticated sessions is not something to put behind an HTTP listener.

## Profiles stay on local disk

No S3, no cloud sync, no profile sharing. A profile directory contains live session
cookies for every site you signed into with it. Syncing that anywhere is a security
decision the user should make with their own tools, not something this project does
by default.

## An idle profile's browser is closed

This section used to read "No session TTL": a browser stayed open until `close_session`
or the process exit, so an agent coming back to a tab found it where it left it. That
stance is superseded. Agents routinely forget `close_session`, each Camoufox costs about
1 GiB of RAM, and in daemon mode a forgotten profile lives as long as the daemon, which
never goes idle while a session is open: a profile untouched for 35 hours has been seen.

So a profile unused for `CAMOUFOX_SESSION_IDLE_TTL` seconds (default 1800, `0` turns it
off) has its browser closed with reason `idle`, and the next call relaunches it from the
same on-disk profile, cookies included. Its first result says so in 1 line, because every
tab and uid from before is gone. The rules that keep this from hurting a live agent:

- A profile with a tool call in flight is never closed, however old its last stamp.
- Time the machine spent suspended is not idleness: after a detected suspend every
  profile counts as used at the wake, as the daemon's watchdog does for its leases.
- `navigate(keep_alive=true)` at launch exempts a profile, for long-running monitoring.
  A per-profile option, not an environment list of names.
- The relaunch reuses the creation options the closed browser had, whichever tool causes
  it: the server chose that restart, so the site must not see the same cookies arrive
  from a different OS, locale or window, nor WebRTC or trackers unblocked again.

Tabs are not persisted across a relaunch. This section once added "Nothing on disk is
ever deleted", and #32 listed deleting profile directories as out of scope: both are
superseded by the next section.

The daemon's own idle TTL is unchanged: it fires only at zero active sessions, zero
in-flight requests and zero live proxy leases, so it never kills a live browser to hit a
timeout, nor leaves a connected proxy without a daemon. Closing the last idle profile is
what lets it count again.

## An unused profile directory is deleted after a retention period

Up to 0.6.0 nothing ever deleted a profile directory. Agents name a fresh profile for
almost every task, and each Firefox profile grows with its HTTP cache, storage and
session history: on 1 machine the disk filled up 3 times in November 2026, and on
2026-12-03 472 stale profiles, about 42 GB, were deleted by hand. Telling users to delete
directories themselves did not work, so the server does it.

- **The clock starts at the last use, never at creation.** A profile signed into months
  ago and used yesterday is not old. The last use is stamped by the server at launch, at
  close and by every sweep while the profile is open, so a process killed mid-use leaves a
  stamp at most 1 sweep old; it is never inferred from file mtimes, which Firefox touches
  on its own.
- **3 levels.** `0` deletes a profile as soon as its browser closes, `N` once it has gone
  `N` days unused, `-1` never. `CAMOUFOX_PROFILE_RETENTION_DAYS` sets the server default
  and `navigate(retention_days=...)` overrides it per profile.
- **The default is 2 days, not "never".** "Never" is the behaviour that filled the disks.
  2 days keeps a profile across a pause of up to 48 hours (closed on Friday at 18:00, it
  is gone at the first hourly sweep after Sunday 18:00) and still bounds the pile. The cost is
  thesis (2): a profile signed into by hand is deleted too unless it is marked `-1`, so
  every place that teaches the hand sign-in passes `retention_days=-1`.
- **`retention_days` is profile metadata, not a creation option.** It is stored, and any
  later `navigate` passing it updates it, including on an open profile: that is how an
  already signed-in profile is marked `-1` without closing it.
- **Profiles already on disk get the default too,** counted from the first sweep that sees
  them, so the earliest deletion after an upgrade is 2 days later, never at the first start.
  A server older than this one, still running on the same data dir, stamps nothing, but it
  logs every tool call to `logs/<name>.jsonl`: that log's mtime, written by the server and
  never by Firefox, counts as a use too.
- **Every doubt keeps the profile.** Metadata that cannot be read or parsed is never
  taken for absent (absent earns a stamp following the default, which would overwrite a
  `-1`): it is left untouched and the profile kept until an explicit `retention_days`
  replaces it. A use whose stamp failed to write (a full disk) still counts, from memory.
  A profile that never chose follows the most conservative of the default of the process
  that last stamped it and the sweeping process's own, so servers sharing a data dir with
  different defaults never delete what one of them keeps.
- **Deletion is guarded.** Never a profile open in this process, never one whose lock
  another process holds; only validated names directly under `profiles/`, never through
  a symlink; renamed into `profiles/.trash/` (same filesystem, a name no profile can take)
  under the profile's lock before any byte is removed, so nothing ever launches into a
  half-deleted directory. A sweep takes a profile's file lock only when it looks due or
  unstamped, so it never makes another process's launch of a kept profile fail. A failure
  is logged and retried at the next sweep, never raised into a tool call.

Out of scope: clearing only the HTTP cache of a kept profile, and resetting a stored
`retention_days` back to "follow the server default".

## Proxy leases and a stateless daemon

Up to 0.4.4 the daemon's TTL counted only requests, so it exited under proxies that were
connected but quiet (a Claude Code session idle for half an hour), and the next proxy to
start spawned a new one. Every older proxy then held a backend MCP session id the new
daemon had never issued: each call drew a 404, surfacing as "Unknown tool". 0.4.4 detected
that after the fact. The fix removes both halves at the root.

- **Leases.** Each proxy renews a lease every `CAMOUFOX_DAEMON_LEASE_INTERVAL` seconds
  (`POST /lease`) and releases it on a clean exit (`DELETE /lease/{id}`); a lease lapses
  after 3 missed intervals. The watchdog requires zero live leases, and counts its TTL from
  the moment the last one went. A proxy chooses its own lease ttl, within `[1, 900]` s, so
  proxies with different intervals share one daemon.
- **Stateless HTTP.** The daemon runs `stateless_http=True`: no `Mcp-Session-Id` exists, so
  a replaced daemon can no longer 404 a proxy. It makes no server-to-client requests, so the
  GET stream it gives up carried nothing.
- **The restart is still reported.** Statelessness makes a replacement silent, while the
  browsers it held are gone. Every renewal returns the daemon's `pid` and `started_at`, a
  change raises a notice, and the next request is failed once with the restart message
  before it is forwarded.

Kept from before: the respawn with its cooldown, the in-flight watchdog and its 2
confirmations, and the rule that no request is ever replayed. A changed instance is now
also proof of death for an in-flight request, which closes a 300 s hang when a daemon was
killed mid-request and replaced by another proxy within 2 seconds.

## No file chooser interception

A site's "Add media" button calls `input.click()` on a hidden file input, and the browser
answers with its native file dialog: a real window on a visible desktop, a silent no-op in
headless. Playwright can intercept it, and only when a client subscribes to `filechooser`
does the driver ask Juggler to. Subscribing at tab creation would make that click inert
on every OS, which is what an agent that clicked the button anyway would want.

We do not subscribe, because the interception reaches the page. To carry the event the
driver builds an `ElementHandle` for the input (`_onFileChooserOpened`, coreBundle.js:43499
at playwright 1.60), and that constructor instantiates the driver's injected script
(:16046 -> :16049): 1 `MutationObserver` and the 13-listener branded set on `window`.

Where that script lands changed with the browser. Up to the 152 build the driver evaluated
in the page's main world, so a page hooking `addEventListener` read the whole set. On the
159 build the driver evaluates in an isolated world: the page's hooks see no listener and
no observer. 1 thing still crosses. The script answers a new root element by dispatching
`__playwright_global_listeners_check__` on the real `window`, and any listener the page
registered for that name receives it. Measured on 159.0-beta.43 with a page instrumenting
its own realm: with the subscription, a page-driven `input.click()` followed by a root swap
delivers that event once; without the subscription, the same sequence delivers nothing.
It is the same footprint `tests/test_driver_footprint.py` pins for a DOM node logged to the
console. Our own handler is not involved; the script is built by the driver process, and no
client-side switch avoids it. The line numbers are bound to the pinned driver and are
refreshed on the next deliberate bump.

So the answer to that dialog is guidance and a route, not a listener: the UPLOADING block
of the server instructions says never to click the button, and `upload_file` takes
`selector="input[type=file]"`, which binds a hidden input without the visibility gate.
The recovery path an agent takes after clicking anyway, the same tab still answering and
the selector route attaching, is proved by `tests/test_upload.py`; the absence of the
subscription is read off the source by `tests/test_driver_footprint.py`. Should the driver
ever intercept the dialog without a handle, this decision is up for revisiting.

## No wait for a navigation the browser has not announced

`click`, `click_at` and `fill` return when the browser acknowledges the event, and that
acknowledgement says nothing about whether the tab is about to navigate. The first public
evidence is the tab's document request, which the browser's HTTP layer announces on its
own schedule. An action waits 200 ms for it, then for the commit: up to 10 s when an
`observe` block was asked for, 1.5 s otherwise. An `observe` block keeps looking until its
read is done: a request announced before the read starts is waited for, and one announced
during the read costs a second read. A request announced after the result is built belongs
to an action reported as staying put: no `[page]` line, and an `observe` block describing
the page being left, whose uids die with it. The move itself is not lost: the next call
reports it.

Issue #37 measured how often, on the pinned stack (camoufox 0.5.4, the 152.0.4-beta.28
build, playwright 1.60) and a machine busy with other browsers. Over 240 navigating
clicks, each the first action of a cold session, the request was seen 23 ms after the
acknowledgement at the median, 73 ms at the 90th centile, 422 ms at the 99th and 3450 ms
at worst. 5 came after the window: the read that follows it caught 1, and the other 4
were reported as staying put, their request arriving 10, 43, 499 and 1987 ms after the
result was built. All 240 did navigate. With 3 busy loops per core added, a request came
12.2 s after its click. On an idle machine it is seen after 5 to 11 ms
(`tools/_page_line.py`).

We do not lengthen the window. Every action that does not navigate pays it in full, and
no few hundred milliseconds buy back a tail measured in seconds.

We do not take the start of the navigation from the driver either, although it has it.
Juggler announces `Page.linkClicked` and `Page.navigationStarted` from the content
process: over 56 click navigations of 1 warm session on the same machine, the driver held
the second 60 ms before the request at the median, 249 ms at the 90th centile and 7564 ms
at worst. It keeps both to itself (`_onLinkClicked` and `_onNavigationStarted`,
coreBundle.js:43430 at playwright 1.60, feeding `frameRequestedNavigation`, :17220). What
reads them back is its own selector actions (`performActionPreChecks`, :20030), and those
write to the page: see "No file chooser interception". 1 public call does leak it: with a
navigation pending, `page.title()` does not ask the page and answers `""`, then
`Loading <url>` once the request is known (`_title`, :18437; measured on a page titled
"Click Test"). That is an undocumented fallback, the answer an untitled page or an open
dialog also gives, so nothing is built on it. The line numbers are bound to the pinned
driver and are refreshed on the next deliberate bump.

So a late announcement stays a deferral, and the suite is written for it: no test asserts
that a navigation wins the window. The browser tests repeat the action until its navigation
is announced in time, holding every attempt, the lost ones included, to a result that
never describes 1 page while naming another. They fail on a run of lost attempts no
waiting product was measured near (`tests/waits.py`), so a product that stopped waiting
cannot pass on 1 lucky attempt. Should the driver expose the start of a navigation on
its public surface, this decision is up for revisiting.

## uBlock Origin stays on

Camoufox adds its own addons to every browser it launches, uBlock Origin among them, and
0.3.4 added `CAMOUFOX_BUNDLED_ADDONS=false` for anyone who wants a browser without them.
The default stays `true`.

It is a real trade, so here is the losing side stated fairly. uBO writes to the page: it
inserts a `<script>` into `<head>` and removes it again, which is DOM activity we neither
version nor control. A blocked request is also an observable difference, and a site
expecting its own analytics call sees it missing. We do not own its filter lists or its
update cadence, yet its behaviour lands inside our anti-detection claim.

We keep it anyway. It is what Camoufox ships and what its fingerprinting work was tuned
against, so removing it makes this project the odd one out rather than the safe one. It
cuts a large amount of ad and tracker traffic out of `list_network_requests`, which is
noise an agent pays for in tokens on every listing. And blocking is now so common that its
absence is at least as remarkable as its presence.

It has 1 more cost, and browser 159 made it visible: uBO holds every request of a tab while
it loads its filter lists, at each launch, and on 159 that begins early enough to catch
what follows a session's first `navigate` ([tools.md](tools.md) has the measurements). We
keep the extension for the same reasons, and we do not make session creation wait for it
either, because nothing says when to stop waiting. The browser installs its addons at
window load without awaiting them (`CamoufoxWindow.sys.mjs`, `installAddons`) and reports
nothing when they are up. The driver announces a request only once extensions have
released it, so from the client a held navigation and no navigation are the same silence.
What is left is a request of our own, timed: it cannot tell a hold that has not begun from
one that is over, and the hold was measured to begin anywhere from 1 to 17 s after the
launch returned. A guess of that kind would slow every session to buy a guarantee it does
not give. The hold is documented instead, and the 2 levers below remove it.

Two levers exist for the case where a specific site disagrees, and neither weakens the
default. `CAMOUFOX_BUNDLED_ADDONS=false` is server-wide and removes only the bundled addons;
the marker test uses it, because measuring our own footprint requires a page with nobody else
writing to it: uBO's 3 mutation records were credited to us and blocked a release before that
was understood. `navigate`'s `block_trackers=false` is the per-session one, and it goes
further than uBO: alongside the same exclusion it turns off Firefox's own tracking
protection and its tracker-cookie behaviour, so a tracker keeps the cross-site identity
that removing uBO alone would not give it back. The two are unioned, never
in competition.

Three things that widening does not need, so nobody re-adds them. SafeBrowsing: Camoufox's own
`camoufox.cfg` already disables the 4 `browser.safebrowsing.*.enabled` toggles it carries —
`blockedURIs`, `downloads`, `malware`, `phishing` — on every launch, so a
`block_trackers=false` session is neither more nor less exposed there than a default one, and
we ship no pref for it. `browser.contentblocking.category`: on browser 159 `camoufox.cfg`
applies our preferences at startup onto the default branch, and the category machinery leaves
them alone — measured, the category still read `standard` at shutdown while a cross-site
cookie reached its site's own jar. And a way back: it is the next launch. Nothing reaches
`prefs.js` on 159, so a profile launched without the flag has its protections back. Browser
152 delivered over Juggler onto the user branch and kept them in `prefs.js`; a profile it
wrote that way keeps them until it is launched on 159 with the flag, which clears every one
of them (measured: 159 sets the same values as defaults first, and Firefox drops a user
value equal to the default), and is per-session from then on.

## A CapMonster version gets the key only once proven safe

As shipped (1.4.6), the extension does not keep its settings, the client key included, from the
pages it runs in, and it lets them change those settings. 0.9.0 loaded it that way. The fix had 4
parts to choose.

**Where the key lives.** Removing the leaks found would leave the key in scripts that run
beside every page, one careless line away from the next leak. Only the background script talks
to CapMonster, so it alone reads the key, from a file no page can fetch; the others read a
placeholder, which is all they need to start solving. It also downloads captcha images from
addresses a page chose, so no script reads one from the extension's own files any more, where the
key is.

**Where the key goes.** To CapMonster's own addresses alone. Removing the listeners that take
orders from pages is not enough: a profile may hold an address written under 0.9.0, so the
background script believes the stored one only when it is CapMonster's enterprise address.

**What an update may do.** The extension still follows addons.mozilla.org, because a pinned
version stops solving as sites change. But an update is unread code, so 2 conditions stand
before it gets the key: every edit in `sessions/capmonster_patches.py` applies exactly, and
a page in a throwaway browser with no network, given a made-up key, learns neither that key nor
the settings around it, though it orders the solver to send its solves there and shows it a
captcha (`sessions/capmonster_check.py`). Failing either refuses the version for
good, and the last safe one stays. A check that cannot conclude is not trusted, and is retried
after an hour. A bundle is stored under the revision of the edits that prepared it, so
changing an edit or the check means bumping `PATCH_REVISION`: every cached bundle is then
prepared again.

**What the user sees.** With no safe version the browser starts without the solver and says why
in the result of `navigate` and in `list_sessions`. Refusing to start would take the whole
browser away for a feature most pages never need; starting silently would leave an agent
waiting for a solve that cannot come.

The check runs at the first launch after an update, not in the background refresh: starting a
browser swaps the process streams, which is only safe once a tool call proves the transport
holds its own (`sessions/quiet.py`).

What it does not prove: it is 1 ordinary page, trying the attacks known today, for the key in
clear. A version obeying an order under a new name, leaking only inside a captcha provider's
own frame, encoding the key first, or sending it to CapMonster in the wrong place, would pass.

## Credentials: what the Bitwarden integration will not do

[Credential filling](credentials.md) is opt-in and narrow on purpose. Each of these has
been the obvious shortcut, and each is closed.

- **No `bw serve`.** It exposes the unlocked vault over a local HTTP API to any process
  that can reach the port, for as long as it runs. Every call here is a one-shot `bw`
  invocation that carries its session key in its own environment and exits.
- **No password-manager MCP server next to this one.** It would hand the agent the vault:
  every value it reads lands in the model's context. Here the agent holds a reference, and
  the value goes from `bw` straight into the page.
- **No prompting and no master password in the server.** An MCP server has no terminal
  of its own, and a server holding the master password is one compromise from the whole
  vault. Unlocking is `mcp-camoufox bitwarden unlock`, in your terminal; the server only
  ever sees a session key in the OS keyring, and answers `locked` when there is none.
- **No hard-coded collection or folder ids.** The allowlist is resolved by name
  (`Agents` by default), so it reads the same in every account and organisation, and
  moving an item in or out of that container is the whole permission model.
- **No secret in any tool result, and no secret cache.** Not as a return value, not in
  an argument, not quoted in an error: `list_credentials` shows usernames and field names,
  `fill_credential` answers `ok`. A scrubber that remembered every filled value to redact
  it later was built and removed: it kept up to 256 passwords and TOTP codes in memory for
  the life of the process, which is the very cache this feature must not hold. Redaction
  is by construction instead, and a page echoing what was typed is a stated limit.
- **No per-profile account authorization.** Every profile sees every listed account. A
  fnmatch table mapping profiles to accounts was built and removed: the boundary that
  matters is which items are in the allowlisted container, and a second permission layer
  on profile names, which any caller chooses freely, protected nothing.
- **No config file and no account discovery.** The feature is the env variables alone,
  and only the accounts `CAMOUFOX_BITWARDEN_ACCOUNTS` names are ever touched: a data
  directory found on disk is not consent to read it.
- **Read-only.** Nothing is ever written to the vault: no item created, edited or moved.
  An agent saving a password it just generated is a feature for a different tool.
- **The tools are hidden when unconfigured, rather than the payload budget raised.**
  `tests/payload_baseline.json` was deliberately left as it was: an unconfigured server
  registers neither tool and carries no credentials block in its instructions, so the
  users who never set `CAMOUFOX_BITWARDEN_ACCOUNTS` pay nothing in `tools/list` for it.

## No passkey sign-in

Signing a profile into a site with a WebAuthn/FIDO2 passkey — including one kept in the
Bitwarden vault — is out of scope. The block is upstream Mozilla Firefox itself, not Camoufox
and not the Playwright/Juggler channel, so nothing in this project, no Camoufox fork patch and
no Camoufox version update recovers it. It is identical on stock Firefox 152.0.4, 158.0.1 and
160.0b5 and on the Camoufox build (Firefox 152.0.4-beta.28): every one behaves the same,
wire-proven with the official geckodriver 0.37.1 over the canonical W3C WebDriver WebAuthn
endpoints, on a clean localhost secure origin, under a real user-activating click.

The automation surface splits cleanly in two, and only half of it works. The WebDriver
virtual-authenticator storage commands — `AddVirtualAuthenticator`, `AddCredential` and
`GetCredentials` — register an authenticator and round-trip a credential whose PKCS#8 ES256
private key is Bitwarden's exact `keyValue`, base64url no-pad, byte-for-byte. The DOM ceremony
does not: `navigator.credentials.create()` and `.get()` are never routed to that authenticator.
The ceremony starts and dead-ends in `NotAllowedError` at the full 15-second timeout — the
authenticator is simply never consulted, not a synchronous rejection — and Firefox's own
internal softtoken and a real USB-HID key on `/dev/uhid` dead-end the same way. The
command-layer fix is present (Bug 1957746, milestone 152), which is why the storage commands
succeed; the separate content/DOM-routing bridge from the page's request to
`nsIWebAuthnService` is absent across every Firefox from 152 through 160 beta. (The older
storage/command work is Bug 1846574, milestone 118; BiDi still carries no webauthn module,
Bug 1854568.)

So the dependency is a future upstream Mozilla fix that wires the virtual authenticator into
the DOM ceremony path, with no known milestone — track Mozilla, not Camoufox. Marionette does
run beside Juggler on the Camoufox build with zero `firefox_user_prefs` (the `-marionette`
argument or the `MOZ_MARIONETTE` env, binding `127.0.0.1:2828` only, not site-detectable), so
the invariant of no Firefox preference except the tracker prefs gains no exception — but that
channel cannot carry a ceremony either, because the missing bridge is in Firefox, not in any
one controller. Playwright 1.61's `browserContext.credentials` rides the same content path and
would hit the same Firefox wall unless Playwright ships its own content-layer authenticator
injection, untested here and so not a known fix.

What is not the blocker, so nobody re-tests it: a software FIDO2 authenticator on `/dev/uhid`
answers CTAP2 and signs valid ES256 assertions, and a passkey round-trips byte-for-byte through
the Bitwarden CLI — `bw create` then `bw get` preserve `login.fido2Credentials`, the PKCS#8
P-256 private key included. The vault and the key both work; only the browser cannot be made to
use them.

This reopens only when a future upstream Firefox bridges the WebDriver virtual authenticator
into the DOM ceremony. Even then it would be its own decision, not an automatic yes: such a
virtual authenticator is software with a fixed, all-zero AAGUID and instant, UI-less approval,
disabling real authenticators, so it is fingerprintable by a hostile relying party and never
routed through a real USB key, which cuts against the anti-detection thesis.
