# CLAUDE.md: mcp-camoufox

## Purpose

A FastMCP **stdio** server exposing browser-automation tools backed by **Camoufox**
(anti-detect Firefox, driven through Playwright's async API).

Product thesis in order: (1) **sites do not block it**, the reason anyone installs it;
(2) **sign in once by hand, reuse the profile forever**; (3) **mandatory per-profile
isolation**. The rest is table stakes.

Never argue on tool-surface size: that debate is not ours to win, and the real argument is
anti-detection. Never mimic CDP semantics blindly; use the Camoufox, Firefox and Playwright
native way. Never name another project outside `docs/isolation.md`, and every claim there
must survive that project's maintainer reading it.

## Architecture

`src/camoufox_mcp/`: `server.py` (entrypoint), `bootstrap.py` (composition root, holds
`SERVER_INSTRUCTIONS`), `config.py` (sole `os.environ` reader, split into `config_daemon.py`,
`config_sessions.py`, `config_bitwarden.py`), `updater/`, `telemetry.py`, `profile_name.py`,
`deadlines.py` (`bounded()`), `sessions/`, `dom/` with its numbered `dom/js/` bundle, `tools/`
(one file per tool), the opt-in `daemon/` and `credentials/`. Map: `docs/architecture.md`.

Dependencies point inward: `tools/` uses `sessions/` and `dom/`, which use `config.py`.
`tools/` never touches Playwright except through `page.raw`.

Repo root holds only `README.md`, `CLAUDE.md`, `LICENSE` and build/config files; every
other document lives in `docs/`. `README.md` is the shop window (hook, install,
differentiators, credits), never grows a reference section, and names no other project.

## Boundaries

- One public tool per file in `tools/`. File exports `def register(mcp, deps) -> None` and
  registers exactly one handler via `@tool(mcp, deps)`; never add `@mcp.tool` too. First
  positional param is `profile: str`, except `list_sessions` which takes none and logs to
  `_server.jsonl`. `deps: ToolDeps` (frozen: `config`, `sessions`, `telemetry`, optional
  `credentials`) is injected at registration via closure; never `ctx.lifespan_context`.
- Tools never raise out. The `@tool` wrapper (`tools/_errors.py`) converts every exception
  to a **one-line** `"Error: <Type>: <msg>"` (`"Timeout: <msg>"` for `TimeoutError`):
  Playwright's "Call log:" tail stripped, newlines folded, bare `Error` rendered as
  `PlaywrightError`. Tool bodies are pure happy path returning `str`; no generic
  try/except. An off-contract exception type also leaves a full traceback in the server log
  (without it, a 133-occurrence `UnicodeDecodeError` went unexplained for a month).
- `screenshot` is the sole image tool; it returns `[note, Image]` when it owes a note (the
  `max_width` click_at multiplier, an idle close). All others return `str` only.
- `from __future__ import annotations` everywhere; files under 300 lines (split, never
  compress); profiles are local-disk only, never synced. Tests drive the public surface: a
  seam a test needs is a public name, never a monkeypatched `_underscored` one.

## Conventions

- `config.py` is the only reader of `os.environ`; everything else reads `deps.config`. A
  subprocess (the daemon, the fetch child) gets `config.child_env()`, a copy it re-derives its
  own `ServerConfig` from, so no spawner reads the environment. Sole exemption:
  `dom/upload_path.py` expanding `~`/`$VAR`/`%VAR%` in a caller-typed `file_path`, user input
  resolved in the reading process (the daemon, when on), not server configuration.
- Session-creation options apply at a profile's first launch only; `navigate` resolves them
  into the frozen `SessionInitOptions` `get_or_create` takes, so no keyword travels untyped.
  Exception: `retention_days`, stored metadata, updated on an open profile, never "ignored".
- `click`/`fill`/`upload_file` take `uid` XOR `selector`, resolved through `tools/_target.py`
  so the rule and its wording live in 1 place: a selector is polled until visible, gets a uid,
  and converges. `upload_file` alone binds with `visible=False`: a site's file input is
  usually `display:none` behind an "Add media" button, and the gate would leave it unreachable.
- `upload_file`'s `file_path` is an absolute native path on the server's machine:
  `dom/upload_path.py` strips it, drops 1 pair of quotes, converts a `file:` URI, expands
  `%VAR%`/`$VAR`/`~`, refuses a relative path naming the cwd, touching no disk;
  `dom/upload_read.py` renders every `stat`/read failure with strerror, errno and the path,
  reading on a daemon thread under `READ_TIMEOUT`. Windows rules key on the path's flavour
  (public keyword of `resolve_upload_path`), never `os.name`; no test covers them. `dom/upload.py`
  orders steps, owns the size cap, sniffs MIME before `mimetypes`.
- Closed sets of accepted words go through `_errors.validate_choice` before any side effect.
- `observe` is appended by the `@tool` wrapper, never by a tool body, and capped at 4000 chars
  in both modes; `'screenshot'` is not a mode: it would break the sole-image-tool invariant.
- `scroll` uses `window.scrollBy`, not `mouse.wheel` (inert on headless Firefox). A key goes
  through `dom/keys.py`, never `keyboard.press`/`type`: 159 repeats one whose release waits; a slow one is checked and retyped.
- Two mandated error strings, rendered verbatim by the wrapper: `unknown or stale uid
  '<uid>'; take a new snapshot`, and `ProfileInUseError: profile '<p>' is locked by another
  process`. Profile names are validated before they reach a path: `profile_name.py`.
- Telemetry is automatic via `@tool`; never log manually. A tool needing more than the shared
  fields declares a hook at registration, not a wrapper name test; `_target_notes.py` caps
  every string. Only `args` is redacted, so no layer quotes a typed value into a message and a
  credential is elided where RENDERED: a fill value when ANY of the field's 4 names looks
  secret or nothing resolved; `Cookie`/`Authorization` and secret-named POST fields in
  `_net_secrets.py`. See `docs/telemetry.md`.

## Invariants

- `tools/__init__.py` auto-discovers modules via `pkgutil` and calls each `register(mcp,
  deps)`, so parallel additions never merge-conflict over a list. A module without
  `register` raises at startup: a composition defect must not quietly shrink the surface.
- `SessionManager` alone owns live `Session`s, created lazily, never at startup. Launching
  locks per profile, never process-wide; every teardown step runs under `deadlines.bounded`.
- The per-tab monitors rotate on the tab's own navigations, **main frame only**, and the
  network one **by entry id**: the commit comes from the content process while requests come
  from the HTTP layer, so a new document's fetch can sit in the ring, answered, before the
  commit lands. Either wholesale rotation empties a listing an agent was about to read.
- **Nothing we do is written to the page.** `Page.raw` is restricted to `mouse`, `keyboard`,
  `screenshot`, `goto`, `wait_for_load_state`; `screenshot` must pass `caret="initial"`;
  `evaluate_handle` may only ever build the registry object. Banned repo-wide: `locator()`,
  `query_selector`, `wait_for_selector`, `wait_for_function`, `page.<action>(selector, ...)`,
  every `ElementHandle` action (both reasons measured in `docs/architecture.md`). No tab
  subscribes to `filechooser`: the driver carries it as an `ElementHandle`, which builds the
  injected script, whose branded event reaches the page on a root swap (`docs/decisions.md`);
  a page-driven `input.click()` opens the native dialog: UPLOADING guidance plus selector route.
  `tests/test_driver_footprint.py` pins that event (logged node, screenshot), the absent
  subscription, the `raw` allowlist and the banned names.
  `tests/test_no_markers.py` guards the rest: probes proved able to fire catch DOM writes and
  page-realm hooks (152), a controlled root swap catches an injected script (159).
- **2 JavaScript worlds from 159** (`docs/architecture.md`): ours is the driver's, isolated
  (`Page.evaluate`, `dom/js/`, `reads/*.js`; a test hooks it via `evaluate_in_driver_world`); a
  CALLER's script (`evaluate`, both `wait_for` expressions) runs in the page's, via
  `Page.evaluate_in_page` (`page_world.py`) or `pageFunction` (`70_ops.js`: read at that call,
  never at boot). Never send ours there. 152 has 1.
- `dom/js/` rules: no `await` (`page.evaluate` has no deadline at any layer and a page can
  replace `Promise`; every op is one synchronous turn, bounded from Python); no file naming this
  project (on 152 a page hooking `window.eval` reads that source verbatim); every built-in
  captured in `B` at boot, no `for...of`, no `Array.prototype` method (resolved at call time: a
  replacement counts every element and picks what a read returns): `out[out.length] = x`. Keep
  `00_boot.js` honest. Guarded by `test_observability_boundary.py`.
- A uid names 1 element in 1 tab and 1 document: it survives a re-render there, and any
  other tab or document refuses it. Numbers carry no document order. A closed tab raises
  `TargetClosedError`, never the stale-uid string.
- `dom/` takes any page-protocol object, importing neither `sessions/` types nor Playwright.
- Every launch names its build (`updater/builds.py:launch_build`); unnamed, camoufox 0.5.9
  launches its stamped 158. Auto-update is fail-open AND non-blocking: a missing pin starts
  on an older installed build (never newer: profiles only move forward) and is fetched in the
  background; only a cold install with nothing to stand in blocks. The check is throttled by
  a 24h stamp only a completed refresh writes, never inside site-packages. Every fetch runs
  in a child (`python -m camoufox_mcp.updater.fetch`, stdin/stdout on the null device, a
  stderr tail as failure message); the parent keeps disk reads, pin and stamp, and terminates
  the child on shutdown, draining stderr while it waits (`Process.wait()` needs every pipe
  at EOF). The child's own `set_active` is overridden by the parent.
- **This process never assigns `sys.stdout` or `sys.stderr`.** A redirect is process-global
  whichever thread enters it, and fastmcp 4 suspends between our lifespan's `yield` and the
  stdio transport's claim on fd 1: a worker-thread swap in that window handed mcp a
  `StringIO`, and every fresh install died before `initialize`. Guarded by
  `scripts/check_no_stream_swaps.py` (`make lint`); sole exemption `sessions/quiet.py`, safe
  because only a tool call, over a transport already owning fd 1, creates a session.
- The idle reaper never closes a profile with a call in flight or `keep_alive`; suspend-aware.
  Retention deletes a dir only under its launch AND file locks; doubt keeps it; `-1`: never.
- `humanize` is opt-in and off by default: a missed `hit-renderer` ack wedges a
  process-global dispatch chain with no timeout, measured at 2,004,856 ms in production.
  When set it reaches Camoufox as a **float**, ours. The pinned 159 ignores it (strict xfail).
- Camoufox ships uBlock Origin, excluded when EITHER `CAMOUFOX_BUNDLED_ADDONS=false` OR a
  session passed `block_trackers=false` (unioned). Only that option sends prefs, no other is
  ever set (`launch.py:TRACKER_PREFS_OFF`); on 159 they land on the DEFAULT branch (a profile
  152 wrote keeps them until 1 launch on 159 with the flag). uBO holds every tab request after
  each launch: suite browsers hold none unless asked; `tests/test_ubo_hold.py` drives it.
- `CAMOUFOX_HEADLESS` unset means a visible window (needs desktop GL); `virtual` (Xvfb) is the
  reliable invisible mode, **Linux-only**, each launch with its own `env`. `latest` is resolved
  by us, never the launcher's pairing; a 152 pin launches without uBO (startup warns).
- Daemon is opt-in (`CAMOUFOX_DAEMON=true`); unset, the code path is byte-identical to
  single-process mode. The proxy owns no auto-update, telemetry or `SessionManager`. TTL
  exits only at zero sessions, in-flight requests AND live proxy leases (`lease.py`). The
  daemon is stateless HTTP, so a replacement is silent: the lease's `pid`/`started_at`
  reports it, once, before the call. `daemon/endpoint.py` abstracts the channel,
  `endpoint_unix.py`/`endpoint_loopback.py` implement it, `endpoint_resolving.py` re-resolves
  the advert per request. Every exit is a signal uvicorn re-raises, so NOTHING after
  `run_http_async` runs, `finally` included: cleanup is `lifecycle.cleanup_on_termination`.
  Only an advert's proven owner (proof at `bind()`) removes it. See `docs/daemon.md`.
- **Credentials** (`credentials/`, `docs/credentials.md`): unset `CAMOUFOX_BITWARDEN_ACCOUNTS` means 0
  tools, no CREDENTIALS block, no `bw`, no `keyring`. NO secret cache: a `Secret` lives 1 call, `bw`
  re-runs each time (after a `bw sync` <= 60 s old), TOTP made last; redaction by construction. Every
  key bound to the gated field and URL (`guarded_typing.py`). No per-profile accounts. `bw` env: appdata
  dir, `BW_*` dropped; never prompt or write (unlock via `mcp-camoufox bitwarden`). Tests: `fake_bw.py`.
- **CapMonster captcha** (`config_capmonster.py`, `sessions/capmonster_*.py`): off unless `CAMOUFOX_CAPMONSTER_KEY`
  set; `navigate(captcha_solver=false)` gates `addon_dirs`, not `exclude_addons`. Key RENDERED nowhere; as shipped
  the extension gives it to pages and obeys them, so ONLY its background script reads it, for the vendor's addresses
  alone: every edit fits exactly (`_patches`), a made-up-key attack fails (`_check`), else last safe version or a shown "solver off".

## Build / lint / test

`make install`, `make lint` (must exit 0), `make format`, `make test` (real Camoufox plus a
local Flask, offline), `make run`. `make build` proves the runtime deps install without the
dev extra; every target but `install` names its environment or extra (a bare `uv sync --no-dev`
would uninstall pytest and ruff from the shared `.venv`). The only CI is `release.yml`: a version
tag builds, refuses a tag disagreeing with the built version, then publishes through OIDC behind a
manual approval. **It tests nothing**: run `make lint test test-oldest test-latest` here before
tagging. `test-oldest` runs 3.12, because a 3.13 stdlib behaviour once satisfied an assertion our
code owed. `make hooks` installs the gitleaks pre-commit hook. Never add a unit test, except in
`tests/test_credentials_uri_match.py` (where a password may be typed); `test_retention_sessions.py`
and `test_idle_reaper_logic.py` stay (fake clocks, real browser). 2 processes: `tests/stdio_server.py`. `make test-latest` runs
`tests/test_stdio_startup.py` on the UNLOCKED resolution `uv tool install` gives users
(`uv.lock` binds only `uv sync`): the 0.4.0 stdio crash passed the locked stack. **No test may wait
a duration before asserting**: wait for the appearance, deadline as guardrail, via
`tests/waits.py:poll_until`. Shared test code lives only in `tests/`; `tools/list` budgeted in `tests/payload_baseline.json`.

## Out of scope

CDP/V8-only capabilities (heap snapshots, Chrome tracing, Lighthouse, screencast,
throttling), client-facing transport (stdio only), cloud profile sync, iframe and shadow-root
uids. `docs/decisions.md` records what we will NOT do: point there, do not re-litigate.

## License

**FSL-1.1-MIT**, source-available, not open source. Never reintroduce plain-MIT wording in
`LICENSE` or `pyproject.toml` (`license = "LicenseRef-FSL-1.1-MIT"`), and never drop
`docs/CONTRIBUTING.md`, whose contributor grant keeps relicensing possible. The README
carries no License section: it is a shop window, not a legal notice.
