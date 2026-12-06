"""The cross-process lock a profile is held by, ``<profiles>/<name>.lock``.

One spelling for the launch, which refuses a held profile, and for the retention sweep,
which skips one: both must contend for the very same file, or a sweep could delete a
profile another process is running.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from filelock import FileLock, Timeout

if TYPE_CHECKING:
    from pathlib import Path


def try_lock_profile(profiles_dir: Path, profile: str) -> FileLock | None:
    """Take ``profile``'s lock without waiting; ``None`` when anyone else holds it.

    "Anyone" includes this process: the lock is per open file, so a second ``FileLock``
    on a profile this server already runs is refused like another process's would be.
    The lock file itself is never deleted by this server: unlinking a held lock lets the
    next taker lock a new file while the old holder still works.
    """
    lock = FileLock(str(profiles_dir / f"{profile}.lock"))
    try:
        lock.acquire(timeout=0)
    except Timeout:
        return None
    return lock
