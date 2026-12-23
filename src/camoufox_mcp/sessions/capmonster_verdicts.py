"""What was found out about each cached CapMonster version, one small file per version.

Kept beside the bundles, so every server process sharing the data directory reads the same
verdicts, and under the patch revision, so a new revision starts from none. A verdict lost
to a race or an unwritable disk only costs a new check: nothing but a read ``SAFE`` lets a
bundle have the client key.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

logger = logging.getLogger(__name__)

# A check that could not conclude (a browser too slow to start) is not repeated at every
# launch: each one would wait for it.
UNPROVEN_RETRY_S = 3600


class Outcome(StrEnum):
    SAFE = "safe"
    REFUSED = "refused"
    UNPROVEN = "unproven"


@dataclass(frozen=True)
class Verdict:
    """``reason`` is shown to the caller; ``browser`` is the build the check ran on."""

    outcome: Outcome
    reason: str = ""
    browser: str = ""
    at: float = field(default_factory=time.time)

    def stands_for(self, browser: str) -> bool:
        """Whether this verdict still answers for a launch on ``browser``."""
        if self.outcome is Outcome.REFUSED:
            return True
        if self.outcome is Outcome.UNPROVEN and time.time() - self.at > UNPROVEN_RETRY_S:
            return False
        return self.browser == browser


def read_verdict(root: Path, version: str) -> Verdict | None:
    """The recorded verdict on ``version``; ``None`` when there is none to rely on."""
    try:
        raw = json.loads(_path(root, version).read_text(encoding="utf-8"))
        return Verdict(**{**raw, "outcome": Outcome(raw["outcome"])})
    except (OSError, ValueError, KeyError, TypeError):
        return None


def write_verdict(root: Path, version: str, verdict: Verdict) -> None:
    try:
        root.mkdir(parents=True, exist_ok=True)
        _path(root, version).write_text(json.dumps(asdict(verdict)), encoding="utf-8")
    except OSError:
        logger.warning("Could not record the check of CapMonster %s", version, exc_info=True)


def forget_verdict(root: Path, version: str) -> None:
    """A verdict is about the bundle that was checked, never about the one replacing it."""
    _path(root, version).unlink(missing_ok=True)


def _path(root: Path, version: str) -> Path:
    return root / f"{version}.json"
