"""When a profile is due for deletion: the pure rule, on numbers alone.

Kept apart from the disk and lock work in ``profile_retention.py`` so the rule reads in
1 place. Every ambiguity resolves towards keeping the profile: a deletion is the one
irreversible thing this server does.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from camoufox_mcp.config_sessions import RETENTION_NEVER

if TYPE_CHECKING:
    from camoufox_mcp.sessions.retention_store import ProfileMeta

SECONDS_PER_DAY = 86_400
REASON_RETENTION_0 = "retention_0"
REASON_EXPIRED = "expired"


def most_conservative(first: int, second: int) -> int:
    """The retention keeping a profile longest: ``-1`` beats any number, else the larger."""
    if RETENTION_NEVER in (first, second):
        return RETENTION_NEVER
    return max(first, second)


def effective_days(meta: ProfileMeta, server_default: int) -> int:
    """The retention ``meta``'s profile is held to by a sweeper defaulting to ``server_default``.

    A stored choice wins. A profile that never chose follows the most conservative of
    the default of the process that last stamped it and the sweeper's own: processes
    sharing a data dir with different defaults then never delete what one of them keeps.
    """
    if meta.retention_days is not None:
        return meta.retention_days
    return most_conservative(meta.default_days, server_default)


def due_reason(days: int, last_used: float, now: float) -> str | None:
    """Why a profile with retention ``days``, last used at ``last_used``, must go now.

    ``None`` keeps it. Strictly past ``days`` whole days: 2 days keeps a profile closed
    on Friday at 18:00 until Sunday at 18:00, and the next sweep after that deletes it.
    """
    if days == RETENTION_NEVER:
        return None
    if days == 0:
        return REASON_RETENTION_0
    return REASON_EXPIRED if now - last_used > days * SECONDS_PER_DAY else None
