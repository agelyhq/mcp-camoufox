from __future__ import annotations

from typing import TYPE_CHECKING

from camoufox_mcp.sessions.close_outcome import CloseOutcome
from camoufox_mcp.tools._base import tool

if TYPE_CHECKING:
    from fastmcp import FastMCP

    from camoufox_mcp.tools._base import ToolDeps


def register(mcp: FastMCP, deps: ToolDeps) -> None:
    @tool(mcp, deps)
    async def close_session(profile: str) -> str:
        """Close the live browser for a profile and release its cross-process lock.

        Idempotent: closing an inactive profile succeeds quietly.
        """
        outcome = await deps.sessions.close_session(profile)
        if outcome is CloseOutcome.NOT_OPEN:
            return f"No active session for '{profile}'; nothing to close."
        return f"Closed session '{profile}' ({_DATA[outcome]})."


# What each close did to the profile's data on disk.
_DATA = {
    CloseOutcome.KEPT: "profile data preserved on disk",
    CloseOutcome.DELETED: "profile data deleted: retention 0",
    CloseOutcome.REVIEW_FAILED: (
        "profile data still on disk: its retention check failed, retried at the next sweep"
    ),
}
