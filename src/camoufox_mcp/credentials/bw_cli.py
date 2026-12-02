"""The one place a ``bw`` process is spawned.

The session key travels in the child's environment only, never in argv, where any local
user reading the process table would see it. What ``bw`` prints never enters a message
or a log: its output can echo vault content, and its error stream is only classified by
a few fixed phrases (``bw`` writes its error message to stderr and exits 1).
"""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import ntpath
import re
import sys
from typing import TYPE_CHECKING

from camoufox_mcp.credentials.errors import BitwardenUnavailableError, CredentialError

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from camoufox_mcp.config_bitwarden import AccountConfig, BitwardenConfig
    from camoufox_mcp.credentials.secret import Secret

BW_DEADLINE_S = 30.0

# Fixed phrases of the Bitwarden CLI's error responses ("Vault is locked.", "You are not
# logged in.", "Not found."), matched as substrings so the colour codes chalk may wrap
# them in change nothing.
_LOCKED_PHRASES = (b"Vault is locked", b"You are not logged in")
_NOT_FOUND_PHRASE = b"Not found"
_BAD_PASSWORD_PHRASE = b"Invalid master password"
_NO_BW = "bw executable not found on PATH; install the Bitwarden CLI"
_KILL_GRACE_S = 5.0
# ``subprocess.CREATE_NO_WINDOW``, spelled out so the value exists on every platform.
CREATE_NO_WINDOW = 0x08000000
# Every argument is a fixed word, a variable name or a Bitwarden UUID. An npm install
# makes ``bw`` a ``bw.cmd``, and cmd.exe re-parses its arguments: ``&``, ``|``, ``^``,
# ``%`` or a quote in one would be interpreted, so anything else is refused unspawned.
_SAFE_ARG = re.compile(r"[A-Za-z0-9_-]+")
_TREE_KILL_ARGS = ("/T", "/F", "/PID")
_MAX_PATH = 260


def spawn_flags(platform: str = sys.platform) -> dict[str, int]:
    """The keyword arguments every ``bw`` spawn on ``platform`` carries.

    A console-less MCP client (no console of its own to share) would otherwise flash a
    new console window for every bw call on Windows; POSIX spawns stay byte-identical.
    """
    return {"creationflags": CREATE_NO_WINDOW} if platform == "win32" else {}


class BwLockedError(CredentialError):
    """``bw`` refused the call because the vault is locked or the account logged out."""


class BwNotFoundError(CredentialError):
    """``bw`` found no object under the id it was given."""


class BwRunner:
    """Run ``bw`` commands for one configured account, bounded by :data:`BW_DEADLINE_S`."""

    def __init__(self, config: BitwardenConfig) -> None:
        self._config = config

    async def run(
        self,
        account: AccountConfig,
        args: Sequence[str],
        session: Secret | None,
        *,
        extra_env: Mapping[str, str] | None = None,
    ) -> bytes:
        """Return ``bw``'s stdout for ``args``.

        Raises :class:`BwLockedError` or :class:`BwNotFoundError` for those refusals, and
        :class:`BitwardenUnavailableError` when ``bw`` is missing, times out or fails
        otherwise.
        """
        bw_path = self._config.bw_path
        if bw_path is None:
            raise BitwardenUnavailableError(_NO_BW)
        command = args[0] if args else "bw"
        if not all(_SAFE_ARG.fullmatch(arg) for arg in args):
            raise BitwardenUnavailableError(f"bw {command}: refused an unsafe argument")
        env = self._config.bw_env(
            account, session.reveal() if session is not None else None, extra_env
        )
        try:
            process = await asyncio.create_subprocess_exec(
                bw_path,
                *args,
                "--nointeraction",
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env,
                **spawn_flags(),
            )
        except OSError as exc:
            raise BitwardenUnavailableError(f"bw could not start: {type(exc).__name__}") from None
        try:
            stdout, stderr = await asyncio.wait_for(process.communicate(), BW_DEADLINE_S)
        except TimeoutError:
            await _kill(process)
            raise BitwardenUnavailableError(
                f"bw {command} timed out after {BW_DEADLINE_S:.0f}s"
            ) from None
        except asyncio.CancelledError:
            await _kill(process)
            raise
        code = process.returncode
        if code != 0:
            raise _classify(command, code, stdout + stderr)
        return stdout


def _classify(command: str, code: int | None, output: bytes) -> CredentialError:
    if any(phrase in output for phrase in _LOCKED_PHRASES):
        return BwLockedError(f"bw {command}: vault is locked")
    if _NOT_FOUND_PHRASE in output:
        return BwNotFoundError(f"bw {command}: not found")
    if _BAD_PASSWORD_PHRASE in output:
        return BitwardenUnavailableError(f"bw {command}: invalid master password")
    return BitwardenUnavailableError(f"bw {command} exited {code}")


async def _kill(process: asyncio.subprocess.Process) -> None:
    if sys.platform == "win32":
        await _kill_tree(process.pid)
    with contextlib.suppress(ProcessLookupError):
        process.kill()
    # Bounded: a child stuck in uninterruptible sleep must not trade one hang for another.
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(process.wait(), _KILL_GRACE_S)


async def _kill_tree(pid: int) -> None:
    """Kill ``pid`` and every descendant: an npm ``bw.cmd`` runs node under cmd.exe.

    Killing cmd.exe alone leaves node holding the stdout pipe, so ``Process.wait()``,
    which resolves only once every pipe hits EOF, would sit out the whole grace period
    while node kept running against the data dir. Best effort: the plain kill follows.
    """
    with contextlib.suppress(OSError, TimeoutError):
        killer = await asyncio.create_subprocess_exec(
            _taskkill_path(),
            *_TREE_KILL_ARGS,
            str(pid),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
            **spawn_flags(),
        )
        await asyncio.wait_for(killer.wait(), _KILL_GRACE_S)


def _taskkill_path() -> str:
    """The absolute path of System32's taskkill.exe, asked of the kernel, not the environment.

    CreateProcess searches a bare name in the parent executable's folder (the venv's
    ``Scripts``) and in the cwd before System32, so a planted ``taskkill.exe`` there would
    run on every timeout.
    """
    buffer = ctypes.create_unicode_buffer(_MAX_PATH)
    length = ctypes.windll.kernel32.GetSystemDirectoryW(buffer, _MAX_PATH)
    if not 0 < length < _MAX_PATH:
        raise OSError("GetSystemDirectoryW failed")
    return ntpath.join(buffer.value, "taskkill.exe")
