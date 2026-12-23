"""1 profile, 2 server processes: the second is refused, and costs the first nothing."""

from __future__ import annotations

from typing import TYPE_CHECKING

from tests.helpers import evaluate, isolate_camoufox_env, tool_text
from tests.profile_disk import meta_file
from tests.stdio_server import stdio_client

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

PROFILE = "shared"
REFUSED = f"Error: ProfileInUseError: profile '{PROFILE}' is locked by another process"
SESSION_ID_JS = "document.getElementById('session-id').textContent"


async def test_a_profile_open_in_another_process_is_refused_until_it_closes(
    monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    isolate_camoufox_env(monkeypatch, data_dir)
    url = f"{flask_server}/profile"
    navigate = {"profile": PROFILE, "url": url}
    async with stdio_client() as owner, stdio_client() as other:
        await owner.call_tool("navigate", navigate)
        signed_in = await evaluate(owner, PROFILE, SESSION_ID_JS)
        stored = meta_file(data_dir, PROFILE).read_text(encoding="utf-8")

        # The exact line an agent is told to look for, from the tool that opens a profile
        # and from one that would relaunch it.
        refused = await other.call_tool("navigate", {**navigate, "retention_days": 0})
        assert tool_text(refused) == REFUSED
        assert tool_text(await other.call_tool("snapshot", {"profile": PROFILE})) == REFUSED
        assert tool_text(await other.call_tool("list_sessions", {})) == "No active sessions."
        closed = tool_text(await other.call_tool("close_session", {"profile": PROFILE}))
        assert "no active session" in closed.lower(), closed
        assert meta_file(data_dir, PROFILE).read_text(encoding="utf-8") == stored, (
            "a refused navigate rewrote the owner's retention"
        )

        # Only that profile is refused, and its owner never noticed.
        free = tool_text(await other.call_tool("navigate", {"profile": "free", "url": url}))
        assert free.startswith("Navigated to: Profile Test"), free
        assert await evaluate(owner, PROFILE, SESSION_ID_JS) == signed_in

        await owner.call_tool("close_session", {"profile": PROFILE})
        taken = tool_text(await other.call_tool("navigate", navigate))
        assert taken.startswith("Navigated to: Profile Test"), taken
        assert await evaluate(other, PROFILE, SESSION_ID_JS) == signed_in, "the login was lost"
        assert tool_text(await owner.call_tool("snapshot", {"profile": PROFILE})) == REFUSED
