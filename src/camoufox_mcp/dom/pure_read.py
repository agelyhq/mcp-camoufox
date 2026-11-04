"""The retry rule shared by every read that has no side effect to replay."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from camoufox_mcp.dom.errors import DeadContextError

if TYPE_CHECKING:
    from camoufox_mcp.dom.page_protocol import RegistryPage

KEPT_CHANGING = "the page kept changing while it was read; try again"


async def pure_read(page: RegistryPage, op: str, arg: dict[str, Any]) -> dict[str, Any]:
    """Run a pure read, rebuilding the store once if the document changed under it.

    Re-running is correct only for a read: it targets a fresh document and has no side
    effect to replay. The internal dead-context type must never reach a tool result, so
    the second failure becomes a message the caller can act on.
    """
    try:
        result = await page.elements.call(op, arg)
    except DeadContextError:
        try:
            result = await page.elements.call(op, arg)
        except DeadContextError as exc:
            raise ValueError(KEPT_CHANGING) from exc
    if not isinstance(result, dict):
        raise ValueError(f"page script returned {type(result).__name__} for '{op}'")
    return result
