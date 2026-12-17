"""Shared vocabulary of the suite: env isolation, tool calls and the contract strings.

Anything that polls a condition lives in :mod:`tests.waits`; anything that stands in
for a page or a handle lives in :mod:`tests.fakes`.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    from pathlib import Path

    from fastmcp import Client, FastMCP
    from fastmcp.client.client import CallToolResult

    from camoufox_mcp.tools._base import ToolDeps

PROFILE = "test"

# TEST_FLASK_PORT lets parallel pytest invocations avoid binding the same port. Read
# here so the conftest fixture and a standalone ``python -m tests.server`` run agree.
FLASK_PORT = int(os.environ.get("TEST_FLASK_PORT", "5123"))

# The headers an observed action appends before its snapshot or its text block. They
# are a contract with the caller, so every module asserting on one reads it from here.
OBSERVATION_SNAPSHOT_MARK = "--- observation (snapshot) ---"
OBSERVATION_TEXT_MARK = "--- observation (text) ---"

# The mandated stale-uid string, and the way the @tool wrapper renders it. Both are
# templated from one source so a change to either cannot pass half the suite.
STALE_UID = "unknown or stale uid '{uid}'; take a new snapshot"
RENDERED_STALE_UID = f"Error: ValueError: {STALE_UID}"

# A display number that cannot exist on the runner: Firefox refuses to start on it,
# which is what gives every "the launch never falls back to the ambient DISPLAY"
# assertion its teeth.
ABSENT_DISPLAY = ":424"

# Grows the page body innerText past the 4000-char observe=text cap.
BIG_TEXT_JS = (
    "document.body.insertAdjacentHTML('beforeend', '<p>' + 'x'.repeat(5000) + '</p>'); 'ok'"
)

# Optional per-session CAMOUFOX_* vars an ambient environment might set; cleared so a
# test's config is derived only from the values isolate_camoufox_env sets explicitly.
_OPTIONAL_ENV_VARS = (
    "CAMOUFOX_PROXY",
    "CAMOUFOX_FINGERPRINT_OS",
    "CAMOUFOX_VIEWPORT",
    "CAMOUFOX_LOCALE",
    "CAMOUFOX_DAEMON_LEASE_INTERVAL",
    # The idle close is a per-test choice: an ambient short TTL would close browsers
    # mid-test in modules that never asked for it.
    "CAMOUFOX_SESSION_IDLE_TTL",
    # Same for the retention: an ambient 0 would delete profiles a test still reads.
    "CAMOUFOX_PROFILE_RETENTION_DAYS",
    # Credentials are opt-in: an ambient config must never switch them on in the default
    # suite, nor point a credential test at a real keyring.
    "CAMOUFOX_BITWARDEN_ACCOUNTS",
    "CAMOUFOX_BITWARDEN_DATA_ROOT",
    "CAMOUFOX_BITWARDEN_EXPIRY_HOURS",
    "CAMOUFOX_BITWARDEN_ALLOWLIST",
    "CAMOUFOX_BITWARDEN_KEYRING",
    # Captcha solving is opt-in: a real key in the host env must never leak into the
    # offline suite, where it would reach a real AMO fetch and a real CapMonster account.
    "CAMOUFOX_CAPMONSTER_KEY",
)


def isolate_camoufox_env(monkeypatch: pytest.MonkeyPatch, data_dir: Path, **overrides: str) -> None:
    """Point config at an isolated ``data_dir`` and clear inherited CAMOUFOX_* vars.

    Applies auto_update=false plus the data dir, then any ``overrides`` (full env var
    names, e.g. ``CAMOUFOX_HEADLESS="virtual"``), and finally deletes the optional
    vars no override set, so the host environment never leaks.

    ``CAMOUFOX_HEADLESS`` is 1 of the 3 inherited vars kept on purpose: it defaults to
    ``"true"`` so a bare run is deterministic and display-less, but an ambient value is
    honoured so the whole suite can be run under ``CAMOUFOX_HEADLESS=virtual`` (the
    recommended invisible Linux mode). Hard-setting it made that run a no-op that looked
    like coverage. A test whose assertion depends on a specific mode must pass it as an
    override rather than rely on the default.

    ``CAMOUFOX_BUNDLED_ADDONS`` and ``CAMOUFOX_ADDON_URLS`` are the others, and their
    defaults here are NOT the product's: the suite's browsers hold no extension at all
    unless a test asks for one, neither Camoufox's bundled uBlock Origin nor the cookie
    banner blocker this server installs. The browser starts its extensions without
    waiting for them, so each acts on a page in its own time. The cookie one adds a class
    to the root element: measured on 159.0-beta.43 under load, 2 ``get_html`` reads of 1
    static page, made after ``navigate`` returned, differed by ``class=" idc0_343"`` on
    ``<html>``, which that extension's own script sets. It is also downloaded from the
    network into each test's own data dir, by a suite that otherwise runs offline. uBlock
    Origin suspends every request of a tab while it loads its filter lists, at each
    launch, and the browser installs it without waiting for it: the first navigation of
    a fresh browser slips through and whatever the page asks for next is held. Measured
    on 159.0-beta.43 with a bare driver and a tab fetching every 100 ms, on 16 cores
    under a load average of 57 to 74: the hold began 1 to 17 s after the launch returned
    and lasted 24 and 33 s on a new profile, 10 and 12 s on a relaunched one; no request
    was held without the extension. A suite that launches a browser per test and asserts
    on its second request would then be timing that extension, which is what failed here
    under that load: a second ``navigate`` out of its 30 s and a fetch out of a 15 s
    poll. So the hold is left to the tests that are about the extension
    (:mod:`tests.test_block_trackers`, the control arm of :mod:`tests.test_no_markers`),
    which ask for it by name and wait for it by appearance.
    ``CAMOUFOX_BUNDLED_ADDONS=true make test`` runs everything with it, and an ambient
    ``CAMOUFOX_ADDON_URLS`` with whatever it names.
    """
    env = {
        "CAMOUFOX_HEADLESS": os.environ.get("CAMOUFOX_HEADLESS") or "true",
        "CAMOUFOX_BUNDLED_ADDONS": os.environ.get("CAMOUFOX_BUNDLED_ADDONS") or "false",
        "CAMOUFOX_ADDON_URLS": os.environ.get("CAMOUFOX_ADDON_URLS", ""),
        "CAMOUFOX_AUTO_UPDATE": "false",
        "CAMOUFOX_DATA_DIR": str(data_dir),
        **overrides,
    }
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    for var in _OPTIONAL_ENV_VARS:
        if var not in overrides:
            monkeypatch.delenv(var, raising=False)


def server_for(monkeypatch: pytest.MonkeyPatch, data_dir: Path, **env: str) -> FastMCP:
    """An in-process server bound to an isolated config, with ``env`` applied first.

    ``ServerConfig.from_env`` reads the environment when it is called, so the imports
    stay at module scope and only the read is ordered after ``isolate_camoufox_env``.
    """
    isolate_camoufox_env(monkeypatch, data_dir, **env)

    from camoufox_mcp.bootstrap import build_server
    from camoufox_mcp.config import ServerConfig

    return build_server(ServerConfig.from_env())


def deps_for(monkeypatch: pytest.MonkeyPatch, data_dir: Path, **env: str) -> ToolDeps:
    """The dependencies :func:`server_for` would build, kept for the test to reach.

    Pass them to ``build_server(deps.config, deps)``: the server then runs on the very
    :class:`SessionManager` the test holds, which is what
    :func:`evaluate_in_driver_world` needs.
    """
    isolate_camoufox_env(monkeypatch, data_dir, **env)

    from camoufox_mcp.bootstrap import build_deps
    from camoufox_mcp.config import ServerConfig

    return build_deps(ServerConfig.from_env())


async def evaluate_in_driver_world(deps: ToolDeps, expression: str) -> Any:
    """Run ``expression`` in the world this server's own DOM code runs in, on PROFILE.

    A test that instruments the element store (wraps a built-in before ``00_boot.js``
    captures it, counts the calls it makes) has to install the wrapper where the store
    runs. The ``evaluate`` tool cannot reach there on a build that evaluates in a world
    of its own (159 and later): it addresses the page's world, which never sees a call
    the store makes, by design. On an older build both are the page's world.
    """
    session = deps.sessions.get(PROFILE)
    assert session is not None, "open a page on PROFILE before instrumenting it"
    return await session.active_page.evaluate(expression)


def find_uid(snapshot: str, label: str) -> str | None:
    """The UID on the first snapshot line holding ``label``, or ``None`` when none does."""
    for line in snapshot.splitlines():
        if label.lower() in line.lower():
            match = re.search(r"e\d+", line)
            if match:
                return match.group()
    return None


def extract_uid(snapshot: str, label: str) -> str:
    """Find the UID for an element containing `label` in the snapshot text."""
    uid = find_uid(snapshot, label)
    if uid is None:
        msg = f"No UID found for label {label!r} in snapshot:\n{snapshot}"
        raise ValueError(msg)
    return uid


def uids(text: str) -> list[str]:
    """Every uid the rendered text names, in the order it rendered them."""
    return re.findall(r"\be\d+\b", text)


def _lines_with(text: str, needle: str) -> list[str]:
    return [line for line in text.splitlines() if needle in line]


def line_with(text: str, needle: str) -> str:
    """The one line holding ``needle``, asserting there is exactly one."""
    found = _lines_with(text, needle)
    assert len(found) == 1, f"expected exactly 1 line holding {needle!r}, got {found}"
    return found[0]


def tool_text(result: CallToolResult) -> str:
    """Extract text from a CallToolResult (.data is the text string)."""
    return result.data


async def evaluate(client: Client, profile: str, script: str) -> str:
    """Run the ``evaluate`` tool for ``profile`` and return its text output."""
    return tool_text(await client.call_tool("evaluate", {"profile": profile, "script": script}))


async def text_content(client: Client, profile: str, element_id: str) -> str:
    """Return the ``textContent`` of ``#element_id`` on the active page."""
    return await evaluate(client, profile, f"document.getElementById({element_id!r}).textContent")


async def open_page(client: Client, url: str, profile: str = PROFILE) -> None:
    """Navigate ``profile``'s active tab to ``url``."""
    await client.call_tool("navigate", {"url": url, "profile": profile})


async def snapshot_text(client: Client, profile: str = PROFILE, **kwargs: object) -> str:
    """The rendered snapshot of ``profile``'s active tab."""
    return tool_text(await client.call_tool("snapshot", {"profile": profile, **kwargs}))


async def open_and_snapshot(client: Client, url: str, profile: str = PROFILE) -> str:
    """Navigate to ``url`` and return the snapshot of what landed."""
    await open_page(client, url, profile)
    return await snapshot_text(client, profile)


async def goto_and_find(client: Client, url: str, profile: str, label: str) -> str:
    """Navigate to ``url`` and return the UID matching ``label`` once a snapshot holds it.

    Under machine contention the first snapshot after a fresh session's navigation has
    been seen without the page's controls, so the label's appearance is what is waited
    for, deadline as guardrail, and the last snapshot is the failure's diagnostic.
    """
    # :mod:`tests.waits` imports ``tool_text`` from here, so the poller is imported at
    # call time rather than at module scope.
    from tests.waits import poll_until

    await open_page(client, url, profile)
    snapshot, _ = await poll_until(
        lambda: snapshot_text(client, profile), lambda text: find_uid(text, label) is not None
    )
    return extract_uid(snapshot, label)


async def call_within(client: Client, tool: str, args: dict[str, object], budget: float) -> str:
    """Call ``tool`` with a guardrail on the clock instead of a stopwatch on it.

    ``assert elapsed < k`` around a call makes the runner's load part of the verdict:
    a correct implementation on a busy machine then reads exactly like a regression
    that reinstated an unbounded wait. The bound belongs here, where expiry fails
    loudly and the verdict stays the returned text.
    """
    try:
        result = await asyncio.wait_for(client.call_tool(tool, args), budget)
    except TimeoutError:
        pytest.fail(f"{tool} did not answer within its {budget:g}s guardrail")
    return tool_text(result)


def telemetry_records(log_file: Path) -> list[dict]:
    """Every record a profile's telemetry log holds, in the order they were written."""
    lines = [line for line in log_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [json.loads(line) for line in lines]


def last_telemetry_record(log_file: Path) -> dict:
    """The record the call just made, asserting the log is not empty."""
    records = telemetry_records(log_file)
    assert records, f"telemetry log {log_file} is empty"
    return records[-1]
