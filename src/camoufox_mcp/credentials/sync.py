"""``bw sync`` before an account's vault is read, so a revocation reaches this server.

``bw`` reads a local copy of the vault, refreshed only by ``bw sync``: without one, an
item removed from the allowlisted collection, or a collection access withdrawn, stays
listable and fillable from the copy of the last login. Every listing and every resolve
therefore syncs first, at most once per :data:`SYNC_INTERVAL_S` per account: a sync is
a network round trip on top of the ``bw`` start-up every call already pays.

The throttle remembers WHEN an account last synced, never anything the vault holds. A
sync that fails fails the call (fail closed): a vault that cannot be refreshed may
still hold an access that was withdrawn.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

    from camoufox_mcp.config_bitwarden import AccountConfig
    from camoufox_mcp.credentials.bw_cli import BwRunner
    from camoufox_mcp.credentials.secret import Secret

# How stale the local vault copy may be when it is read: the longest a revocation made
# in Bitwarden takes to withdraw an item from this server.
SYNC_INTERVAL_S = 60.0


class VaultSync:
    """Run ``bw sync`` for an account unless it synced within ``interval_s``."""

    def __init__(
        self,
        runner: BwRunner,
        clock: Callable[[], float] = time.monotonic,
        interval_s: float = SYNC_INTERVAL_S,
    ) -> None:
        self._runner = runner
        self._clock = clock
        self._interval_s = interval_s
        self._last: dict[str, float] = {}

    async def ensure(self, account: AccountConfig, session: Secret) -> None:
        """Sync ``account`` if its copy is older than the interval.

        Raises whatever :meth:`BwRunner.run` raises; a failed sync is not remembered.
        """
        last = self._last.get(account.name)
        if last is not None and 0 <= self._clock() - last < self._interval_s:
            return
        await self._runner.run(account, ("sync",), session)
        self._last[account.name] = self._clock()
