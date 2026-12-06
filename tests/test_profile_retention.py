"""Profile retention end to end: a real server, real Camoufox, the tools an agent calls.

Every wait is on an appearance through :func:`tests.waits.poll_until`; days of disuse
are covered on injected clocks in ``tests/test_retention_sweep.py``.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from fastmcp import Client

from camoufox_mcp.sessions.profile_trash import TRASH_DIR_NAME
from camoufox_mcp.sessions.retention_store import ProfileMeta, RetentionStore
from tests.helpers import server_for, telemetry_records, tool_text
from tests.waits import poll_tool_until, poll_until

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

IDLE_TTL_S = 2
CLOSE_DEADLINE_S = 45.0
RETENTION_LOGGER = "camoufox_mcp.sessions.profile_retention"


def _retention(data_dir: Path, profile: str) -> int | None | str:
    """The stored retention, or ``"absent"`` when the profile has no metadata."""
    meta = RetentionStore(data_dir).read(profile)
    return "absent" if meta is None else meta.retention_days


def _deletions(data_dir: Path) -> list[dict]:
    records = telemetry_records(data_dir / "logs" / "_server.jsonl")
    return [r for r in records if r["tool"] == "profile_deleted"]


async def test_retention_0_is_deleted_by_close_session_and_says_so(
    monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    profile = "ret_zero"
    async with Client(server_for(monkeypatch, data_dir)) as client:
        await client.call_tool(
            "navigate", {"profile": profile, "url": f"{flask_server}/", "retention_days": 0}
        )
        assert _retention(data_dir, profile) == 0

        closed = tool_text(await client.call_tool("close_session", {"profile": profile}))

        assert closed == f"Closed session '{profile}' (profile data deleted: retention 0).", closed
        assert not (data_dir / "profiles" / profile).exists()
        assert _retention(data_dir, profile) == "absent"
        [record] = _deletions(data_dir)
        assert record["profile"] is None
        assert record["args"] == {"profile": profile, "reason": "retention_0", "unused_days": 0.0}


async def test_a_failed_deletion_at_close_is_logged_reported_and_retried_at_the_next_start(
    monkeypatch: pytest.MonkeyPatch,
    data_dir: Path,
    flask_server: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The tool result stays clean and truthful; the failure goes to the server log only.

    A file where the trash directory belongs fails the rename. Once it is gone, the
    next server's startup sweep finishes the deletion.
    """
    profile = "ret_zero_failing"
    profile_dir = data_dir / "profiles" / profile
    blocker = data_dir / "profiles" / TRASH_DIR_NAME
    caplog.set_level(logging.WARNING, logger=RETENTION_LOGGER)
    async with Client(server_for(monkeypatch, data_dir)) as client:
        await client.call_tool(
            "navigate", {"profile": profile, "url": f"{flask_server}/", "retention_days": 0}
        )
        blocker.write_text("not a directory")

        result = await client.call_tool("close_session", {"profile": profile})

    closed = tool_text(result)
    assert not result.is_error, closed
    assert closed == (
        f"Closed session '{profile}' (profile data still on disk: its retention check "
        "failed, retried at the next sweep)."
    ), closed
    warnings = [r.getMessage() for r in caplog.records if r.name == RETENTION_LOGGER]
    assert f"Retention review of {profile} failed; retried next sweep" in warnings, warnings
    assert profile_dir.is_dir()
    assert _retention(data_dir, profile) == 0
    assert _deletions(data_dir) == []

    blocker.unlink()
    async with Client(server_for(monkeypatch, data_dir)):

        async def deletions() -> list[dict]:
            return _deletions(data_dir)

        records, seen = await poll_until(deletions, bool, deadline=CLOSE_DEADLINE_S)
    assert seen, "the startup sweep never retried the deletion"
    assert records[0]["args"]["reason"] == "retention_0"
    assert not profile_dir.exists()


async def test_the_default_keeps_a_closed_profile(
    monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    profile = "ret_default"
    async with Client(server_for(monkeypatch, data_dir)) as client:
        await client.call_tool("navigate", {"profile": profile, "url": f"{flask_server}/"})
        closed = tool_text(await client.call_tool("close_session", {"profile": profile}))

        assert closed == f"Closed session '{profile}' (profile data preserved on disk).", closed
        assert (data_dir / "profiles" / profile).is_dir()
        assert _retention(data_dir, profile) is None, "stamped, following the server default"
        assert _deletions(data_dir) == []


async def test_retention_set_on_an_open_profile_survives_a_restart(
    monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    """Applied to an active profile, never reported as ignored; null keeps it.

    The second server deletes at close by default, so only the stored -1 keeps the
    profile: that is what proves the choice was read back after the restart.
    """
    profile = "ret_signed_in"
    url = f"{flask_server}/"
    async with Client(server_for(monkeypatch, data_dir)) as client:
        await client.call_tool("navigate", {"profile": profile, "url": url})
        kept = tool_text(
            await client.call_tool(
                "navigate", {"profile": profile, "url": url, "retention_days": -1}
            )
        )
        assert "options ignored" not in kept, kept
        assert _retention(data_dir, profile) == -1

    restarted = server_for(monkeypatch, data_dir, CAMOUFOX_PROFILE_RETENTION_DAYS="0")
    async with Client(restarted) as client:
        await client.call_tool("navigate", {"profile": profile, "url": url, "retention_days": None})
        assert _retention(data_dir, profile) == -1, "null must keep the stored value"
        closed = tool_text(await client.call_tool("close_session", {"profile": profile}))

    assert "preserved on disk" in closed, closed
    assert (data_dir / "profiles" / profile).is_dir()


async def test_an_invalid_retention_is_refused_before_any_side_effect(
    monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    profile = "ret_invalid"
    async with Client(server_for(monkeypatch, data_dir)) as client:
        for value in (-2, True, "2"):
            result = await client.call_tool(
                "navigate",
                {"profile": profile, "url": f"{flask_server}/", "retention_days": value},
                raise_on_error=False,
            )
            # -2 reaches our 1-line error; a bool or a string is refused by the
            # strict schema before the tool body runs.
            text = " ".join(part.text for part in result.content)
            assert result.is_error or text.startswith("Error: ValueError: invalid retention_days")
            assert "Navigated" not in text, text

        listing = tool_text(await client.call_tool("list_sessions", {}))
        assert f"Session '{profile}'" not in listing, listing
        assert not (data_dir / "profiles" / profile).exists()
        assert _retention(data_dir, profile) == "absent"


async def test_retention_0_is_deleted_at_an_idle_close_and_the_next_call_says_so(
    monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    profile = "ret_idle"
    server = server_for(monkeypatch, data_dir, CAMOUFOX_SESSION_IDLE_TTL=str(IDLE_TTL_S))
    async with Client(server) as client:
        await client.call_tool(
            "navigate", {"profile": profile, "url": f"{flask_server}/", "retention_days": 0}
        )
        await poll_tool_until(
            client,
            "list_sessions",
            {},
            lambda text: not text.startswith("Error") and f"Session '{profile}'" not in text,
            describe=f"the idle profile {profile!r} was not closed",
            deadline=CLOSE_DEADLINE_S,
        )

        async def deletions() -> list[dict]:
            return _deletions(data_dir)

        records, seen = await poll_until(deletions, bool, deadline=CLOSE_DEADLINE_S)
        assert seen, "no profile_deleted record after the idle close"
        assert records[0]["args"]["reason"] == "retention_0"
        assert not (data_dir / "profiles" / profile).exists()

        first = tool_text(await client.call_tool("list_pages", {"profile": profile}))
        assert "profile deleted (retention 0)" in first, first
        assert "signed out" in first, first
        assert _retention(data_dir, profile) == 0, "the relaunch keeps the chosen retention"


async def test_the_instructions_name_the_retention(
    monkeypatch: pytest.MonkeyPatch, data_dir: Path
) -> None:
    async with Client(server_for(monkeypatch, data_dir)) as client:
        instructions = client.initialize_result.instructions or ""
    assert "CAMOUFOX_PROFILE_RETENTION_DAYS" in instructions
    assert "retention_days=-1" in instructions


def test_metadata_is_written_outside_the_profile(data_dir: Path) -> None:
    """Nothing we keep lands where the browser, and so a page, can read it."""
    RetentionStore(data_dir).write("outside", ProfileMeta(-1, 1.0, 2))
    assert not (data_dir / "profiles").exists()
    assert (data_dir / "profile_meta" / "outside.json").is_file()
