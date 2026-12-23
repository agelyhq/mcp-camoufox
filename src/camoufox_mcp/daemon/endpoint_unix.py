"""The POSIX control channel: a Unix domain socket, and the advert naming it."""

from __future__ import annotations

import asyncio
import contextlib
import stat
from typing import TYPE_CHECKING

import httpx

from camoufox_mcp.daemon.endpoint import UNRESOLVED_BASE_URL, Bound, Conn, DaemonEndpoint
from camoufox_mcp.daemon.socket_path import (
    address_pointer_path,
    check_socket_path,
    daemon_socket_path,
    ensure_socket_dir,
    publish_socket_path,
    published_socket_path,
    unpublish_socket_path,
)

if TYPE_CHECKING:
    from camoufox_mcp.config import ServerConfig

# The Unix transport ignores the host, so the placeholder doubles as the real one.
_UDS_HOST = UNRESOLVED_BASE_URL
# How long the daemon keeps the socket owner-only after uvicorn creates it. Public
# because the test harness waits on the same budget: a shorter one there would fail a daemon
# that is still inside its own contract, which is how a loaded runner invents a defect.
HARDEN_DEADLINE_S = 10.0
_HARDEN_POLL_S = 0.05
_OWNER_ONLY = 0o600


class UnixSocketEndpoint(DaemonEndpoint):
    """POSIX control channel: a 0o600 Unix domain socket in a 0o700 directory.

    The socket lives under ``XDG_RUNTIME_DIR`` when there is one, because
    ``sun_path`` is far too short to hold an arbitrary data dir. Binding therefore
    uses the address derived here and now, while resolving follows the pointer the
    running daemon left in the data dir (see :mod:`camoufox_mcp.daemon.socket_path`).
    """

    def resolve(self, config: ServerConfig) -> Conn | None:
        path = published_socket_path(config)
        if not path.exists():
            return None
        return Conn(base_url=_UDS_HOST, socket_path=str(path))

    def bind(self, config: ServerConfig) -> Bound:
        path = daemon_socket_path(config)
        check_socket_path(path)
        ensure_socket_dir(config)
        publish_socket_path(config, path)
        return Bound(
            run_kwargs={"uvicorn_config": {"uds": str(path)}},
            advert_id=self.advert_id(config),
        )

    async def harden_when_ready(self, config: ServerConfig) -> None:
        # uvicorn chmods a freshly created Unix socket to 0o666; that would let any
        # local user reach /shutdown and the full browser-driving MCP surface. It does so
        # after the bind, so a socket tightened the moment it appears can be loosened
        # again right behind: the mode is held for a while, not set once. Counted in
        # turns of this loop, which uvicorn's own step shares, so a stalled machine
        # cannot use the budget up before that step has run.
        path = daemon_socket_path(config)
        turns = round(HARDEN_DEADLINE_S / _HARDEN_POLL_S)
        while turns > 0:
            with contextlib.suppress(FileNotFoundError):
                mode = path.stat().st_mode
                if stat.S_ISSOCK(mode):
                    turns -= 1
                    if stat.S_IMODE(mode) != _OWNER_ONLY:
                        path.chmod(_OWNER_ONLY)
            await asyncio.sleep(_HARDEN_POLL_S)

    def _cleanup(self, config: ServerConfig) -> None:
        with contextlib.suppress(OSError):
            published_socket_path(config).unlink()
        unpublish_socket_path(config)

    def advert_id(self, config: ServerConfig) -> str | None:
        # The pointer first: the daemon writes it itself, atomically and long before
        # uvicorn creates the socket, so every publication has a distinct inode and a
        # daemon holds its own proof from bind() onwards. A socket with no pointer is
        # the advert a crashed daemon left, and naming it is what lets the next spawn
        # reclaim the address rather than refuse it.
        for path in (address_pointer_path(config), published_socket_path(config)):
            try:
                found = path.stat()
            except OSError:
                continue
            return f"{found.st_dev}:{found.st_ino}"
        return None

    def _sync_transport(self, conn: Conn) -> httpx.BaseTransport:
        return httpx.HTTPTransport(uds=conn.socket_path)

    def async_transport(self, conn: Conn) -> httpx.AsyncBaseTransport:
        return httpx.AsyncHTTPTransport(uds=conn.socket_path)
