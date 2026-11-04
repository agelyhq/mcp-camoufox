from __future__ import annotations

import logging
import sys
from datetime import UTC, datetime

from camoufox_mcp.bootstrap import build_server
from camoufox_mcp.config import ServerConfig


def _configure_logging(config: ServerConfig) -> None:
    # stdio transport: logs MUST go to a file, never to stdout/stderr. Harden the
    # data root and its credential-bearing subdirs to 0o700 at the same time.
    config.ensure_private_dirs()
    stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    handler = logging.FileHandler(config.logs_dir / f"server-{stamp}.log", encoding="utf-8")
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=[handler],
    )
    # The server_start/session_closed markers now cover the lifecycle events this
    # logger emitted at INFO, so quiet its per-request noise.
    logging.getLogger("mcp.server.lowlevel").setLevel(logging.WARNING)


def main() -> None:
    if sys.argv[1:2] == ["bitwarden"]:
        # Dispatched before config and logging: the CLI talks to a terminal, not to an
        # MCP client, and must not open a server log nor parse the server environment.
        from camoufox_mcp.credentials.cli import run_cli

        raise SystemExit(run_cli(sys.argv[2:]))
    config = ServerConfig.from_env()
    _configure_logging(config)
    if config.daemon_enabled:
        # Imported lazily: the daemon subsystem pulls in POSIX-only spawn machinery
        # on some paths, and the default (non-daemon) stdio server must import on
        # every platform without touching it.
        from camoufox_mcp.daemon.proxy import run_proxy

        run_proxy(config)
    else:
        build_server(config).run(transport="stdio")


if __name__ == "__main__":
    main()
