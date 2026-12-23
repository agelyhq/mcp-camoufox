# ⚙️ Configuration

Everything is configured through environment variables, set in your MCP client's
config. There is no config file. `config.py` is the only module that reads the
environment, so this list is complete.

A copy of it lives in [.env.example](../.env.example), which is meant to be copied and
edited, so sourcing it unedited starts a working server: every variable left blank there
falls back to its default. Two read a blank value as a deliberate choice rather than as
"unset", and both say so in place: `CAMOUFOX_ADDON_URLS` (blank loads no addons of ours)
and `CAMOUFOX_BROWSER_VERSION` (blank unpins the browser, so that one ships commented
out).

## 📋 Variables

| Variable | Default | What it does |
|---|---|---|
| `CAMOUFOX_HEADLESS` | a visible window | `true` (headless), `virtual` (Xvfb, Linux only), `false` (visible). See below. |
| `CAMOUFOX_PROXY` | none | `http://user:pass@host:port`. Parsed into a Playwright proxy and turns on GeoIP, so timezone, locale and geolocation follow the exit IP. Credentials are percent-decoded, which is the only way to express a password containing `@` or `:`: write those `%40` and `%3A`, and a literal `%` as `%25`. An IPv6 address is refused at startup, since the browser cannot use one: give a host name that resolves to it. A non-numeric port is also refused at startup. |
| `CAMOUFOX_DATA_DIR` | OS user data directory | Where profiles and logs live. |
| `CAMOUFOX_VIEWPORT` | Camoufox default | Window size, for example `1280x720`. Both dimensions must be greater than 0. A window larger than the screen of the identity drawn (from 1366x768) is trimmed to it. |
| `CAMOUFOX_FINGERPRINT_OS` | random | `windows`, `linux` or `macos`. |
| `CAMOUFOX_LOCALE` | Camoufox default | Browser locale, for example `en-US`. |
| `CAMOUFOX_ADDON_URLS` | built-in defaults | Comma-separated list of addon URLs, replacing this project's defaults. Camoufox loads uBlock Origin into every browser it launches on its own, and no value here removes it: that is `CAMOUFOX_BUNDLED_ADDONS`. |
| `CAMOUFOX_BUNDLED_ADDONS` | `true` | Set `false` to launch without the addons Camoufox bundles itself (uBlock Origin), which is the only server-wide way to remove them. Leave it on unless you need a browser holding nothing you did not put there. For one profile that just needs tracker requests to go through, pass `block_trackers=false` to `navigate` instead: it excludes the same addons for that session only and goes further, turning Firefox's own tracking protection off too. The two are unioned, so either one alone excludes uBlock Origin and neither cancels the other. uBlock Origin holds a tab's requests while it loads its filter lists, for the first seconds after each launch ([tools.md](tools.md) has the measurements); without it nothing is held. |
| `CAMOUFOX_AUTO_UPDATE` | `true` | Set `false` to skip the startup browser and GeoIP update check. |
| `CAMOUFOX_HUMANIZE` | off | Maximum cursor travel time in seconds, for example `1.5`. No effect on the pinned 159 build; read the warning below before enabling. |
| `CAMOUFOX_BROWSER_VERSION` | the tested build | Pins the browser build, for example `159.0-beta.43`. Set it to `latest`, or to an empty value, to follow the newest build upstream published for your platform: the server resolves it, installs it by name and launches it by name, so it is never the older build the `camoufox` library itself pairs with (158.0.1-beta.41 for 0.5.9). That is how an install can change Firefox major version without any change on your side. When the pinned build is missing but an older one is installed, the server starts on the older one and downloads the pin in the background, logging both names. A `152.0.4-beta.28` pin launches without uBlock Origin under `camoufox` 0.5.9 (that build has no `addons/UBO` folder; the start logs a warning), and on it `block_trackers=false` stays in the profile for good. A pin only moves forward for a profile: Firefox upgrades a profile's data the first time a newer build opens it, and an older build then refuses to start on it ("This profile was last used with a newer version of this application", measured from 159.0-beta.43 back to 152.0.4-beta.28). |
| `CAMOUFOX_BINARY` | Camoufox's own cache | Explicit path to a Camoufox executable. It wins over `CAMOUFOX_BROWSER_VERSION`, so a path that does not exist is refused at startup by name instead of being worked around by a download the launch would ignore. |
| `CAMOUFOX_SESSION_IDLE_TTL` | `1800` | Seconds a profile may go unused before its browser is closed, to free its memory (about 1 GiB each). The next call relaunches it from the same on-disk profile and its result says the tabs were reset. A profile with a call in flight, or opened with `keep_alive=true`, is never closed, and time the machine spent suspended does not count. `0` turns it off; anything but a whole number of seconds is refused at startup. |
| `CAMOUFOX_PROFILE_RETENTION_DAYS` | `2` | Days an unused profile directory is kept on disk, counted from its last use: `0` deletes it as soon as its browser closes, `-1` never. A profile overrides it with `navigate(retention_days=...)`, stored and kept across restarts; a profile already on disk counts from the first time the server sees it. Servers sharing 1 data dir may disagree: a profile that never chose is held to the most conservative of the default of the server that last used it and the sweeping server's own, so `-1` in one client's configuration is never overridden by another's `2`. Anything but a whole number from `-1` up is refused at startup. See [profiles.md](profiles.md). |
| `CAMOUFOX_DAEMON` | `false` | `true` routes everything through a shared daemon. See [daemon.md](daemon.md). |
| `CAMOUFOX_DAEMON_TTL` | `1800` | Daemon idle shutdown, in seconds, counted once no proxy holds a lease, no browser session is open and no request is in flight. Only meaningful with the daemon on. |
| `CAMOUFOX_DAEMON_LEASE_INTERVAL` | `30` | Seconds between a proxy's lease renewals, above 0 and at most 300. A lease lapses after 3 missed intervals, so a proxy killed without a clean exit stops holding the daemon about 90 s later. Only meaningful with the daemon on. |
| `CAMOUFOX_BITWARDEN_ACCOUNTS` | unset (off) | Comma-separated Bitwarden account names. Setting it turns on credential filling and the 2 tools that do it; unset, nothing below is read. Needs the `mcp-camoufox[bitwarden]` extra. See [credentials.md](credentials.md). |
| `CAMOUFOX_BITWARDEN_DATA_ROOT` | `~/.config/bitwarden-cli` | Parent of each account's `bw` data directory, `<root>/<name>`. |
| `CAMOUFOX_BITWARDEN_EXPIRY_HOURS` | `12` per account | Per-account session lifetime overrides, `name=hours,...`. |
| `CAMOUFOX_BITWARDEN_ALLOWLIST` | `Agents` | Name of the collections and folders whose items are reachable. |
| `CAMOUFOX_BITWARDEN_KEYRING` | the OS keyring | A keyring backend class to hold the session keys instead of the OS one. For testing and unusual setups. |
| `CAMOUFOX_CAPMONSTER_KEY` | unset (off) | A CapMonster Cloud client key. Setting it auto-solves reCAPTCHA, hCaptcha and Turnstile in the background through the CapMonster extension; unset or blank, no captcha solving happens and no addon is fetched. The extension is downloaded from addons.mozilla.org and cached at runtime (never bundled in the wheel), its version checked at most once per 24h. The key is written only into a per-launch copy of the extension, where its background script alone reads it, never the shared cache, a log or telemetry; a version of the extension gets it only after a check that pages cannot learn it ([decisions.md](decisions.md#a-capmonster-version-gets-the-key-only-once-proven-safe)). Pass `navigate(captcha_solver=false)` to opt one profile out. |

## 🪟 Window modes

`CAMOUFOX_HEADLESS` matters more than it looks, because headless browsers carry
detection tells that a windowed browser does not.

- **unset or `false`**: a real visible window. Best for anti-detection and required
  when you need to sign in by hand. Needs a working desktop GL stack.
- **`virtual`**: a real windowed browser inside an Xvfb display. Invisible to you, but
  the page sees a normal window. This is the best of both and what the test suite
  runs. **Linux only**: Xvfb does not exist on Windows or macOS, and the launch is
  rejected there rather than silently falling back.
- **`true`**: genuine headless. Use it on Windows and macOS, in containers, and in CI.

Mixing modes in one process used to be a trap: Camoufox writes the throwaway Xvfb
`DISPLAY` into the environment it was handed, and it defaults that to the live process
environment, so a visible session started after a virtual one inherited a 1x1 display
instead of the real desktop. Each launch now gets its own copy of the environment, so the
modes no longer interfere and a test pins it.

## 🖱️ The humanised cursor

`CAMOUFOX_HUMANIZE` enables Camoufox's human-like mouse movement, which is real
anti-detection value on a build that has it: the pinned 159.0-beta.43 ignores the setting
([decisions.md](decisions.md)). It is off by default because it can wedge the browser with no
timeout and no way back.

The mechanism: synthesised mouse events are serialised on a dispatch chain shared by the
whole browser process, and each one waits for the renderer to acknowledge it. A missed
acknowledgement never arrives, so the chain never advances and every later input event
queues behind it forever. The 2 known triggers were fixed upstream in July 2026, and we
still saw the freeze afterwards on a build carrying both fixes, so what is left is the
residual class rather than the triggers. It has happened in real use, not only under test:
1 click ran for 33 minutes.

Enable it only if you want it and can tolerate a hang. The full reasoning, including the
upstream tracking, is in [decisions.md](decisions.md).

## 🎛️ Per-session options

A few settings can be overridden per profile, on the `navigate` call that creates the
session:

```
navigate(profile="au", url="https://example.com",
         fingerprint_os="windows", locale="en-AU",
         viewport_width=1280, viewport_height=720,
         block_images=true, headless="virtual", keep_alive=true)
```

These apply **only when the session is created**. Calling `navigate` again on a running
profile ignores them and says so in the result. To change them, `close_session` first.
An idle close does not reset them: the relaunch it causes reuses them.

That restriction is deliberate: the fingerprint is generated as a coherent whole at
launch, and changing one part of it afterwards is what makes a browser detectable.
`fingerprint_os` is validated against `windows`, `linux` and `macos`, and anything else
is an error. `keep_alive=true` exempts the profile from the idle close
(`CAMOUFOX_SESSION_IDLE_TTL`), for a browser left open on purpose, such as a long-running
monitor.

`retention_days` is the exception to "first launch only": it is profile metadata, not a
browser option. Any `navigate` that passes it stores it, on an open profile too, and it
overrides `CAMOUFOX_PROFILE_RETENTION_DAYS` for that profile from then on. `-1` keeps the
profile forever, which is what a profile signed into by hand wants.

`captcha_solver` controls the CapMonster captcha-solving extension per profile. It defaults
to `true` and only ever subtracts: with `CAMOUFOX_CAPMONSTER_KEY` unset it does nothing (no
key, no addon), and with the key set, `captcha_solver=false` launches that profile without
the extension. Like every other browser option it is frozen at first launch.

## 📁 Where files go

With `CAMOUFOX_DATA_DIR` unset, the base directory is the platform user data directory:

| Platform | Path |
|---|---|
| Linux | `~/.local/share/camoufox-mcp/` |
| macOS | `~/Library/Application Support/camoufox-mcp/` |
| Windows | `%LOCALAPPDATA%\camoufox-mcp\` |

That directory is `camoufox-mcp` while the package is `mcp-camoufox`, and the mismatch is
deliberate. The package had to be renamed because `camoufox-mcp` belongs to someone else on
PyPI. Renaming the directory too would have stranded every existing profile, and a profile
is a login somebody signed into by hand, so it stayed where it is.

Inside it:

```
profiles/<profile>/       persistent browser context, one per profile name
profiles/<profile>.lock   the profile's cross-process lock, never deleted
profiles/.trash/          deleted profile directories awaiting removal, safe to empty
profile_meta/<profile>.json  the profile's stored retention and last-use stamp; deleting
                          it resets the profile to the server default
logs/<profile>.jsonl      telemetry, one line per tool call
logs/_server.jsonl        server lifecycle records
logs/server-<stamp>.log   the Python log, 1 new file per start, never rotated
addons/                   downloaded extension archives, shared by every profile
addons/capmonster/patched-<revision>/  the CapMonster extension, patched and keyless: 1 folder
                          per version, <version>.json (what its check found) and VERSION
daemon/                   socket, lock and log, only when the daemon is on
```

`server-<stamp>.log` holds everything the server logs after the configuration is read, so
it is the first thing to open when a client reports a dead server. A bad value in one of
the variables above is the exception: it is rejected before this file exists, and the
message reaches the client's own stderr log only. It is stamped rather than rotated, so a
client that restarts the server often accumulates 1 small file per start: delete them
freely, they are never read back.

Profile directories are created owner-only. They hold live session cookies for every
site you signed into, so treat them like credentials: see [profiles.md](profiles.md).
