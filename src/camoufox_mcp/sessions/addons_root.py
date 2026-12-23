"""The temporary folder holding 1 browser's extracted addons, the client key among them.

It lives exactly as long as the browser. A server that is killed cannot delete it, so each
folder carries a file its owner keeps locked: the system frees the lock with the process, and
the next server to start deletes every folder whose lock it can take.
"""

from __future__ import annotations

import asyncio
import logging
import shutil
import tempfile
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING

from filelock import FileLock, Timeout

if TYPE_CHECKING:
    from collections.abc import Callable

logger = logging.getLogger(__name__)

_PREFIX = "camoufox-addons-"
OWNER_FILE = ".owner"

# The owner takes its lock right after creating the file: a younger folder may be between
# the 2, and is left to the next start.
OWNER_GRACE_S = 10.0


class AddonsRoot:
    """1 launch's folder: created by the first :meth:`write`, deleted by :meth:`remove`."""

    def __init__(self) -> None:
        self._path: Path | None = None
        self._lock: FileLock | None = None
        self._writing = threading.Lock()
        self._removed = False

    async def write[T](self, work: Callable[[Path], T]) -> T:
        """Run ``work`` on the folder, in a thread."""
        return await asyncio.to_thread(self._write, work)

    def remove(self) -> None:
        """Delete the folder, if there is one. Idempotent, never raises.

        A cancelled launch leaves its thread writing: that thread then deletes the folder
        when it is done, for a deletion under it would be written over.
        """
        self._removed = True
        if self._writing.acquire(blocking=False):
            try:
                self._delete()
            finally:
                self._writing.release()

    def _write[T](self, work: Callable[[Path], T]) -> T:
        try:
            with self._writing:
                return work(self._created())
        finally:
            if self._removed:
                self.remove()

    def _created(self) -> Path:
        if self._path is None:
            self._path = Path(tempfile.mkdtemp(prefix=_PREFIX))
            # Written and removed from different threads: the lock belongs to none of them.
            self._lock = FileLock(str(self._path / OWNER_FILE), thread_local=False)
            self._lock.acquire(timeout=0)
        return self._path

    def _delete(self) -> None:
        if self._path is None:
            return
        # Released first: Windows does not delete a file somebody holds open.
        if self._lock is not None:
            self._lock.release()
        shutil.rmtree(self._path, ignore_errors=True)
        self._path = self._lock = None


def remove_orphans() -> None:
    """Delete the folders whose server is gone. Best effort, never raises.

    A folder with no owner file is left alone: releases up to 0.9.0 made those, and nothing
    tells whether one of their servers is still using it.
    """
    for path in Path(tempfile.gettempdir()).glob(f"{_PREFIX}*"):
        try:
            _remove_if_orphan(path)
        except (OSError, Timeout):
            logger.debug("Left the addons folder %s alone", path, exc_info=True)


def _remove_if_orphan(path: Path) -> None:
    owner = path / OWNER_FILE
    if path.is_symlink() or not owner.exists():
        return
    # The folder's age, not the file's: trying the lock rewrites the file.
    if time.time() - path.stat().st_mtime < OWNER_GRACE_S:
        return
    lock = FileLock(str(owner), thread_local=False)
    lock.acquire(timeout=0)
    lock.release()
    logger.info("Deleting the addons folder a stopped server left: %s", path)
    shutil.rmtree(path, ignore_errors=True)
