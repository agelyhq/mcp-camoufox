# 🔐 Credentials from a Bitwarden vault

Optional. With it, an agent can sign a profile into a site from items you keep in a
Bitwarden vault, and the password or the TOTP code never appears in a tool result, a log
line or a tool argument. The agent asks for a credential by reference, and the server
types it into the page.

It is off unless `CAMOUFOX_BITWARDEN_ACCOUNTS` names at least one account. Unset or
blank, the 2 credential tools are not registered, the server instructions have no
credentials block, `bw` is never run, and the OS keyring is never read or even imported.
The server then behaves exactly as it does without this feature.

## 🚀 Setup

### 1. Install the extra

The feature needs 2 extra packages: `keyring` for the OS keyring, and `publicsuffixlist`
for offline domain matching.

```bash
uvx --from 'mcp-camoufox[bitwarden]' mcp-camoufox
```

You also need the [Bitwarden CLI](https://bitwarden.com/help/cli/), `bw`, on `PATH`. On
Windows, `winget install Bitwarden.CLI` installs it; the npm package works too.

### 2. Log each account in once

Each Bitwarden account gets its own CLI data directory, `<data root>/<account>`, so 2
accounts never share a session. The data root defaults to `~/.config/bitwarden-cli`.
First point `bw` at that account's server (the line below is the EU cloud; skip it for
the default US cloud), then log in:

```bash
export BITWARDENCLI_APPDATA_DIR=~/.config/bitwarden-cli/agely
bw config server https://vault.bitwarden.eu
bw login
```

`bw login` asks for the email, the master password and, when the account has one, the
two-step code. Use `bw login --sso` instead only for an account that signs in through an
SSO organization.

On Windows, `~` is your user profile, so the data root defaults to
`C:\Users\<you>\.config\bitwarden-cli`. In PowerShell:

```powershell
$env:BITWARDENCLI_APPDATA_DIR = "$env:USERPROFILE\.config\bitwarden-cli\agely"
bw config server https://vault.bitwarden.eu
bw login
```

Repeat with `~/.config/bitwarden-cli/perso` for the next account, and so on. The server
never logs in and never configures a server. You do both yourself, once.

### 3. Point the MCP client at it

```json
{
  "mcpServers": {
    "camoufox": {
      "command": "uvx",
      "args": ["--from", "mcp-camoufox[bitwarden]", "mcp-camoufox"],
      "env": {
        "CAMOUFOX_HEADLESS": "virtual",
        "CAMOUFOX_BITWARDEN_ACCOUNTS": "agely,perso",
        "CAMOUFOX_BITWARDEN_EXPIRY_HOURS": "perso=4"
      }
    }
  }
}
```

### 4. Unlock

```bash
mcp-camoufox bitwarden unlock agely
```

## ⚙️ Environment

| Variable | Default | What it does |
|---|---|---|
| `CAMOUFOX_BITWARDEN_ACCOUNTS` | unset (off) | Comma-separated account names, e.g. `agely,perso`. Each name matches `[a-z0-9][a-z0-9_-]{0,31}`. Setting this is what turns the feature on. Accounts are never discovered on their own. |
| `CAMOUFOX_BITWARDEN_DATA_ROOT` | `~/.config/bitwarden-cli` | The parent directory of every account's `BITWARDENCLI_APPDATA_DIR`. Each account uses `<root>/<name>`. Must be absolute or start with `~`. |
| `CAMOUFOX_BITWARDEN_EXPIRY_HOURS` | `12` for every account | Per-account overrides, `name=hours` pairs separated by commas, e.g. `perso=4,agely=24`. A name that is not listed in `CAMOUFOX_BITWARDEN_ACCOUNTS` is rejected. |
| `CAMOUFOX_BITWARDEN_ALLOWLIST` | `Agents` | The name of the collections and folders whose items are reachable. |
| `CAMOUFOX_BITWARDEN_KEYRING` | the OS keyring | A keyring backend class to use instead, for tests and unusual setups. |

`bw` is the first `bw` found on `PATH`. While the feature is off, none of these variables
is read except the first one. Once it is on, a malformed value stops the server at startup
with an error that names the variable.

## 🔓 Unlocking, outside the server

The server never asks for anything. It holds no master password and never prompts. When
a session key is missing, expired or rejected, it answers `locked: <account>`, and the
agent passes that on to you. You unlock from your own terminal, with 3 subcommands of
the same entry point:

| Command | What it does |
|---|---|
| `mcp-camoufox bitwarden unlock <account>` | Locks and forgets a stored key that has already expired, then reads the master password with `getpass` and runs `bw unlock --raw --passwordenv` for that account. It then stores the session key, the unlock time and the bw data dir in the OS keyring. |
| `mcp-camoufox bitwarden lock <account>` | Runs `bw lock` for that account whether or not a key is stored, and even when the keyring cannot be read, then deletes its keyring entry. `--all` locks every listed account. |
| `mcp-camoufox bitwarden status [account ...]` | Shows, for each listed or named account, whether it is unlocked. If a stored key has expired, or `bw` reports the vault locked, it locks that vault and deletes the key. |

`unlock` and `lock` accept any valid account name, whether or not it is in
`CAMOUFOX_BITWARDEN_ACCOUNTS`. The terminal you unlock from rarely has the MCP client's
environment. `status` and `lock --all` cover the listed accounts. When the list is empty,
they exit 2 and ask for an account name.

`CAMOUFOX_BITWARDEN_DATA_ROOT` and `CAMOUFOX_BITWARDEN_KEYRING` in that terminal must match
the MCP client's. `unlock` and `status` print the bw data dir they used. The stored key
records that dir, and the server reads a key unlocked in any other dir as `locked`, with
a log line that names both dirs. A different keyring is invisible to the server: the key
is simply absent there, and the account reads as `locked`.

What they print, one line per account (times are local):

```
agely: unlocked until 2026-11-04 09:12 (bw data dir /home/you/.config/bitwarden-cli/agely)
perso: locked (bw data dir /home/you/.config/bitwarden-cli/perso)
sso: not logged in: run BITWARDENCLI_APPDATA_DIR=/home/you/.config/bitwarden-cli/sso bw login (add --sso for an SSO organization)
```

On Windows the login hint uses PowerShell syntax:
`$env:BITWARDENCLI_APPDATA_DIR='C:\Users\you\.config\bitwarden-cli\sso'; bw login`.

`unlock` prints the same `unlocked until` line. A wrong master password prints
`Error: BitwardenUnavailableError: bw unlock: invalid master password`, stores nothing, and
exits 1. The `unlocked until` time uses the expiry set in the terminal's own environment.
The server applies the expiry from its own environment.

### Where the session key is stored

The keyring is the OS one: Secret Service on Linux, Windows Credential Manager on Windows,
and the Keychain on macOS. Each entry has the service `mcp-camoufox-bitwarden`, the
account name as username, and the JSON value `{"v": 2, "session": "...", "unlocked_at":
<epoch seconds>, "appdata_dir": "..."}`.

If an entry is missing, cannot be parsed, has another version (version 1, from before the
data dir was recorded, included), has no numeric unlock time or no data dir, the account
reads as **locked**. A session of unknown age or unknown vault is never used. That
includes a bare key stored under our service. A session you stored earlier by hand with
`secret-tool store service=bitwarden-cli account=<name>` is never looked up at all: it has
another service and another attribute name. Run `unlock` once per account.

`bw lock` invalidates every session key of its data directory. If you run it yourself in
an account's directory, that account is locked for the server too.

### Expiry

Expiry is managed here, not by Bitwarden. The CLI's vault timeout is "never", so a session
key lives until something locks it. Once the account's expiry has passed since the
unlock, the next call for that account runs `bw lock` for it, deletes the keyring entry,
and answers `locked`. An unlock time in the future counts as expired too.

The server does not wait for a call: while it runs it sweeps every configured account at
start, every 5 minutes and at shutdown, so an account nothing touches is still locked and
forgotten within 5 minutes of its expiry. While no server runs, nothing sweeps: the next
server start, or `mcp-camoufox bitwarden status`, does it. Run
`mcp-camoufox bitwarden lock --all` when you are done for the day.

A key is deleted only while it is still the one that expired or that `bw` rejected, and an
expired key is `bw lock`ed only while it is still the stored one: `bw lock` kills every
session of its data dir, a fresh one included. `unlock` locks and forgets an expired key
before it prompts, so no expired key is left for a server sweep to act on after the new
unlock. What remains is a window of milliseconds: the keyring has no atomic
compare-and-delete, so an unlock landing exactly between the server's re-read and its
`bw lock` or delete can still be lost; `status` then shows it, and `unlock` again fixes it.

### How `bw` is run

Every call sets that account's `BITWARDENCLI_APPDATA_DIR` and its `BW_SESSION` from the
keyring. Both go in the environment only, never on the command line, and every ambient
`BW_*` and `BITWARDENCLI_*` variable is removed first. Every call also passes
`--nointeraction`. `bw serve` is never used, and every call is read-only: nothing is ever
written to the vault. `bw`'s own stdout and stderr never reach a tool result.

`bw` reads a local copy of the vault that only `bw sync` refreshes. So every listing and
every fill first runs `bw sync` for the account, at most once a minute per account: an
item removed from the allowlisted collection, or a collection access withdrawn, stops
being listable and fillable within 60 seconds. `bw sync` writes only that local copy,
never the vault. A sync that fails fails the call (`unavailable`): a copy that cannot be
refreshed may still hold an access that was withdrawn.

Every bw-backed call costs `bw`'s start-up, a few seconds each, several per call: a
listing or a fill takes about 10 seconds on a real vault. That is the price of keeping no
cache, by design.

## 🗂️ What the agent can reach

An item is reachable only if it is in an organisation collection named `Agents`, or in
that account's individual-vault folder named `Agents`. One variable sets both names, and
both are resolved by name on every call, against a local copy at most a minute old
(see above). The rest of the vault reads exactly as if it did
not exist, for listing and for filling alike. An organisation item that a member filed in
their own `Agents` folder is not reachable, because a folder is one user's view. Only the
collection grants access to an organisation item.

Every profile can use every listed account. A reference is `<account>/<item-id>`, for
example `agely/0b6f...`.

## 🌐 Domain binding

A credential is filled only on a page that its URIs match. The check runs at fill time
against the **current main-frame URL**, and again right before typing, so a page that
navigated away in between gets nothing.

| Bitwarden match type | Matches when |
|---|---|
| `0` Domain, and an unset match type | The registrable domain is the same (eTLD+1, from the bundled Public Suffix List, offline). |
| `1` Host | The host is the same, port included. |
| `2` Starts with | Same scheme, host and port, and the page's path, query and fragment start with the URI's. |
| `3` Exact | Same scheme, host and port, and the same path, query and fragment. |
| `4` Regular expression | The URI, read as a regular expression, matches the page URL. |
| `5` Never | Never. |

An item with no URI is never fillable. The page must be `https`, unless the item's URI is
itself `http`. Outside the regular-expression type, a URI of any other scheme
(`androidapp://`, `iosapp://`, `ftp://`) never matches a web page: an Android package id
such as `com.mybank.app` would otherwise read as the domain `mybank.app`. Hosts are
compared in their punycode form, so a URI saved as `bücher.de` matches the
`xn--bcher-kva.de` the browser reports. Starts with and Exact compare parsed URLs, never
raw text: a raw prefix test would let `https://bank.com` match
`https://bank.com.evil.example/` or `https://bank.com@evil.example/`. An empty path reads
as `/`, so `https://bank.com` and `https://bank.com/` are the same URI. A regular
expression reaches an `http` page only when it starts with `http:` or `^http:`.

## 🧰 The 2 tools

They are registered only when the feature is on. Details are in [tools.md](tools.md).

**`list_credentials(profile)`** lists, on 1 line, the reachable items of every listed
account that match the current page. Usernames are shown in clear, and no secret is shown.
A locked account and an account whose `bw` or keyring failed are each reported, without
hiding the others. On a page that is not http(s), it answers
`refused: page is not http(s)` instead.

```
2 credential(s) for example.com: agely/0b6f... "Example admin" user=ops@example.com fields=password,totp; agely/41c2... "Example ro" user=ro@example.com fields=password | locked: perso | unavailable: lab
```

**`fill_credential(profile, ref, field, uid | selector)`** types 1 field of 1 item into 1
text field. `field` is `username`, `password` or `totp`. A password goes only into an
`<input type=password>`. A TOTP code goes only into an `<input>` of type `text`, `number`,
`tel` or `password` (a missing or unknown type reads as `text`): never `search`, `email`,
`url`, a date or time type, a `<textarea>` or a contenteditable, where it would be sent as
something else or rendered as page text. A username goes into any text field. A disabled
field is refused.

It types with real key events, 1 key at a time, each bound to the field: right before every
key, one synchronous page turn checks that the field still holds focus and that the
document's URL still matches the item, and typing stops at the first check that fails. A
page that moves focus to a decoy field or an `<iframe>`, or a one-time-code widget of 1 box
per digit that advances focus on input, gets a refusal, and the keys after the check never
leave the field. Such multi-box widgets are therefore not fillable.

The TOTP code is generated last, after every other check and right before typing, by
`bw get totp`. It is never generated with less than 5 seconds left in its period (30
seconds unless the seed's `otpauth://` URI sets another): closer to the boundary than
that, the next period is waited for first, and if the `bw` call itself crossed a boundary
or ended too close to one, the code is asked for once more. The wait is bounded by 1
period. It answers:

| Result | Meaning |
|---|---|
| `ok` | The value was typed. |
| `refused: <reason>` | Nothing was typed. The reason is one of: `unknown credential` (a malformed reference, an unlisted account, a missing item and an item outside the allowlist all read the same); `page does not match the credential's URIs` (this also covers an item with no URI and the https rule); `credential has no <field>`; `page is not http(s)`; `element <tag> is not a text field` (a select, checkbox, radio, colour, range or button); `element <tag> is disabled`; `a password goes only into an <input type=password>`; `a one-time code goes only into an <input> of type text, number, tel or password`; `page changed before typing` (the URL no longer matches once the vault answered); `account <name> unavailable` (`bw` or the keyring failed, or `bw sync` failed, the same accounts a listing reports as `unavailable`). Three exceptions, where the field may hold something already: `focus left the field while typing` (focus moved before a key; the keys up to that one went into the field) and `page changed while typing` (the URL stopped matching, the document went, or the element left it, before a key), and `a key may have been typed twice; the field may hold a wrong value` (a stalled machine, on 3 attempts: do not submit, fill it again). |
| `locked: <account>` | That account needs `mcp-camoufox bitwarden unlock <account>`. |

## 🛡️ Security model

- **No value travels as an argument.** The agent passes a reference and a field name.
- **Nothing secret is cached.** `bw` and the keyring are asked again on every listing and
  every fill. A password, TOTP code or session key lives only in the frame of the single
  call that uses it, wrapped in a `Secret` whose repr is `<secret>`. Nothing remembers it
  once the call returns, not even to redact it later.
- **Redaction by construction.** No value from the vault is ever written into a string the
  server returns or logs. Tool results are fixed words. `bw`'s output is classified by a
  few fixed phrases and never quoted. A fill is refused before typing unless its target is
  the kind of field the value belongs in. Every exception raised while typing is replaced
  by one that names only its type (a timeout by a fixed message, the stale-uid string kept
  as is): where the driver shares the page's world (browser 152 and before), a page can
  throw from a getter our check reads, with part of the field in the message, and no
  substring test for the whole value would find a part. From browser 159 the check runs in
  a world the page's getters are not part of, so that trap is never sprung; the
  replacement stays, as the line behind it.
- **Keys bound to the field.** Every key is preceded by a check that the field holds focus
  and the URL matches the item, so no key is sent once focus or the page moved. A key is
  also meant to be 1 keydown: browser 159 repeats a key that stays down 500 ms, as an
  operating system does, and a repeat goes wherever focus is by then, with no check before
  it. So each key's release is sent together with its press (`dom/keys.py`): measured with
  a one-time-code widget that takes 700 ms over a key, the first digit was typed again into
  the next box until it was. The driver still writes the 2 halves one after the other, so a
  machine that suspends it more than 500 ms between them lets the browser repeat the key.
  After a press that took that long, the check also reads how many characters the field
  holds, never which: more than were typed, and the field is cleared and typed again, 3
  attempts in all, then `refused`. The repeat itself comes before that check, so on a page
  that moves focus from its key handler it can still land in the next field.
- **Marks, never values.** A field `fill_credential` typed into is marked in the page's
  element store (the mark, not the value), so `snapshot`, `find`, `observe` and
  `get_element(prop='value')` render it as `<redacted N chars>` whatever its type: a TOTP
  box, or a password box a "show password" toggle turned into text. The mark dies with
  the document. The tab's network log is marked too: every request it issues from the first
  credential fill on has its POST body withheld whole by `get_network_request`, whatever
  its field names or encoding, and its query string withheld by `list_network_requests`
  and `get_network_request`: a form the browser submits by GET puts every field in the
  URL.
- **Telemetry** records a `credential` field, never a value: the reference, account,
  domain, field and result for a fill, or a count and the locked and unavailable accounts
  for a listing. See [telemetry.md](telemetry.md).

### Limits, stated

- **The page holds what was typed.** That is what a login is. A script on that page can
  read the field, exactly as it can when you type a password yourself.
- **What the page echoes is not redacted.** Nothing remembers a secret, so if a site writes
  a typed value back into its document or its requests, the tools that read those show it:
  `get_html`, `evaluate`, `snapshot` text, `observe`, `wait_for`, a response body. The field
  typed into is always read back as `<redacted N chars>`, by `get_element` and by the
  snapshot alike, but `evaluate` can read any field: it runs your script in the page.
- **Between a check and its key.** A page that moves focus away and back between the check
  and the key it guards catches that 1 key. The check closes the common shapes (a focus
  handler, a widget advancing focus, an `<iframe>` taking focus, a navigation), not a page
  racing its own timers against each keystroke. A listener to know for sure would be a
  footprint in the page, which this server never leaves.
- **A GET form puts the secret in the page URL.** The network tools withhold the query of
  every request after a fill, but the `[page] title | url` line of later results,
  `list_pages`, and the telemetry `url` field show the current page URL as the browser
  reports it. A site that submits a login form by GET (no `method`, or a script that never
  hydrated) therefore shows the typed value there. Sign-in forms almost always POST; check
  the form before submitting when it does not.
- **Firefox's own password manager** in that profile may offer to save the password. This
  server does not change that, and sets no Firefox preference for this feature.
- **A screenshot shows the page.** Password fields render masked. A username or a TOTP
  code typed into a plain input shows.

## 🔗 With the daemon

With `CAMOUFOX_DAEMON=true`, `bw` and the keyring run in the daemon, because the daemon
owns the sessions. It re-derives the config from the environment its proxy hands it. The
daemon's identity includes a digest of the parsed Bitwarden variables, so turning the
feature on or changing an account, the data root, an expiry or the allowlist name replaces
a daemon that was started without it, when that daemon is idle. A busy daemon is reused
across a mismatch; the proxy then shows and serves `list_credentials` and
`fill_credential` only while the daemon's `/health` reports the proxy's own credential
digest, read on every listing and every credential call. A proxy configured for `agely`
alone never reaches the accounts or allowlist of a daemon another client started for
`agely,perso`. On Linux the daemon needs the session D-Bus to reach Secret Service. See
[daemon.md](daemon.md).

## 🩺 Troubleshooting

**`locked: <account>`.** Run `mcp-camoufox bitwarden unlock <account>`. This answer also
appears when the key expired, when `bw lock` ran in that data directory, when the
keyring entry was made by hand or by another schema, or when it was unlocked in another
bw data dir than the server's (the server log names both; set the same
`CAMOUFOX_BITWARDEN_DATA_ROOT` in the terminal).

**`unavailable: <account>` in a listing.** That account's `bw` failed: it was not found on
`PATH`, timed out, or printed output that could not be parsed. Or its keyring entry could
not be read. The server log names the reason. The other accounts are unaffected.

**`refused: unknown credential`, or an item missing from `list_credentials`.** Check that
the item is in a collection or folder named exactly like `CAMOUFOX_BITWARDEN_ALLOWLIST`
(`Agents` by default), that its account is in `CAMOUFOX_BITWARDEN_ACCOUNTS`, and that one
of its URIs matches the page under the rules above. An item outside the allowlist looks
the same as a missing one, on purpose.

**Keyring unavailable.** On Linux, Secret Service needs a running keyring daemon and the
session D-Bus. A server or daemon started without `DBUS_SESSION_BUS_ADDRESS` in its
environment has neither. `CAMOUFOX_BITWARDEN_KEYRING` names another backend for setups
without one.
