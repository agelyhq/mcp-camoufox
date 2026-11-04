"""The proxy's own config decides whether this client sees the credential tools.

The daemon is shared, and a busy one is reused even when it was spawned with different
Bitwarden variables (see :func:`camoufox_mcp.daemon.spawn.ensure_daemon`). Without this
gate a client could be served ``list_credentials`` and ``fill_credential`` by a daemon
another client spawned with OTHER accounts, another allowlist name or another expiry:
the explicit account list and the env-named allowlist would then be the other client's.

The proxy's config is the single source of truth: it builds the server instructions,
and this middleware strips the credential tools from ``tools/list`` and refuses a call
to them unless the daemon answering reports the proxy's own credential digest on
``/health``. A proxy with credentials off never shows them. The digest is read on every
listing and every credential call, so a daemon replaced in between is judged afresh;
no answer is a refusal.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import httpx
from fastmcp.exceptions import ToolError
from fastmcp.server.middleware import Middleware

from camoufox_mcp.daemon.endpoint_resolving import resolving_client

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from camoufox_mcp.config import ServerConfig
    from camoufox_mcp.daemon.endpoint import DaemonEndpoint

CREDENTIAL_TOOLS = frozenset({"list_credentials", "fill_credential"})
_HEALTH_TIMEOUT_S = 2.0


def credentials_match(
    config: ServerConfig, endpoint: DaemonEndpoint
) -> Callable[[], Awaitable[bool]]:
    """Whether the advertised daemon serves exactly this proxy's credential config."""
    wanted = config.bitwarden.digest if config.bitwarden is not None else None

    async def check() -> bool:
        if wanted is None:
            return False
        try:
            async with resolving_client(endpoint, config, timeout=_HEALTH_TIMEOUT_S) as client:
                response = await client.get("/health")
            health = response.json() if response.status_code == 200 else None
        except (httpx.HTTPError, OSError, ValueError):
            return False
        return isinstance(health, dict) and health.get("credentials") == wanted

    return check


class CredentialGateMiddleware(Middleware):
    """Hide the credential tools unless ``allowed`` says the daemon matches this proxy."""

    def __init__(self, allowed: Callable[[], Awaitable[bool]]) -> None:
        self._allowed = allowed

    async def on_list_tools(self, context: Any, call_next: Callable[[Any], Awaitable[Any]]) -> Any:
        tools = await call_next(context)
        names = {getattr(tool, "name", None) for tool in tools}
        if not names & CREDENTIAL_TOOLS or await self._allowed():
            return tools
        return [tool for tool in tools if getattr(tool, "name", None) not in CREDENTIAL_TOOLS]

    async def on_call_tool(self, context: Any, call_next: Callable[[Any], Awaitable[Any]]) -> Any:
        name = getattr(context.message, "name", None)
        if name in CREDENTIAL_TOOLS and not await self._allowed():
            raise ToolError(f"Unknown tool: {name}")
        return await call_next(context)
