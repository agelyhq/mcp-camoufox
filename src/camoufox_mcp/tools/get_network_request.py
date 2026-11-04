from __future__ import annotations

from typing import TYPE_CHECKING

from camoufox_mcp.sessions import format_status
from camoufox_mcp.tools._base import get_page, get_session, tool
from camoufox_mcp.tools._net_secrets import (
    CONTENT_TYPE,
    header_value,
    redact_header,
    redact_post_data,
    withheld_query,
)
from camoufox_mcp.tools._secrets import redact_value
from camoufox_mcp.tools._text import truncate_chars

if TYPE_CHECKING:
    from fastmcp import FastMCP

    from camoufox_mcp.tools._base import ToolDeps

_DEFAULT_MAX_BODY = 50000
_HEADER_LIMIT = 40
_RAISE_MAX_BODY = "Raise max_body_size to see more"
_AFTER_VAULT_FILL = "(sent after fill_credential typed into this tab)"


def _format_headers(headers: dict[str, str]) -> str:
    """The header block, with the value of an authentication header elided.

    The name and the elided length stay: "the request carried a Cookie of 812 chars" is
    the whole of what a reader needs, and ``_net_secrets`` argues why the rest must not
    reach either the model or the log.
    """
    if not headers:
        return "  <none>"
    items = list(headers.items())[:_HEADER_LIMIT]
    text = "\n".join(f"  {name}: {redact_header(name, value)}" for name, value in items)
    if len(headers) > _HEADER_LIMIT:
        text += f"\n  ... ({len(headers) - _HEADER_LIMIT} more)"
    return text


def register(mcp: FastMCP, deps: ToolDeps) -> None:
    @tool(mcp, deps)
    async def get_network_request(
        profile: str,
        reqid: int,
        include_body: bool = True,
        max_body_size: int = _DEFAULT_MAX_BODY,
    ) -> str:
        """Full details of 1 captured request: headers, POST data and response body.

        Args:
            reqid: Request id from ``list_network_requests``.
            include_body: Bodies exist only for completed responses the browser still
                holds.
            max_body_size: Response-body characters before truncation.
        """
        session = await get_session(deps, profile)
        page = get_page(session)
        entry = page.network.get_entry(reqid)
        if entry is None:
            return f"No request found with id {reqid}."

        after_fill = page.network.after_vault_fill(entry)
        url = withheld_query(entry.url) if after_fill else entry.url
        lines = [
            f"Request [{entry.reqid}] {entry.method} {url}",
            f"Resource type: {entry.resource_type}",
            f"Status: {format_status(entry.status)}",
            "",
            "Request headers:",
            _format_headers(entry.request_headers),
        ]
        if entry.post_data and after_fill:
            lines += ["", "POST data:", f"{redact_value(entry.post_data)} {_AFTER_VAULT_FILL}"]
        elif entry.post_data:
            posted = redact_post_data(
                entry.post_data, header_value(entry.request_headers, CONTENT_TYPE)
            )
            lines += ["", "POST data:", posted]
        lines += [
            "",
            "Response headers:",
            _format_headers(entry.response_headers or {}),
        ]

        if include_body:
            body = await page.network.get_response_body(entry)
            rendered = (
                "<unavailable>"
                if body is None
                else truncate_chars(body, max_body_size, _RAISE_MAX_BODY)
            )
            lines += ["", "Response body:", rendered]

        return "\n".join(lines)
