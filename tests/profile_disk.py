"""Profiles laid out on disk the way days of disuse leave them.

A retention counts in days, so a test ages a profile through the 2 records the server
reads: its metadata file and its telemetry log's mtime. A profile that only has to be there
needs no browser: the sweep reads directories.
"""

from __future__ import annotations

import json
import os
import time
from typing import TYPE_CHECKING

from camoufox_mcp.sessions.retention_policy import SECONDS_PER_DAY
from camoufox_mcp.sessions.retention_store import META_DIR_NAME
from tests.helpers import telemetry_records
from tests.waits import poll_until

if TYPE_CHECKING:
    from pathlib import Path

# The file proving a directory is the one the test made, untouched.
WITNESS = "cookies.sqlite"
SWEEP_DEADLINE_S = 60.0


def meta_file(data_dir: Path, name: str) -> Path:
    return data_dir / META_DIR_NAME / f"{name}.json"


def write_meta(
    data_dir: Path,
    name: str,
    *,
    retention_days: object = None,
    unused_days: float = 0.0,
    default_days: int = 2,
) -> None:
    """Metadata saying ``name`` was last used ``unused_days`` ago."""
    path = meta_file(data_dir, name)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    document = {
        "retention_days": retention_days,
        "default_days": default_days,
        "last_used": time.time() - unused_days * SECONDS_PER_DAY,
    }
    path.write_text(json.dumps(document), encoding="utf-8")


def age_log(data_dir: Path, name: str, unused_days: float) -> None:
    """Date ``name``'s telemetry log, creating it, to ``unused_days`` ago."""
    log = data_dir / "logs" / f"{name}.jsonl"
    log.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    log.touch()
    then = time.time() - unused_days * SECONDS_PER_DAY
    os.utime(log, (then, then))


def make_dir(path: Path) -> Path:
    """A directory holding :data:`WITNESS`."""
    path.mkdir(parents=True)
    (path / WITNESS).write_text(path.name, encoding="utf-8")
    return path


def intact(path: Path) -> bool:
    """Whether :func:`make_dir`'s directory is still there with its content."""
    witness = path / WITNESS
    return witness.is_file() and witness.read_text(encoding="utf-8") == path.name


def make_due(data_dir: Path, name: str, *, retention_days: int | None = 0) -> Path:
    """A profile directory a sweep must delete: 10 days unused, retention 0 unless given."""
    write_meta(data_dir, name, retention_days=retention_days, unused_days=10)
    return make_dir(data_dir / "profiles" / name)


def deleted_profiles(data_dir: Path) -> list[str]:
    """Every profile the servers sharing ``data_dir`` recorded as deleted."""
    log = data_dir / "logs" / "_server.jsonl"
    if not log.exists():
        return []
    return [r["args"]["profile"] for r in telemetry_records(log) if r["tool"] == "profile_deleted"]


async def swept_past(data_dir: Path, control: str) -> None:
    """Wait until a sweep recorded the deletion of ``control``.

    A sweep reviews names in sorted order, so a control sorting last proves that every
    other profile was reviewed, and kept, before it.
    """

    async def deleted() -> list[str]:
        return deleted_profiles(data_dir)

    names, swept = await poll_until(
        deleted, lambda found: control in found, deadline=SWEEP_DEADLINE_S
    )
    assert swept, f"no sweep deleted the control {control!r}: {names}"
