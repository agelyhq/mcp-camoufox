"""The cold-cache install is serialized process-wide, and a waiter reuses the result.

The launch path (``ensure_cache``) and the 24h background refresh both reach ``_install``
on their own worker threads in the same server process. Without mutual exclusion they race
``download``/``extract``/``promote`` and rmtree the ``<version>/`` dir the peer's copytree is
reading, which fails open to a browser launched without the addon while a key was configured.

The test is event-driven, never timed. Thread A parks inside its ``download`` callback while
holding the install lock. Thread B then reaches ``_install`` and blocks acquiring the same
lock; an instrumented lock (substituted through the public :data:`INSTALL_LOCK` seam) signals
that contention. Only once B is proven blocked is A released, after which B re-checks under
the lock, finds the version cached and returns WITHOUT a second download. Remove the locking
and ``blocked`` never fires (the poll expires) and the second download runs: the test fails.
"""

from __future__ import annotations

import io
import json
import threading
import zipfile
from typing import TYPE_CHECKING

from camoufox_mcp.sessions import capmonster_cache
from camoufox_mcp.sessions.capmonster_cache import cached_base_dir, refresh_cache
from tests.updater_harness import config_for
from tests.waits import poll_until_sync

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

_GUARD_S = 15.0


class _InstrumentedLock:
    """A lock that announces, on an event, that a second caller had to block on it."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.blocked = threading.Event()

    def acquire(self, blocking: bool = True, timeout: float = -1) -> bool:
        if self._lock.acquire(blocking=False):
            return True
        self.blocked.set()
        return self._lock.acquire(blocking, timeout)

    def release(self) -> None:
        self._lock.release()

    def __enter__(self) -> _InstrumentedLock:
        self.acquire()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.release()


def _xpi_bytes() -> bytes:
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as xpi:
        xpi.writestr("manifest.json", json.dumps({"manifest_version": 2, "version": "x"}))
        xpi.writestr("defaultSettings.json", json.dumps({"clientKey": "demo"}))
        xpi.writestr("content.js", "const x=t;")
        xpi.writestr("background.js", "const x=t;")
    return archive.getvalue()


def _query(_endpoint: str) -> tuple[str, str]:
    return "1.4.6", "http://amo.test/cm.xpi"


def test_concurrent_installs_are_mutually_exclusive(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = config_for(data_dir, monkeypatch, CAMOUFOX_CAPMONSTER_KEY="k")
    lock = _InstrumentedLock()
    monkeypatch.setattr(capmonster_cache, "INSTALL_LOCK", lock)

    payload = _xpi_bytes()
    downloads = 0
    count_lock = threading.Lock()
    first_in_download = threading.Event()
    first_may_finish = threading.Event()
    errors: list[Exception] = []

    def first_download(_url: str, dest: Path) -> None:
        nonlocal downloads
        with count_lock:
            downloads += 1
        first_in_download.set()
        first_may_finish.wait(_GUARD_S)
        dest.write_bytes(payload)

    def second_download(_url: str, dest: Path) -> None:
        nonlocal downloads
        with count_lock:
            downloads += 1
        dest.write_bytes(payload)

    def run(download) -> None:
        try:
            refresh_cache(config, query=_query, download=download)
        except Exception as exc:  # surfaced to the test thread instead of lost
            errors.append(exc)

    first = threading.Thread(target=run, args=(first_download,))
    first.start()
    assert poll_until_sync(first_in_download.is_set, deadline=_GUARD_S), "install A never started"

    second = threading.Thread(target=run, args=(second_download,))
    second.start()
    # B is now inside _install, blocked acquiring the lock A holds while parked in its
    # download. That contention is the proof the critical section is mutually exclusive.
    assert poll_until_sync(lock.blocked.is_set, deadline=_GUARD_S), "install B was not serialized"

    first_may_finish.set()
    first.join(_GUARD_S)
    second.join(_GUARD_S)

    assert not errors, errors
    assert not first.is_alive() and not second.is_alive()
    # B re-checked under the lock, found 1.4.6 cached and reused it: only A downloaded.
    assert downloads == 1
    base = cached_base_dir(config)
    assert base is not None and (base / "manifest.json").is_file()
