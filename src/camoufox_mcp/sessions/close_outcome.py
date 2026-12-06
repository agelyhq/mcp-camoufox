"""What closing a profile's browser did to the profile's data on disk."""

from __future__ import annotations

from enum import Enum


class CloseOutcome(Enum):
    """The result of ``SessionManager.close_session``.

    ``NOT_OPEN``: this process ran no browser for the profile. ``KEPT``: closed, the
    directory stays for reuse. ``DELETED``: closed, then deleted (retention 0).
    ``REVIEW_FAILED``: closed, but the retention review raised; it was logged, the
    directory is still on disk and the next sweep reviews it again.
    """

    NOT_OPEN = "not_open"
    KEPT = "kept"
    DELETED = "deleted"
    REVIEW_FAILED = "review_failed"
