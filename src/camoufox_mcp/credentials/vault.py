"""The credential vault the tools talk to: list what may fill a page, resolve one field.

Every gate runs before a secret is read: the account must be configured, the item must
be a login inside an allowlisted collection or folder, and the page must match one of
the item's URIs. Every configured account is reachable from every profile. Nothing is
cached: each listing and each resolve asks ``bw`` again, after a ``bw sync`` at most
:data:`~camoufox_mcp.credentials.sync.SYNC_INTERVAL_S` old. A one-time code is generated
only by :meth:`CredentialVault.reveal`, the last step before typing. A refusal's wording never tells
a malformed ref from an absent or out-of-allowlist item, so a caller cannot probe the
vault through it.
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from camoufox_mcp.credentials.allowlist import (
    allowed_containers,
    allowlisted_items,
    is_allowlisted,
)
from camoufox_mcp.credentials.bw_cli import BwLockedError, BwNotFoundError
from camoufox_mcp.credentials.errors import BitwardenUnavailableError
from camoufox_mcp.credentials.items import has_totp, login_field, parse_item, totp_period_of
from camoufox_mcp.credentials.session_keys import SWEEP_INTERVAL_S
from camoufox_mcp.credentials.sync import VaultSync
from camoufox_mcp.credentials.totp import TotpIssuer
from camoufox_mcp.credentials.uri_match import LoginUri, item_matches, page_domain

if TYPE_CHECKING:
    from camoufox_mcp.config_bitwarden import AccountConfig, BitwardenConfig
    from camoufox_mcp.credentials.bw_cli import BwRunner
    from camoufox_mcp.credentials.items import VaultItem
    from camoufox_mcp.credentials.secret import Secret
    from camoufox_mcp.credentials.session_keys import SessionKeys

logger = logging.getLogger(__name__)

# Malformed ref, unknown account, absent item, non-login, outside allowlist: all identical.
REFUSED_UNKNOWN = "unknown credential"
# Also the https rule and items without any URI.
REFUSED_DOMAIN = "page does not match the credential's URIs"
REFUSED_NO_FIELD = "credential has no {field}"
REFUSED_NOT_WEB = "page is not http(s)"
FIELDS = ("username", "password", "totp")
REF = re.compile(r"^(?P<account>[a-z0-9][a-z0-9_-]{0,31})/(?P<id>[0-9a-fA-F-]{36})$")
# REF's id class also admits 36 dashes or a misplaced hyphen. ``bw get item`` treats a
# non-GUID as a SEARCH term (and a leading dash as an option), whose "more than one
# result" failure would tell a matching probe from an absent item: only a GUID reaches bw.
_GUID = re.compile(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}")


@dataclass(frozen=True)
class CredentialSummary:
    """A fillable credential as listed: no secret value, only which fields it has."""

    ref: str
    name: str
    username: str | None
    fields: tuple[str, ...]


@dataclass(frozen=True)
class Listing:
    """Credentials matching a page, accounts that are locked or unavailable, or why
    nothing was listed."""

    domain: str | None
    items: tuple[CredentialSummary, ...]
    locked: tuple[str, ...]
    unavailable: tuple[str, ...]
    refused: str | None


@dataclass(frozen=True)
class Refused:
    """A resolve that will not be served, with one of the ``REFUSED_*`` reasons."""

    reason: str


@dataclass(frozen=True)
class Locked:
    """A resolve that needs ``mcp-camoufox bitwarden unlock <account>`` first."""

    account: str


@dataclass(frozen=True)
class Resolved:
    """A field cleared by every gate, alive for the one fill that types it.

    ``secret`` is the username or password; ``None`` for a one-time code, which
    :meth:`CredentialVault.reveal` generates from ``session`` right before typing.
    """

    account: str
    item_id: str
    uris: tuple[LoginUri, ...]
    secret: Secret | None
    session: Secret = field(repr=False)
    totp_period: int = 0


class CredentialVault:
    """Gatekeeper between the tools and the configured Bitwarden accounts."""

    def __init__(
        self,
        config: BitwardenConfig,
        runner: BwRunner,
        keys: SessionKeys,
        *,
        sync: VaultSync | None = None,
        totp: TotpIssuer | None = None,
        sweep_interval_s: float = SWEEP_INTERVAL_S,
    ) -> None:
        self._config = config
        self._runner = runner
        self._keys = keys
        self._sync = sync or VaultSync(runner)
        self._totp = totp or TotpIssuer(runner)
        self._sweep_interval_s = sweep_interval_s

    async def sweep_expired(self) -> None:
        """Lock and forget the key of every configured account past its expiry."""
        await self._keys.sweep(self._config.accounts)

    async def keep_expiry(self) -> None:
        """:meth:`sweep_expired` now, then every ``sweep_interval_s``, until cancelled."""
        while True:
            await self.sweep_expired()
            await asyncio.sleep(self._sweep_interval_s)

    async def list_for(self, page_url: str) -> Listing:
        """Allowlisted credentials of every configured account matching ``page_url``.

        One account that is locked, or whose ``bw`` or keyring fails, is reported on its
        own and never hides the others.
        """
        domain = page_domain(page_url)
        if domain is None:
            return Listing(None, (), (), (), refused=REFUSED_NOT_WEB)
        summaries: list[CredentialSummary] = []
        locked: list[str] = []
        unavailable: list[str] = []
        # Accounts are listed concurrently: each owns its data dir and its key lock, and
        # every bw call pays a node start-up (about 1.3 s on Windows), so a sequential
        # walk made the listing cost the sum of all accounts instead of the slowest one.
        accounts = self._config.accounts
        outcomes = await asyncio.gather(
            *(self._matching_items(account, page_url) for account in accounts),
            return_exceptions=True,
        )
        for account, found in zip(accounts, outcomes, strict=True):
            if isinstance(found, BitwardenUnavailableError | TimeoutError):
                # The message is one of bw_cli's fixed phrases, never bw's own output.
                logger.warning(
                    "bitwarden account %s unavailable: %s: %s",
                    account.name,
                    type(found).__name__,
                    found,
                )
                unavailable.append(account.name)
                continue
            if isinstance(found, BaseException):
                # Any other failure fails the listing, as it did before, once every
                # account's bw call has returned: none is left running unattended.
                raise found
            if found is None:
                locked.append(account.name)
                continue
            summaries.extend(_summary(account.name, item) for item in found)
        summaries.sort(key=lambda summary: (summary.name.casefold(), summary.ref))
        return Listing(domain, tuple(summaries), tuple(locked), tuple(unavailable), refused=None)

    async def resolve(self, ref: str, field: str, page_url: str) -> Resolved | Refused | Locked:
        """One field of the credential ``ref`` for ``page_url``, or why it is withheld.

        Raises ``ValueError`` for a ``field`` outside :data:`FIELDS` (the tool validates
        it first) and :class:`BitwardenUnavailableError` when ``bw`` cannot be used.
        """
        if field not in FIELDS:
            raise ValueError(f"field must be one of {', '.join(FIELDS)}")
        if page_domain(page_url) is None:
            return Refused(REFUSED_NOT_WEB)
        # fullmatch: ``$`` alone would also accept a trailing newline.
        parsed = REF.fullmatch(ref)
        if parsed is None or _GUID.fullmatch(parsed["id"]) is None:
            return Refused(REFUSED_UNKNOWN)
        account = self._config.account(parsed["account"])
        if account is None:
            return Refused(REFUSED_UNKNOWN)
        session = await self._keys.session_for(account)
        if session is None:
            return Locked(account.name)
        try:
            return await self._resolve_unlocked(account, session, parsed["id"], field, page_url)
        except BwLockedError:
            await self._keys.invalidate(account, session)
            return Locked(account.name)

    async def reveal(self, resolved: Resolved) -> Secret | Locked | Refused:
        """The value to type: the resolved username or password, or a one-time code
        generated now, with room left in its period (:mod:`~.totp`).

        Raises :class:`BitwardenUnavailableError` when ``bw`` cannot be used.
        """
        if resolved.secret is not None:
            return resolved.secret
        account = self._config.account(resolved.account)
        if account is None:
            return Refused(REFUSED_UNKNOWN)
        try:
            code = await self._totp.issue(
                account, resolved.session, resolved.item_id, resolved.totp_period
            )
        except BwLockedError:
            await self._keys.invalidate(account, resolved.session)
            return Locked(account.name)
        return code if code is not None else Refused(REFUSED_NO_FIELD.format(field="totp"))

    async def _matching_items(
        self, account: AccountConfig, page_url: str
    ) -> list[VaultItem] | None:
        """Allowlisted items of ``account`` matching the page; ``None`` when it is locked."""
        session = await self._keys.session_for(account)
        if session is None:
            return None
        try:
            await self._sync.ensure(account, session)
            allowed = await allowed_containers(self._runner, account, session, self._config)
            items = await allowlisted_items(self._runner, account, session, allowed)
        except BwLockedError:
            await self._keys.invalidate(account, session)
            return None
        return [item for item in items if item_matches(page_url, item.uris)]

    async def _resolve_unlocked(
        self, account: AccountConfig, session: Secret, item_id: str, field: str, page_url: str
    ) -> Resolved | Refused:
        await self._sync.ensure(account, session)
        allowed = await allowed_containers(self._runner, account, session, self._config)
        try:
            raw = await self._runner.run(account, ("get", "item", item_id), session)
        except BwNotFoundError:
            return Refused(REFUSED_UNKNOWN)
        parsed = parse_item(raw)
        if parsed is None:
            return Refused(REFUSED_UNKNOWN)
        item, obj = parsed
        if item.id.lower() != item_id.lower() or not is_allowlisted(item, allowed):
            return Refused(REFUSED_UNKNOWN)
        if not item_matches(page_url, item.uris):
            return Refused(REFUSED_DOMAIN)
        if field == "totp":
            if not has_totp(obj):
                return Refused(REFUSED_NO_FIELD.format(field=field))
            return Resolved(
                account=account.name,
                item_id=item.id,
                uris=item.uris,
                secret=None,
                session=session,
                totp_period=totp_period_of(obj),
            )
        secret = login_field(obj, field)
        if secret is None:
            return Refused(REFUSED_NO_FIELD.format(field=field))
        return Resolved(
            account=account.name, item_id=item.id, uris=item.uris, secret=secret, session=session
        )


def _summary(account: str, item: VaultItem) -> CredentialSummary:
    fields: list[str] = []
    if item.username:
        fields.append("username")
    if item.has_password:
        fields.append("password")
    if item.has_totp:
        fields.append("totp")
    return CredentialSummary(
        ref=f"{account}/{item.id}",
        name=item.name,
        username=item.username,
        fields=tuple(fields),
    )
