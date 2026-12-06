"""Where a deleted profile goes first: renamed out of reach, then removed at leisure.

The rename is 1 atomic step, taken while the profile's lock is held, so no launch can ever start inside a half-deleted directory: a relaunch right
after it finds nothing and starts clean. The slow part, removing the tree, runs later
off the event loop and under a deadline, and whatever it leaves behind (a deadline hit,
a crash) is finished by the next purge.

The trash lives inside the profiles directory, under a name no profile can take
(``.trash`` fails :func:`is_valid_profile`), so it is always on the profiles' own
filesystem: a ``profiles/`` symlinked or mounted onto another volume still renames, where
a trash beside it would fail every deletion with ``EXDEV``.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import uuid
from typing import TYPE_CHECKING

from camoufox_mcp.config import ensure_private_dir
from camoufox_mcp.deadlines import bounded

if TYPE_CHECKING:
    from pathlib import Path

logger = logging.getLogger(__name__)

# Starts with ".", which no valid profile name does: no sweep or launch ever sees it.
TRASH_DIR_NAME = ".trash"
# A big profile is a few GB of small cache files; past this the removal is left to run
# out on its thread and the next purge picks up whatever remains.
PURGE_DEADLINE_S = 30.0


def is_real_dir(path: Path) -> bool:
    """A directory and not a symlink to one: the only kind of entry ever deleted."""
    try:
        return path.is_dir() and not path.is_symlink()
    except OSError:
        return False


class ProfileTrash:
    """``<profiles>/.trash/``: the profiles renamed away and not yet removed."""

    def __init__(self, profiles_dir: Path) -> None:
        self._dir = profiles_dir / TRASH_DIR_NAME
        self._purging: set[str] = set()

    def take(self, profile_dir: Path) -> Path:
        """Rename ``profile_dir`` into the trash; the path it now has. Raises ``OSError``.

        ``os.replace`` renames a symlink rather than following it, and the caller has
        already refused one; the unique suffix keeps 2 deletions of the same name apart.
        """
        ensure_private_dir(self._dir)
        target = self._dir / f"{profile_dir.name}.{uuid.uuid4().hex}"
        os.replace(profile_dir, target)
        return target

    async def purge_entry(self, entry: Path) -> None:
        """Remove 1 entry :meth:`take` returned, under :data:`PURGE_DEADLINE_S`. Never raises.

        What a close waits for: its own profile only, never a backlog a sweep left.
        """
        if entry.name not in self._purging:
            await self._purge_one(entry)

    async def purge(self) -> None:
        """Remove every entry in the trash, each under :data:`PURGE_DEADLINE_S`.

        A failure is logged and the entry stays for the next purge; nothing is raised.
        Entries another purge is already removing are left to it.
        """
        try:
            entries = [e for e in self._dir.iterdir() if e.name not in self._purging]
        except FileNotFoundError:
            return
        except OSError:
            logger.warning("Cannot list the trash %s; retried at the next purge", self._dir)
            return
        for entry in entries:
            await self._purge_one(entry)

    async def _purge_one(self, entry: Path) -> None:
        self._purging.add(entry.name)
        try:
            await bounded(asyncio.to_thread(_remove, entry), PURGE_DEADLINE_S)
        except TimeoutError:
            logger.warning("Removing %s is still running; the next purge resumes it", entry)
        except OSError:
            logger.warning("Failed to remove %s; retried at the next purge", entry, exc_info=True)
        finally:
            self._purging.discard(entry.name)


def _remove(entry: Path) -> None:
    """Remove 1 trash entry. ``rmtree`` unlinks symlinks inside the tree, never follows them."""
    if is_real_dir(entry):
        shutil.rmtree(entry, onexc=_ignore_missing)
    else:
        entry.unlink(missing_ok=True)


def _ignore_missing(_func: object, _path: str, exc: BaseException) -> None:
    """A file already gone (a concurrent purge, Firefox's own cleanup) is no failure."""
    if not isinstance(exc, FileNotFoundError):
        raise exc
