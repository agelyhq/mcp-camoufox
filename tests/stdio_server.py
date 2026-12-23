"""The server as an MCP client runs it: a process of its own, spoken to over stdio.

What only 2 real processes can show (a profile one of them holds, a sweep one of them runs
at its start) needs servers that share nothing but the data dir. :func:`stdio_client` is
that server; its environment is this process's own, so
:func:`tests.helpers.isolate_camoufox_env` has to run first, plus what the test overrides.
"""

from __future__ import annotations

import os
import subprocess
import sys
from typing import TYPE_CHECKING

from fastmcp import Client
from fastmcp.client.transports import StdioTransport

if TYPE_CHECKING:
    from pathlib import Path

SERVER_ARGS = ("-m", "camoufox_mcp.server")
# Bounds a hung start or exit: a refused configuration answers in about 1 s.
EXIT_DEADLINE_S = 60.0


def stdio_client(**env: str) -> Client:
    """A client on a server process of its own, which ends with the client."""
    isolated = os.environ.get("CAMOUFOX_DATA_DIR") or env.get("XDG_DATA_HOME")
    assert isolated, "isolate the environment before a real server"
    return Client(
        StdioTransport(
            sys.executable, list(SERVER_ARGS), env={**os.environ, **env}, keep_alive=False
        )
    )


def run_server(
    *args: str, env: dict[str, str] | None = None, cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    """Run the entry point with no client (its stdin is closed) until it exits."""
    return subprocess.run(
        [sys.executable, *SERVER_ARGS, *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=EXIT_DEADLINE_S,
        env=dict(os.environ) if env is None else env,
        cwd=cwd,
        check=False,
    )
