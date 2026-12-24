from __future__ import annotations

from typing import TYPE_CHECKING

from camoufox_mcp.sessions.errors import PLAYWRIGHT_TARGET_CLOSED_ERROR
from camoufox_mcp.tools._base import tool
from camoufox_mcp.tools._solver_note import solver_note
from camoufox_mcp.tools._tabs import format_tab_line

if TYPE_CHECKING:
    from fastmcp import FastMCP

    from camoufox_mcp.sessions import Session, SessionManager
    from camoufox_mcp.tools._base import ToolDeps


def register(mcp: FastMCP, deps: ToolDeps) -> None:
    @tool(mcp, deps)
    async def list_sessions() -> str:
        """List every live session, its tab count, and each tab's index, title and URL."""
        blocks = []
        for session in deps.sessions.list_sessions():
            block = await _session_block(deps.sessions, session)
            if block is not None:
                blocks.append(block)
        return "\n\n".join(blocks) if blocks else "No active sessions."


async def _session_block(sessions: SessionManager, session: Session) -> str | None:
    """The session's header and tab lines; ``None`` once it closed while being listed.

    The idle reaper closes browsers on its own schedule, so a profile live when the
    listing started can be gone by its turn. That is not a failure of the listing: the
    profile is simply no longer live. A closed browser still holding its place in the
    manager is a real fault, and is raised.
    """
    if sessions.get(session.profile) is not session:
        return None
    header = f"Session '{session.profile}' ({session.page_count} tab(s)){solver_note(session)}:"
    try:
        tab_lines = [f"  {await format_tab_line(info)}" for info in session.list_pages()]
    except PLAYWRIGHT_TARGET_CLOSED_ERROR:
        if sessions.get(session.profile) is session:
            raise
        return None
    return header + "\n" + "\n".join(tab_lines)
