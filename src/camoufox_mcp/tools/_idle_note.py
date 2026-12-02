"""The words telling an agent its profile was closed for inactivity and relaunched.

Owed to the first call after the relaunch whatever that call returns: a stale uid's
error is exactly when the agent most needs to learn its tabs went, and screenshot's
image is a result like any other.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from camoufox_mcp.sessions import SessionManager

_SECONDS_PER_MINUTE = 60


def with_idle_note(sessions: SessionManager, profile: Any, result: Any) -> Any:
    """``result`` with the note appended when ``profile`` is owed it, untouched otherwise.

    A string gets it on a line of its own; a list whose first part is text (screenshot's
    ``[note, image]``) gets it in that text; anything else (a bare image) is preceded by
    a text part carrying it.
    """
    idle_s = sessions.take_idle_close(profile)
    if idle_s is None:
        return result
    if isinstance(result, str):
        return f"{result}\n{_note(idle_s)}"
    if isinstance(result, list) and result and isinstance(result[0], str):
        return [f"{result[0]}\n{_note(idle_s)}", *result[1:]]
    parts = result if isinstance(result, list) else [result]
    return [_note(idle_s), *parts]


def with_idle_clause(sessions: SessionManager, profile: Any, error: str) -> str:
    """The 1-line ``error`` with the note folded in when ``profile`` is owed it."""
    idle_s = sessions.take_idle_close(profile)
    if idle_s is None:
        return error
    return f"{error} ({_facts(idle_s)})"


def _note(idle_s: float) -> str:
    return f"Note: {_facts(idle_s)}."


def _facts(idle_s: float) -> str:
    """Why every uid and tab index the agent holds is gone, which nothing else tells it."""
    minutes = round(idle_s / _SECONDS_PER_MINUTE)
    span = f"{minutes} min" if minutes >= 1 else f"{round(idle_s)} s"
    return f"session closed after {span} of inactivity; browser relaunched, tabs reset"
