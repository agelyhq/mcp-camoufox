"""Starting the daemon on Windows so it outlives the MCP client's Job Object.

An MCP client may run its server inside a Job Object with
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE (the Python ``mcp`` library does), so that closing
the client kills the whole process tree. The daemon is meant to outlive the proxy
that spawned it, and DETACHED_PROCESS does not leave a job: without breakaway, the
client's exit kills the daemon and its browsers mid-session, and the next proxy finds
a stale advert. CREATE_BREAKAWAY_FROM_JOB is the only exit a job offers, and only when
it carries JOB_OBJECT_LIMIT_BREAKAWAY_OK.
"""

from __future__ import annotations

import ctypes
import logging
import subprocess
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

logger = logging.getLogger(__name__)

# winerror CreateProcess sets when the immediate job forbids breakaway.
_ERROR_ACCESS_DENIED = 5
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

STILL_IN_JOB_WARNING = (
    "The daemon is still inside a Job Object that forbids breakaway: if that job kills "
    "on close (the Python mcp client's does), the daemon dies when this client exits, "
    "taking its browser sessions with it"
)


def popen_detached_windows(popen: Callable[..., subprocess.Popen]) -> None:
    """Start the daemon detached, outside every Job Object that allows it to leave.

    DETACHED_PROCESS drops the console; CREATE_NEW_PROCESS_GROUP shields the daemon
    from the caller's Ctrl-C/Ctrl-Break. CreateProcess refuses breakaway with
    ERROR_ACCESS_DENIED when the immediate job forbids it, and the daemon is then
    started inside it. In a nested hierarchy (the uv trampoline and the venv launcher
    each add a job) the call succeeds, yet the daemon still stays in any outer job that
    forbids breakaway: so membership is checked after the fact, whichever way it
    started, and reported once.
    """
    detached = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        process = popen(creationflags=detached | subprocess.CREATE_BREAKAWAY_FROM_JOB)
    except PermissionError as exc:
        if exc.winerror != _ERROR_ACCESS_DENIED:
            raise
        process = popen(creationflags=detached)
    if _in_job(process.pid):
        logger.warning(STILL_IN_JOB_WARNING)


def _in_job(pid: int) -> bool:
    """Whether ``pid`` still belongs to a Job Object; ``False`` when that is unknowable.

    Any job counts, including one without kill-on-close (a terminal's or an IDE's): a
    job cannot be inspected through a process it does not belong to, so the warning
    stays conditional rather than guessing.
    """
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = ctypes.c_void_p
    handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        logger.debug("cannot open the daemon (pid %d): winerror %d", pid, ctypes.get_last_error())
        return False
    try:
        result = ctypes.c_int(0)
        if not kernel32.IsProcessInJob(ctypes.c_void_p(handle), None, ctypes.byref(result)):
            logger.debug("IsProcessInJob failed: winerror %d", ctypes.get_last_error())
            return False
        return bool(result.value)
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(handle))
