from __future__ import annotations

from typing import TYPE_CHECKING, Any

from camoufox_mcp.tools._base import get_page, get_session, tool
from camoufox_mcp.tools._credential_notes import (
    begin_credential_note,
    credential_analytics,
    note_credential,
)
from camoufox_mcp.tools._errors import validate_choice
from camoufox_mcp.tools._target import resolve_target
from camoufox_mcp.tools._target_notes import target_analytics

if TYPE_CHECKING:
    from fastmcp import FastMCP

    from camoufox_mcp.credentials.secret import Secret
    from camoufox_mcp.credentials.vault import CredentialVault, Locked, Refused, Resolved
    from camoufox_mcp.sessions import Page
    from camoufox_mcp.tools._base import ToolDeps


def register(mcp: FastMCP, deps: ToolDeps) -> None:
    # Opt-in surface: unconfigured, the tool is not advertised and nothing imports the
    # credentials package.
    vault = deps.credentials
    if vault is None:
        return

    from camoufox_mcp.credentials.errors import BitwardenUnavailableError
    from camoufox_mcp.credentials.uri_match import page_domain
    from camoufox_mcp.credentials.vault import FIELDS, Locked, Refused
    from camoufox_mcp.tools._credential_fill import type_secret

    @tool(mcp, deps, analytics=_analytics)
    async def fill_credential(
        profile: str, ref: str, field: str, uid: str | None = None, selector: str | None = None
    ) -> str:
        """Type 1 field of a list_credentials ref into a uid or selector, unseen by you.

        Args:
            field: "username", "password" or "totp".
        """
        begin_credential_note()
        # A ref is "<account>/<item id>" (vault.REF); the prefix is all a refusal still names.
        account = ref.split("/", 1)[0]
        note_credential(ref=ref, account=account, field=field)
        validate_choice("field", field, FIELDS)
        session = await get_session(deps, profile)
        page = get_page(session)
        target = await resolve_target(page, uid, selector)
        note_credential(domain=page_domain(page.url))
        try:
            resolved, answer = await _secret_for(vault, page, ref, field)
        except (BitwardenUnavailableError, TimeoutError):
            # bw or the keyring failed: still 1 of the 3 documented answers, worded like
            # the listing's `unavailable:`. The resolve only reaches either for a
            # configured account, so the name echoed is never caller-invented.
            note_credential(result="unavailable")
            return f"refused: account {account} unavailable"
        if isinstance(answer, Locked):
            note_credential(result="locked", account=answer.account)
            return f"locked: {answer.account}"
        if isinstance(answer, Refused) or resolved is None:
            note_credential(result="refused")
            return f"refused: {answer.reason if isinstance(answer, Refused) else ''}"
        refusal = await type_secret(page, target, field, resolved.uris, answer)
        if refusal is not None:
            note_credential(result="refused")
            return f"refused: {refusal}"
        note_credential(result="ok", account=resolved.account)
        return "ok"


async def _secret_for(
    vault: CredentialVault, page: Page, ref: str, field: str
) -> tuple[Resolved | None, Secret | Locked | Refused]:
    """The resolved item and the value to type, or why there is none.

    Every gate runs on the URL read now. Once they pass, the URL is read again before
    the value is produced: resolving takes seconds, and a one-time code is generated
    only at this point, the last step before typing.
    """
    from camoufox_mcp.credentials.uri_match import item_matches
    from camoufox_mcp.credentials.vault import Locked, Refused
    from camoufox_mcp.tools._credential_fill import PAGE_CHANGED

    outcome = await vault.resolve(ref, field, page.url)
    if isinstance(outcome, Locked | Refused):
        return None, outcome
    if not item_matches(page.url, outcome.uris):
        return outcome, Refused(PAGE_CHANGED)
    return outcome, await vault.reveal(outcome)


def _analytics(args: dict[str, Any]) -> dict[str, Any]:
    """The element addressed plus what the vault answered, on one record."""
    return {**target_analytics(args), **credential_analytics(args)}
