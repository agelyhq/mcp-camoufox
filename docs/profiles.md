# 🔑 Profiles: sign in once, reuse forever

Every tool takes a `profile` name. That name is the whole session model: it selects a
browser, and its state on disk.

```
navigate(profile="gcp", url="https://console.cloud.google.com")
```

The first call for a name launches a browser with a persistent context rooted at
`<data_dir>/profiles/gcp/`. Cookies, localStorage, IndexedDB and service workers all
survive `close_session` and process restarts. The next conversation that uses `gcp`
picks up exactly where the last one left off, already signed in, as long as the profile
has not outlived its retention (below): pass `retention_days=-1` to keep it forever.

Names are yours to choose. One per site, one per client, one per identity, whatever
matches how you work.

## ✍️ Signing in by hand

This is the pattern that makes hard sites tractable, and it is worth doing explicitly
the first time:

1. Start the session with a visible window, so you can interact with it, and keep the
   profile forever: an unused profile is otherwise deleted after 2 days.

   ```
   navigate(profile="gcp", url="https://console.cloud.google.com", headless=false, retention_days=-1)
   ```

2. Sign in yourself, in that window. Password manager, 2FA, hardware key, whatever the
   site demands. The agent is not involved and never sees your credentials.

3. Tell the agent to carry on. From here it drives the same authenticated session.

4. Later conversations reuse it:

   ```
   navigate(profile="gcp", url="https://console.cloud.google.com/iam-admin")
   ```

   No sign-in step. The session is already there.

Two things make this work better here than elsewhere. The window is a real Firefox
that the site does not flag as automated, so the sign-in actually completes (see
[anti-bot.md](anti-bot.md)). And the profile name is explicit, so the agent cannot
quietly land in the wrong browser state.

## 🗄️ What is stored, and what that means

A profile directory contains live session cookies for every site you signed into with
it. Anyone who can read that directory can act as you on those sites.

- Directories are created owner-only.
- They are never synced anywhere. There is no cloud sync and none is planned, because
  syncing live sessions is a decision that belongs to you and your own tools.
- `close_session` closes the browser and keeps the directory, unless the profile's
  retention is `0`. To sign out at once, close it and delete `<data_dir>/profiles/<name>/`.

## 🧹 Retention: when a profile is deleted

An unused profile directory is deleted once its retention has passed, counted from its
last use (its last close, or the last hour it was open), never from its creation:

| Retention | The profile directory is deleted |
|---|---|
| `0` | as soon as its browser closes (`close_session`, idle close, shutdown) |
| `N` days (default `2`) | once unused for more than `N` days |
| `-1` | never |

`CAMOUFOX_PROFILE_RETENTION_DAYS` sets the default for every profile that never chose. A
profile chooses through `navigate(retention_days=...)`, at its first launch or any time
later, open or not: the choice is stored and survives restarts. Omitting it, or passing
`null`, keeps the stored choice. A profile already on disk when you upgrade counts from
the first time the server sees it, so the earliest deletion is 2 days after the upgrade:
mark the profiles you signed into by hand `-1` before then.

Any tool call on a profile counts as a use, even from an older server version sharing
the data dir (its per-profile log `<data_dir>/logs/<name>.jsonl` is read for that). When
several servers share 1 data dir with different defaults, a profile that never chose is
held to the most conservative of them: `-1` anywhere it was last used keeps it.

What is never deleted: a profile whose browser is open in this process, one another
process holds, a symlinked profile directory, anything that is not a valid profile name,
and a profile whose metadata (`<data_dir>/profile_meta/<name>.json`) cannot be read: it
is kept untouched until a `navigate` passing `retention_days` replaces the file. The
per-profile log is kept. A deleted directory is first renamed into
`<data_dir>/profiles/.trash/`, then removed. Every deletion leaves a `profile_deleted`
record in `_server.jsonl` (see [telemetry.md](telemetry.md)).

If you use the shared daemon, the same rules apply, plus the daemon's control channel
holds access to all of them at once. See [daemon.md](daemon.md).

## 💡 Useful patterns

**One profile per site.** `gcp`, `linkedin`, `bank`, each with `retention_days=-1` if you
signed into it by hand. Sessions stay independent, and a site that breaks does not take
the others down.

**A throwaway profile for tests.** Any unused name creates a clean browser. Pass
`retention_days=0` and `close_session` deletes it.

**A profile per client or per identity.** Two Google accounts, two profiles, no
signing out and back in.

**Check what is live** with `list_sessions`, which lists active profiles, their tab
count, and each tab's URL and title.

## ⚠️ Limits

A profile is exclusive across the whole machine, not just within one conversation. If
another process holds it, you get:

```
Error: ProfileInUseError: profile 'gcp' is locked by another process
```

That is intentional. Two agents in one browser corrupt each other's work in ways that
are hard to debug. Use a different name, or wait. See [isolation.md](isolation.md).

A session closes when you call `close_session`, when the process exits, or once nobody has
used it for `CAMOUFOX_SESSION_IDLE_TTL` seconds (30 minutes by default). An idle close
keeps the profile directory, so the next call relaunches the browser signed in as before,
with the same creation options and fresh tabs, and says so. With a retention of `0` the
idle close deletes the directory too, and the next call says it relaunched a fresh,
signed-out profile. Pass `keep_alive=true` to the `navigate` that opens a profile to keep
its browser open regardless. See [configuration.md](configuration.md).
