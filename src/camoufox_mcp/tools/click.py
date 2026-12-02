from __future__ import annotations

from typing import TYPE_CHECKING

from camoufox_mcp.dom import click_point, resolve, unconfirmed_click_note
from camoufox_mcp.tools._base import get_page, get_session, tool
from camoufox_mcp.tools._observe import ObserveMode, validate_observe
from camoufox_mcp.tools._target import resolve_target
from camoufox_mcp.tools._target_notes import note_identity, target_analytics

if TYPE_CHECKING:
    from fastmcp import FastMCP

    from camoufox_mcp.tools._base import ToolDeps


def register(mcp: FastMCP, deps: ToolDeps) -> None:
    @tool(mcp, deps, analytics=target_analytics)
    async def click(
        profile: str,
        uid: str | None = None,
        selector: str | None = None,
        double_click: bool = False,
        observe: ObserveMode = "none",
    ) -> str:
        """Click an element by snapshot uid or by selector.

        The element is scrolled into view, measured, then clicked at its centre.
        Anything covering it is an error rather than a click on the cover. A click
        the browser does not acknowledge in time (a native OS window such as a
        security-key prompt is open) returns with a note instead of blocking.

        Args:
            double_click: Double click instead of a single click.
        """
        validate_observe(observe)
        session = await get_session(deps, profile)
        page = get_page(session)
        target = await resolve_target(page, uid, selector)

        # ``ident`` because the record for this call names the element it clicked.
        hit = await resolve(page, target, hit=True, ident=True)
        note_identity(target, hit)
        count = 2 if double_click else 1
        confirmed = await click_point(page, hit.x, hit.y, click_count=count)

        verb = "Double-clicked" if double_click else "Clicked"
        result = f"{verb} <{hit.tag}> at ({round(hit.x)}, {round(hit.y)})"
        if selector is not None:
            result += f" via {selector}"
        if not confirmed:
            result += unconfirmed_click_note()
        return result
