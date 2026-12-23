from __future__ import annotations

import asyncio
import contextlib
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from fastmcp import FastMCP

from camoufox_mcp.background import start_idle_reaper, start_profile_sweeper, stop_task
from camoufox_mcp.deadlines import bounded
from camoufox_mcp.proxy_url import redact_proxy
from camoufox_mcp.sessions import SessionManager
from camoufox_mcp.sessions.addons_root import remove_orphans
from camoufox_mcp.sessions.capmonster_refresh import schedule_capmonster_refresh
from camoufox_mcp.telemetry import TelemetryLogger, UsageRecord, now_iso
from camoufox_mcp.tools import register_all_tools
from camoufox_mcp.tools._base import ToolDeps
from camoufox_mcp.updater import ensure_browser_present, schedule_refresh

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable

    from camoufox_mcp.config import ServerConfig
    from camoufox_mcp.sessions.profile_retention import ProfileDeletion

SERVER_NAME = "Camoufox Browser"
# The shutdown sweep spawns at most 1 `bw lock` per expired account; never hang the exit.
EXPIRY_SWEEP_DEADLINE_S = 15.0

# Everything true of every tool is stated here once instead of in 27 docstrings: the
# tool list is re-sent in full on every conversation, so doctrine repeated per tool is
# paid per tool. Only add a line here that changes what an agent does.
SERVER_INSTRUCTIONS = """\
Browser automation over Camoufox (anti-detect Firefox): 1 isolated browser per profile.

PROFILES
- Every tool but `list_sessions` takes `profile`. The first call for a name launches
  a browser with a persistent on-disk profile, so cookies and logins survive restarts.
- Use 1 profile for the whole conversation, named for the work ("invoice-audit"), not
  for the site. Names never share state.
- "ProfileInUseError: profile 'p' is locked by another process" means another process
  owns that browser. Pick a different name instead of retrying.
- `close_session(profile)` when finished. Unused profiles are deleted after
  CAMOUFOX_PROFILE_RETENTION_DAYS (default 2): pass `retention_days=-1` to `navigate`
  for a profile you sign into by hand.
- An idle profile's browser may be closed (CAMOUFOX_SESSION_IDLE_TTL). The next call
  relaunches it and says so: every tab and uid is reset. `navigate(keep_alive=true)` at
  launch exempts it.

FINDING ELEMENTS
- `snapshot` returns a uid tree of what can be clicked or typed into, plus the
  ancestors placing it; `find` returns only the elements matching a role, name, text,
  label, placeholder, test id or CSS, for a fraction of the tokens. Prefer `find`
  when you know what you are looking for.
- A uid (`e12`) names 1 element in 1 tab and 1 document, not a position. It survives
  re-renders and further snapshots there, so reuse it. Navigating or switching tabs
  discards every uid you hold: snapshot again after either.
- "unknown or stale uid 'eN'; take a new snapshot" means that element is gone, or
  the uid belongs to another page; snapshot again.
- A `selector` is plain CSS plus `:has-text("...")` and `text=...`. The first visible
  match wins. Any other engine (xpath=, nth=, >>) raises, naming what is supported.

READING A PAGE
- Prefer `snapshot` and `find` over `screenshot`. An image costs about 1,000 tokens,
  carries no uid to act on, and cannot be searched. Screenshot only to judge layout,
  rendering or a picture.
- `get_element` reads 1 property of an element and `get_html(mode="text", selector=...)`
  reads the text of 1 region. Reach for `evaluate` only when no tool answers the
  question: it is the most expensive and most fragile option.

ACTING
- `click`, `click_at`, `fill` and `navigate` take `observe`: "none" (default),
  "snapshot" (fresh uid tree) or "text" (page text). Both save the follow-up read and
  both add up to 4000 chars to the result, truncated with a note when the page is
  bigger. That is the trade: keep observe="none" when you know what the action did.
- `click` and `fill` take exactly 1 of `uid` or `selector`.
- `new_page` opens a tab and `close_page` closes 1. Close tabs you are done with:
  an open tab keeps its memory, listeners and monitors alive all session.

UPLOADING
- Never click a site's "Add media" / "Upload" button: it opens an OS dialog no tool
  can drive. Call `upload_file` with selector="input[type=file]" (a hidden input is
  accepted) or the uid of the input's label.
- `file_path` is an absolute native path on the machine running this server, e.g.
  C:\\Users\\you\\Pictures\\post.png or /home/you/post.png; quotes from Explorer's
  "Copy as path" are accepted. A file attached to the chat has no disk path: ask the
  user for one.

ERRORS
- A failing tool returns 1 line, "Error: <Type>: <message>" or "Timeout: <message>",
  as its normal result. Nothing is raised, so read the returned string.
"""

# Appended only when a Bitwarden vault is configured: a user who never opted in pays
# nothing for the 2 credential tools, in the tool list or here.
CREDENTIAL_INSTRUCTIONS = """\
CREDENTIALS
- `list_credentials` names the vault logins matching the current page; `fill_credential`
  types 1 field of 1 of them into the page without showing it to you. Never ask the
  user for a password these tools can fill.
- "locked: <account>" means the user must run `mcp-camoufox bitwarden unlock <account>`:
  tell them, do not retry. "refused: ..." is final for that page.
"""

# Appended only when CAMOUFOX_CAPMONSTER_KEY is set: an agent should wait for the
# background solve rather than abandon the page or try to solve the captcha by hand.
CAPTCHA_INSTRUCTIONS = """\
CAPTCHAS
- reCAPTCHA, hCaptcha and Turnstile are solved automatically in the background when a page
  shows one; wait and reload rather than trying to solve it yourself. Pass
  navigate(captcha_solver=false) to opt a profile out.
- "captcha solver off: <reason>" in a `navigate` or `list_sessions` result means nothing is
  solved in that browser: its extension was not safe to load. Do not wait for a solve.
"""


def server_instructions(config: ServerConfig) -> str:
    """The instructions this configuration advertises; opt-in blocks only when configured."""
    parts = [SERVER_INSTRUCTIONS]
    if config.bitwarden is not None:
        parts.append(CREDENTIAL_INSTRUCTIONS)
    if config.capmonster_key is not None:
        parts.append(CAPTCHA_INSTRUCTIONS)
    return "\n".join(parts)


def build_deps(config: ServerConfig) -> ToolDeps:
    """Build the injected tool dependencies (telemetry + session manager).

    With Bitwarden accounts configured, the credential vault too. Unconfigured, no
    credentials module is imported, so neither ``keyring`` nor ``bw`` is ever touched.
    """
    telemetry = TelemetryLogger(config.logs_dir)
    sessions = SessionManager(
        config,
        on_closed=_session_closed_marker(telemetry),
        on_deleted=_profile_deleted_marker(telemetry),
    )
    if config.bitwarden is None:
        return ToolDeps(config=config, sessions=sessions, telemetry=telemetry)

    from camoufox_mcp.credentials.factory import build_credential_vault

    return ToolDeps(
        config=config,
        sessions=sessions,
        telemetry=telemetry,
        credentials=build_credential_vault(config.bitwarden),
    )


def _session_closed_marker(telemetry: TelemetryLogger) -> Callable[[str, str], None]:
    """The observer the session manager notifies when a profile's browser is gone.

    The record is built here, next to ``server_start``, and not in the manager: the
    session layer owns when a browser dies, this file owns what the log says about
    it. ``TelemetryLogger.log`` is best-effort and never raises.
    """

    def on_closed(profile: str, reason: str) -> None:
        telemetry.log(
            UsageRecord(
                ts=now_iso(),
                profile=profile,
                tool="session_closed",
                args={"reason": reason},
                duration_ms=0.0,
                ok=True,
                error=None,
                result=None,
            )
        )

    return on_closed


def _profile_deleted_marker(telemetry: TelemetryLogger) -> Callable[[ProfileDeletion], None]:
    """The observer told of each profile directory the retention deleted.

    Written to ``_server.jsonl`` (``profile=None``): the profile is gone, and its name
    may be reused by a fresh one whose own log must not start with its predecessor's end.
    """

    def on_deleted(deletion: ProfileDeletion) -> None:
        telemetry.log(
            UsageRecord(
                ts=now_iso(),
                profile=None,
                tool="profile_deleted",
                args={
                    "profile": deletion.profile,
                    "reason": deletion.reason,
                    "unused_days": deletion.unused_days,
                },
                duration_ms=0.0,
                ok=True,
                error=None,
                result=None,
            )
        )

    return on_deleted


def build_server(config: ServerConfig, deps: ToolDeps | None = None) -> FastMCP:
    """Compose the FastMCP server: dependencies, lifespan and tool registration.

    ``deps`` may be supplied by the daemon so it can reach the shared
    :class:`SessionManager` for its /health route and idle-TTL watchdog; when
    omitted a fresh set is built (the default stdio path).
    """
    deps = deps or build_deps(config)
    sessions = deps.sessions
    telemetry = deps.telemetry
    credentials = deps.credentials

    @asynccontextmanager
    async def lifespan(_server: FastMCP) -> AsyncIterator[dict[str, object]]:
        _log_server_start(config, telemetry)
        await asyncio.to_thread(remove_orphans)
        await ensure_browser_present(config)
        refresh = schedule_refresh(config)
        capmonster = schedule_capmonster_refresh(config)
        # Expired vault keys are locked and forgotten even when no tool touches them.
        expiry = asyncio.create_task(credentials.keep_expiry()) if credentials is not None else None
        reaper = start_idle_reaper(config, sessions)
        sweeper = start_profile_sweeper(sessions)
        try:
            # Deliberately empty. Whatever is yielded here becomes
            # ``Context.lifespan_context``, FastMCP-visible from inside any tool body,
            # and publishing config/sessions/telemetry there was the one route from a
            # tool to the SessionManager that bypasses the injected ToolDeps. Nothing
            # ever read it. Injection at registration is the only supported path.
            yield {}
        finally:
            if refresh is not None:
                refresh.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await refresh
            if capmonster is not None:
                capmonster.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await capmonster
            await stop_task(sweeper)
            await stop_task(reaper)
            await sessions.shutdown()
            if expiry is not None:
                expiry.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await expiry
                with contextlib.suppress(TimeoutError):
                    await bounded(credentials.sweep_expired(), EXPIRY_SWEEP_DEADLINE_S)

    mcp = FastMCP(name=SERVER_NAME, instructions=server_instructions(config), lifespan=lifespan)
    register_all_tools(mcp, deps)
    return mcp


def _log_server_start(config: ServerConfig, telemetry: TelemetryLogger) -> None:
    """Write the ``server_start`` marker (config snapshot) to ``_server.jsonl``."""
    args: dict[str, object] = {
        "headless": config.headless,
        "data_dir": str(config.data_dir),
        "auto_update": config.auto_update,
        "addons": len(config.addon_urls),
        "proxy": redact_proxy(config.proxy),
    }
    if config.bitwarden is not None:
        # Only when opted in, so an unconfigured record stays exactly as it was.
        args["credentials"] = True
    if config.capmonster_key is not None:
        # A bool, never the key: the record must say captcha solving is on, not what key.
        args["captcha"] = True
    telemetry.log(
        UsageRecord(
            ts=now_iso(),
            profile=None,
            tool="server_start",
            args=args,
            duration_ms=0.0,
            ok=True,
            error=None,
            result=None,
        )
    )
