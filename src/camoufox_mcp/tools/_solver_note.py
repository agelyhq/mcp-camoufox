from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from camoufox_mcp.sessions import Session


def solver_note(session: Session) -> str:
    """``" (captcha solver off: ...)"`` when a wanted solver was not loaded, else ``""``."""
    if session.solver_problem is None:
        return ""
    return f" (captcha solver off: {session.solver_problem})"
