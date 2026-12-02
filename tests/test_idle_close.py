"""The idle close, end to end: a real server with a short ``CAMOUFOX_SESSION_IDLE_TTL``.

Each wait is on an appearance (a profile gone from ``list_sessions``), the deadline only
a guardrail. A witness profile is what proves a reaper pass ran past the TTL, so no test
ever has to wait a duration to claim that something did NOT happen.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from fastmcp import Client

from tests.helpers import evaluate, goto_and_find, server_for, telemetry_records, tool_text
from tests.waits import poll_tool_until, poll_until

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

# Short enough that a reaper pass closes a profile within seconds, long enough that 2
# calls in a row never straddle it.
TTL_S = 2
# A cold launch in the reaper's path plus the TTL and 1 check interval, with room for a
# loaded runner. A guardrail, not an expectation.
CLOSE_DEADLINE_S = 45.0
NOTE = "Note: session closed after"
CLAUSE = "(session closed after"
# Not the suite's default locale, so a relaunch on the defaults would lose it.
LOCALE = "fr-FR"


def _idle_server(monkeypatch: pytest.MonkeyPatch, data_dir: Path) -> Client:
    return Client(server_for(monkeypatch, data_dir, CAMOUFOX_SESSION_IDLE_TTL=str(TTL_S)))


async def _closed(client: Client, profile: str) -> str:
    """The ``list_sessions`` text once ``profile`` is no longer in it."""
    return await poll_tool_until(
        client,
        "list_sessions",
        {},
        # An error is not a listing: its text lacks the profile's name too.
        lambda text: not text.startswith("Error") and f"Session '{profile}'" not in text,
        describe=f"the idle profile {profile!r} was not closed",
        deadline=CLOSE_DEADLINE_S,
    )


async def _close_reasons(data_dir: Path, profile: str) -> list[dict]:
    records = telemetry_records(data_dir / "logs" / f"{profile}.jsonl")
    return [r["args"] for r in records if r["tool"] == "session_closed"]


async def test_an_idle_profile_is_closed_and_its_next_call_says_so_once(
    monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    """Closed with reason ``idle``, directory kept, and only the first relaunch says so."""
    profile = "idle_note"
    async with _idle_server(monkeypatch, data_dir) as client:
        await client.call_tool("navigate", {"profile": profile, "url": f"{flask_server}/"})

        await _closed(client, profile)

        # The record is written once the browser is down, which is after the session
        # left the listing: wait for it to appear.
        closes, _ = await poll_until(
            lambda: _close_reasons(data_dir, profile), bool, deadline=CLOSE_DEADLINE_S
        )
        assert closes == [{"reason": "idle"}]
        assert (data_dir / "profiles" / profile).is_dir(), "the profile data must survive"

        # The file lock went with the browser: the relaunch is not refused as in use.
        first = tool_text(await client.call_tool("list_pages", {"profile": profile}))
        assert NOTE in first, first
        assert "tabs reset" in first, first
        assert "Error" not in first, first

        later = tool_text(await client.call_tool("list_pages", {"profile": profile}))
        assert NOTE not in later, later


async def test_a_keep_alive_profile_outlives_a_younger_idle_one(
    monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    """``keep_alive=true`` at launch exempts a profile from the idle close.

    The witness is launched after the kept profile, so it has been idle for less time:
    the pass that closes it saw the kept profile past the TTL too, and left it.
    """
    kept, witness = "idle_kept", "idle_witness"
    url = f"{flask_server}/"
    async with _idle_server(monkeypatch, data_dir) as client:
        await client.call_tool("navigate", {"profile": kept, "url": url, "keep_alive": True})
        await client.call_tool("navigate", {"profile": witness, "url": url})
        # Creation options apply at the first launch only: a late keep_alive is reported
        # as ignored, and the witness closing below proves it did not exempt it.
        late = tool_text(
            await client.call_tool("navigate", {"profile": witness, "url": url, "keep_alive": True})
        )
        assert "(options ignored: keep_alive; session already active)" in late, late

        listing = await _closed(client, witness)

        assert f"Session '{kept}'" in listing, listing
        records = telemetry_records(data_dir / "logs" / f"{kept}.jsonl")
        assert not [r for r in records if r["tool"] == "session_closed"]


async def test_a_call_in_flight_keeps_its_profile_past_the_ttl(
    monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    """A browser a call is still driving is never closed, however old its last stamp.

    The blocked ``wait_for`` starts before the witness is launched, so its profile's
    stamp is older than the witness's: the pass closing the witness saw the busy profile
    past the TTL as well. The call then completes on the browser it started on.
    """
    busy, witness = "idle_busy", "idle_late_witness"
    url = f"{flask_server}/"
    async with _idle_server(monkeypatch, data_dir) as client:
        await client.call_tool("navigate", {"profile": busy, "url": url})
        blocked = asyncio.ensure_future(
            client.call_tool(
                "wait_for",
                {
                    "profile": busy,
                    "condition": "predicate",
                    "expression": "window.__released === true",
                    "timeout": 120000,
                },
            )
        )
        await client.call_tool("navigate", {"profile": witness, "url": url})

        listing = await _closed(client, witness)

        assert f"Session '{busy}'" in listing, listing
        assert not blocked.done(), "the blocked call ended before the reaper could see it"
        await evaluate(client, busy, "window.__released = true")
        assert tool_text(await blocked) == "Condition met: predicate"


async def test_a_failing_first_call_says_so_and_the_relaunch_keeps_its_options(
    monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    """A stale uid after an idle close is explained in its own error, on 1 line, and the
    browser a non-navigate call relaunched has the creation options the closed one had.
    """
    profile = "idle_stale"
    async with _idle_server(monkeypatch, data_dir) as client:
        url = f"{flask_server}/login"
        await client.call_tool("navigate", {"profile": profile, "url": url, "locale": LOCALE})
        uid = await goto_and_find(client, url, profile, "Email")
        assert await evaluate(client, profile, "navigator.language") == f'"{LOCALE}"'

        await _closed(client, profile)

        stale = tool_text(await client.call_tool("click", {"profile": profile, "uid": uid}))
        assert stale.startswith("Error: "), stale
        assert f"unknown or stale uid '{uid}'" in stale, stale
        assert CLAUSE in stale, stale
        assert "tabs reset" in stale, stale
        assert "\n" not in stale, "an error stays on 1 line"

        language = await evaluate(client, profile, "navigator.language")
        assert language == f'"{LOCALE}"', "the relaunch dropped the profile's creation options"


async def test_a_screenshot_as_first_call_carries_the_note(
    monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    """An image result is a result too: the note comes as a text part before it."""
    profile = "idle_shot"
    async with _idle_server(monkeypatch, data_dir) as client:
        await client.call_tool("navigate", {"profile": profile, "url": f"{flask_server}/"})

        await _closed(client, profile)

        shot = await client.call_tool("screenshot", {"profile": profile})
        assert [part.type for part in shot.content] == ["text", "image"], shot.content
        assert NOTE in shot.content[0].text, shot.content[0].text

        later = await client.call_tool("screenshot", {"profile": profile})
        assert [part.type for part in later.content] == ["image"], later.content
