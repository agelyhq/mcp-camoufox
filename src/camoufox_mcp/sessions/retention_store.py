"""Per-profile retention metadata: the stored choice and the last-use stamp.

1 small JSON file per profile, ``<data_dir>/profile_meta/<name>.json``. Not beside the
profile directory, because a profile name may contain ``.`` and ``profiles/foo.json``
would be the profile named ``foo.json``; and never inside it, because that directory is
Firefox's and nothing we keep belongs where the browser can read it.

Only the holder of a profile's lock writes its file, which is what keeps 2 processes
sharing a data dir from losing each other's updates.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import tempfile
from dataclasses import dataclass
from typing import TYPE_CHECKING

from camoufox_mcp.config import ensure_private_dir
from camoufox_mcp.config_sessions import RETENTION_NEVER
from camoufox_mcp.profile_name import is_valid_profile

if TYPE_CHECKING:
    from pathlib import Path

logger = logging.getLogger(__name__)

META_DIR_NAME = "profile_meta"
_SUFFIX = ".json"


@dataclass(frozen=True)
class ProfileMeta:
    """What this server keeps about 1 profile.

    ``retention_days`` is ``None`` when the profile follows the server default, and
    ``default_days`` is that default in the process that wrote the file: a sweeper
    sharing the data dir with another default never applies a harsher one than the
    process that last used the profile. ``last_used`` is wall-clock epoch seconds
    written by this server, never read from file mtimes: Firefox touches its own files
    whenever it pleases.
    """

    retention_days: int | None
    last_used: float
    default_days: int


class UnreadableMetadataError(Exception):
    """A metadata file exists but cannot be read or parsed.

    Never treated as absent: absent earns a fresh stamp following the server default,
    which would overwrite a stored ``-1`` and delete the profile days later. The file is
    left as it is and the profile kept until an explicit choice replaces it.
    """

    def __init__(self, profile: str, detail: str) -> None:
        super().__init__(f"retention metadata of profile '{profile}' is unreadable: {detail}")
        self.profile = profile


def is_retention_days(value: object) -> bool:
    """Whether ``value`` is a retention: a whole number ``>= -1``, never a ``bool``."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= RETENTION_NEVER


class RetentionStore:
    """Reads and atomically writes the metadata files under ``<data_dir>/profile_meta``."""

    def __init__(self, data_dir: Path) -> None:
        self._dir = data_dir / META_DIR_NAME

    def read(self, profile: str) -> ProfileMeta | None:
        """``profile``'s metadata, or ``None`` when it has no file.

        Raises :class:`UnreadableMetadataError` when the file exists but cannot be read
        (an I/O or permission error), is not JSON (a truncated or empty file), or does
        not hold valid values.
        """
        try:
            raw = json.loads(self._path(profile).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as exc:
            raise UnreadableMetadataError(profile, f"{type(exc).__name__}: {exc}") from exc
        meta = _parsed(raw)
        if meta is None:
            raise UnreadableMetadataError(profile, "invalid values")
        return meta

    def write(self, profile: str, meta: ProfileMeta) -> None:
        """Replace ``profile``'s file in 1 step: a reader sees the old file or the new one.

        The new bytes reach the disk before the rename, so a crash or a power loss
        never leaves an empty file under the profile's name.
        """
        ensure_private_dir(self._dir)
        payload = json.dumps(
            {
                "retention_days": meta.retention_days,
                "default_days": meta.default_days,
                "last_used": meta.last_used,
            }
        )
        fd, tmp = tempfile.mkstemp(dir=self._dir, prefix=".tmp-", suffix=_SUFFIX)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self._path(profile))
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
        _sync_dir(self._dir)

    def remove(self, profile: str) -> None:
        """Delete ``profile``'s file; absent already is fine."""
        with contextlib.suppress(FileNotFoundError):
            self._path(profile).unlink()

    def names(self) -> list[str]:
        """Every valid profile name that has a metadata file."""
        try:
            entries = list(self._dir.iterdir())
        except FileNotFoundError:
            return []
        names = []
        for entry in entries:
            stem = entry.name.removesuffix(_SUFFIX)
            if entry.name.endswith(_SUFFIX) and is_valid_profile(stem):
                names.append(stem)
        return names

    def _path(self, profile: str) -> Path:
        return self._dir / f"{profile}{_SUFFIX}"


def _sync_dir(directory: Path) -> None:
    """Persist a rename in ``directory``, best effort: Windows cannot open a directory."""
    try:
        fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        with contextlib.suppress(OSError):
            os.fsync(fd)
    finally:
        os.close(fd)


def _parsed(raw: object) -> ProfileMeta | None:
    if not isinstance(raw, dict):
        return None
    days, default = raw.get("retention_days"), raw.get("default_days")
    last_used = raw.get("last_used")
    if days is not None and not is_retention_days(days):
        return None
    if not is_retention_days(default):
        return None
    if isinstance(last_used, bool) or not isinstance(last_used, (int, float)):
        return None
    return ProfileMeta(retention_days=days, last_used=float(last_used), default_days=default)
