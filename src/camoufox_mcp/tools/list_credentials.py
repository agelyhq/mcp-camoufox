from __future__ import annotations

from typing import TYPE_CHECKING

from camoufox_mcp.tools._base import get_page, get_session, tool
from camoufox_mcp.tools._credential_notes import (
    begin_credential_note,
    credential_analytics,
    note_credential,
)

if TYPE_CHECKING:
    from fastmcp import FastMCP

    from camoufox_mcp.credentials.vault import CredentialSummary, Listing
    from camoufox_mcp.tools._base import ToolDeps

# A vault item's name or username is free text the user typed: folded to one line and
# capped, so one item cannot flood the result.
_MAX_LABEL_CHARS = 80


def register(mcp: FastMCP, deps: ToolDeps) -> None:
    # Opt-in surface: unconfigured, the tool is not advertised at all.
    vault = deps.credentials
    if vault is None:
        return

    @tool(mcp, deps, analytics=credential_analytics)
    async def list_credentials(profile: str) -> str:
        """List the vault logins matching the current page, by ref, for fill_credential."""
        begin_credential_note()
        session = await get_session(deps, profile)
        page = get_page(session)
        listing = await vault.list_for(page.url)
        note_credential(
            domain=listing.domain,
            count=len(listing.items),
            locked=listing.locked,
            unavailable=listing.unavailable,
        )
        return render_listing(listing)


def render_listing(listing: Listing) -> str:
    """The one-line result: the matching items, then accounts locked or unavailable."""
    if listing.refused:
        return f"refused: {listing.refused}"
    line = f"{len(listing.items)} credential(s) for {listing.domain}"
    if listing.items:
        line += ": " + "; ".join(_item(summary) for summary in listing.items)
    if listing.locked:
        line += f" | locked: {', '.join(listing.locked)}"
    if listing.unavailable:
        line += f" | unavailable: {', '.join(listing.unavailable)}"
    return line


def _item(summary: CredentialSummary) -> str:
    name = _label(summary.name)
    user = _label(summary.username) or "-"
    return f'{summary.ref} "{name}" user={user} fields={",".join(summary.fields)}'


def _label(text: str | None) -> str:
    folded = " ".join((text or "").split())
    return folded if len(folded) <= _MAX_LABEL_CHARS else folded[: _MAX_LABEL_CHARS - 3] + "..."
