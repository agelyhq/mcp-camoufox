"""A one-time code generated as late as possible, with room left to submit it.

``bw get totp`` computes the code when it runs, and a ``bw`` call takes seconds: a code
generated near the end of its period can expire before the form that carries it is
submitted. So the code is asked for only once every other gate has passed, right before
typing, and never with less than :data:`MIN_REMAINING_S` left in its period: when the
clock is closer to the boundary than that, the next period is waited for first. If the
``bw`` call itself crossed a boundary, or ended too close to one, the code is asked for
once more at the start of the next period. The wait polls the clock and is bounded by
1 period.
"""

from __future__ import annotations

import asyncio
import time
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urlsplit

from camoufox_mcp.credentials.bw_cli import BwNotFoundError
from camoufox_mcp.credentials.bw_output import decode_text
from camoufox_mcp.credentials.secret import Secret

if TYPE_CHECKING:
    from collections.abc import Callable

    from camoufox_mcp.config_bitwarden import AccountConfig
    from camoufox_mcp.credentials.bw_cli import BwRunner

DEFAULT_PERIOD_S = 30
MIN_REMAINING_S = 5.0
_MAX_PERIOD_S = 300
_POLL_S = 0.05


def totp_period(seed: str) -> int:
    """The period of a TOTP seed: an ``otpauth://`` URI's ``period``, else 30 seconds."""
    parts = urlsplit(seed.strip())
    if parts.scheme.lower() != "otpauth":
        return DEFAULT_PERIOD_S
    raw = parse_qs(parts.query).get("period", [""])[0]
    try:
        period = int(raw)
    except ValueError:
        return DEFAULT_PERIOD_S
    return period if 0 < period <= _MAX_PERIOD_S else DEFAULT_PERIOD_S


class TotpIssuer:
    """Ask ``bw`` for an item's current code, timed against its period."""

    def __init__(
        self,
        runner: BwRunner,
        clock: Callable[[], float] = time.time,
        min_remaining_s: float = MIN_REMAINING_S,
    ) -> None:
        self._runner = runner
        self._clock = clock
        self._min_remaining_s = min_remaining_s

    async def issue(
        self, account: AccountConfig, session: Secret, item_id: str, period: int
    ) -> Secret | None:
        """The code, or ``None`` when ``bw`` has none for the item."""
        await self._room_in(period)
        started = self._clock()
        code = await self._ask(account, session, item_id)
        if code is None or self._usable(started, self._clock(), period):
            return code
        await self._room_in(period)
        return await self._ask(account, session, item_id)

    def _usable(self, started: float, ended: float, period: int) -> bool:
        same_period = started // period == ended // period
        return same_period and _remaining(ended, period) >= self._min_remaining_s

    async def _room_in(self, period: int) -> None:
        """Return once the current period has at least the minimum left."""
        now = self._clock()
        if _remaining(now, period) >= self._min_remaining_s:
            return
        boundary = (now // period + 1) * period
        for _ in range(int(period / _POLL_S) + 1):
            if self._clock() >= boundary:
                return
            await asyncio.sleep(_POLL_S)

    async def _ask(self, account: AccountConfig, session: Secret, item_id: str) -> Secret | None:
        try:
            raw = await self._runner.run(account, ("get", "totp", item_id), session)
        except BwNotFoundError:
            return None
        code = decode_text(raw).strip()
        return Secret(code) if code else None


def _remaining(now: float, period: int) -> float:
    return period - (now % period)
