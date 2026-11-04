"""The live session key of each account, enforcing the configured expiry.

This server never prompts and never unlocks: only ``mcp-camoufox bitwarden unlock`` puts
a key in the store. An expired key is used once more, to ``bw lock`` the vault it opened,
then forgotten. Nothing is cached between calls: the keyring is read every time.

Expiry is enforced on every read and, while the server runs, by :meth:`sweep`, which the
lifespan calls at start, every :data:`SWEEP_INTERVAL_S` and at shutdown: an account
nothing touches still gets locked and forgotten after its expiry.

A key is deleted only if it is still the one that failed or expired (compare-and-delete):
``mcp-camoufox bitwarden unlock`` runs in another process, and a fresh unlock landing
between our read and our delete must survive. The same holds for ``bw lock`` on an
expired key: the keyring is read again right before it, and a key that changed since is
left alone, since ``bw lock`` would kill every session of that data dir, the fresh one
included. What remains is a window of milliseconds (keyring has no atomic
compare-and-delete), and ``unlock`` closes it from its side by forgetting an expired key
before it prompts.

A key unlocked in another data dir than the account's (``unlock`` run from a shell with
another ``CAMOUFOX_BITWARDEN_DATA_ROOT``) reads as locked, with a log line naming both
directories: that key opens a vault this server never reads.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import TYPE_CHECKING

from camoufox_mcp.credentials.errors import CredentialError
from camoufox_mcp.deadlines import bounded

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from camoufox_mcp.config_bitwarden import AccountConfig
    from camoufox_mcp.credentials.bw_cli import BwRunner
    from camoufox_mcp.credentials.keystore import KeyStore, StoredKey
    from camoufox_mcp.credentials.secret import Secret

logger = logging.getLogger(__name__)

STORE_DEADLINE_S = 10.0
SWEEP_INTERVAL_S = 300.0


class SessionKeys:
    """Hand out an account's unexpired session key, or ``None`` when it is locked."""

    def __init__(
        self, store: KeyStore, runner: BwRunner, clock: Callable[[], float] = time.time
    ) -> None:
        self._store = store
        self._runner = runner
        self._clock = clock
        self._locks: dict[str, asyncio.Lock] = {}

    async def session_for(self, account: AccountConfig) -> Secret | None:
        """The stored session of ``account``; ``None`` if absent or just expired."""
        async with self._lock(account.name):
            stored = await self._load(account.name)
            if stored is None:
                return None
            if stored.appdata_dir != str(account.appdata_dir):
                logger.warning(
                    "bitwarden key of %s was unlocked in %s, not in %s; treated as locked",
                    account.name,
                    stored.appdata_dir,
                    account.appdata_dir,
                )
                return None
            if _fresh(stored.unlocked_at, self._clock(), account.expiry_seconds):
                return stored.session
            if await self._still_current(account.name, stored.session):
                await self._lock_vault(account, stored.session)
            await self._delete_if_current(account.name, stored.session)
            return None

    async def invalidate(self, account: AccountConfig, failed: Secret) -> None:
        """Forget ``account``'s key ``failed``: ``bw`` reported the vault locked, so it is
        dead. A different key stored since (a fresh unlock) is kept."""
        async with self._lock(account.name):
            await self._delete_if_current(account.name, failed)

    async def sweep(self, accounts: Sequence[AccountConfig]) -> None:
        """Lock and forget every expired key of ``accounts``; one failure never stops the rest."""
        for account in accounts:
            try:
                await self.session_for(account)
            except (CredentialError, TimeoutError) as exc:
                logger.warning(
                    "bitwarden expiry sweep failed for %s: %s", account.name, type(exc).__name__
                )

    def _lock(self, name: str) -> asyncio.Lock:
        lock = self._locks.get(name)
        if lock is None:
            lock = self._locks[name] = asyncio.Lock()
        return lock

    async def _load(self, name: str) -> StoredKey | None:
        return await bounded(asyncio.to_thread(self._store.load, name), STORE_DEADLINE_S)

    async def _still_current(self, name: str, expected: Secret) -> bool:
        current = await self._load(name)
        return current is not None and current.session.reveal() == expected.reveal()

    async def _delete_if_current(self, name: str, expected: Secret) -> None:
        await bounded(asyncio.to_thread(self._compare_and_delete, name, expected), STORE_DEADLINE_S)

    def _compare_and_delete(self, name: str, expected: Secret) -> None:
        current = self._store.load(name)
        if current is not None and current.session.reveal() == expected.reveal():
            self._store.delete(name)

    async def _lock_vault(self, account: AccountConfig, session: Secret) -> None:
        try:
            await self._runner.run(account, ("lock",), session)
        except CredentialError as exc:
            # The key is deleted either way; a vault left open by a failed lock still
            # cannot be reached by this server, which no longer holds its key.
            logger.warning(
                "bitwarden lock of expired session failed for %s: %s",
                account.name,
                type(exc).__name__,
            )


def _fresh(unlocked_at: float, now: float, expiry_seconds: float) -> bool:
    """Unexpired. An unlock time in the future cannot be trusted with an age, so it
    counts as expired: a forged or clock-jumped entry would otherwise never lapse."""
    age = now - unlocked_at
    return 0 <= age < expiry_seconds
