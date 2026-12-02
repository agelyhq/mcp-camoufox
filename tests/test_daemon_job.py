"""A daemon spawned under an MCP client's kill-on-close Job Object.

An MCP client may run its server inside a Windows Job Object with
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE (the Python ``mcp`` library does), so that closing
the client kills the whole process tree. The daemon must leave that job when the job
lets it, or a short client run takes the daemon and its browsers down with it and the
next proxy finds a stale advert. When the job forbids breakaway the daemon cannot
leave, and the proxy has to say so rather than fail.

Each test stages the client: a job, a proxy-side process assigned to it that runs the
real spawn path, then the client's exit as the job's last handle closing.
"""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from camoufox_mcp.daemon.spawn import probe_health
from camoufox_mcp.daemon.spawn_windows import STILL_IN_JOB_WARNING
from tests.daemon_harness import (
    ENDPOINT,
    IS_WINDOWS,
    Harness,
    daemon_diagnostics,
    daemon_session,
    wait_gone,
)
from tests.waits import DEADLINE_S, poll_until_sync

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

pytestmark = pytest.mark.skipif(
    not IS_WINDOWS, reason="Job Objects are a Windows mechanism; POSIX detaches by session"
)

_KILL_ON_JOB_CLOSE = 0x2000
_BREAKAWAY_OK = 0x800
_EXTENDED_LIMIT_INFORMATION = 9
_BASIC_PROCESS_ID_LIST = 3
_MAX_LISTED_PIDS = 256
_ASSIGN_ACCESS = 0x0100 | 0x0001  # PROCESS_SET_QUOTA | PROCESS_TERMINATE

# The proxy side: wait to be in the job, spawn through the public entry point, report
# the daemon's /health, then stay alive (in the job) until the job is closed on it.
_PROXY_SIDE = r"""
import json, sys
sys.stdin.readline()
from camoufox_mcp.config import ServerConfig
from camoufox_mcp.daemon.endpoint import select_endpoint
from camoufox_mcp.daemon.spawn import ensure_daemon, probe_health
cfg = ServerConfig.from_env()
ensure_daemon(cfg, select_endpoint())
print(json.dumps(probe_health(cfg, select_endpoint())), flush=True)
sys.stdin.readline()
"""


class _Basic(ctypes.Structure):
    _fields_ = [
        ("per_process_user_time_limit", ctypes.c_int64),
        ("per_job_user_time_limit", ctypes.c_int64),
        ("limit_flags", ctypes.c_uint32),
        ("minimum_working_set_size", ctypes.c_size_t),
        ("maximum_working_set_size", ctypes.c_size_t),
        ("active_process_limit", ctypes.c_uint32),
        ("affinity", ctypes.c_size_t),
        ("priority_class", ctypes.c_uint32),
        ("scheduling_class", ctypes.c_uint32),
    ]


class _Extended(ctypes.Structure):
    _fields_ = [
        ("basic", _Basic),
        ("io_counters", ctypes.c_uint64 * 6),
        ("process_memory_limit", ctypes.c_size_t),
        ("job_memory_limit", ctypes.c_size_t),
        ("peak_process_memory_used", ctypes.c_size_t),
        ("peak_job_memory_used", ctypes.c_size_t),
    ]


class _PidList(ctypes.Structure):
    _fields_ = [
        ("assigned", ctypes.c_uint32),
        ("listed", ctypes.c_uint32),
        ("pids", ctypes.c_size_t * _MAX_LISTED_PIDS),
    ]


class _ClientJob:
    """A kill-on-close Job Object, as an MCP client creates one for its server."""

    def __init__(self, extra_flags: int) -> None:
        self._k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._k32.CreateJobObjectW.restype = ctypes.c_void_p
        self.handle = self._k32.CreateJobObjectW(None, None)
        assert self.handle, ctypes.WinError(ctypes.get_last_error())
        info = _Extended()
        info.basic.limit_flags = _KILL_ON_JOB_CLOSE | extra_flags
        ok = self._k32.SetInformationJobObject(
            ctypes.c_void_p(self.handle),
            _EXTENDED_LIMIT_INFORMATION,
            ctypes.byref(info),
            ctypes.sizeof(info),
        )
        assert ok, ctypes.WinError(ctypes.get_last_error())

    def assign(self, pid: int) -> None:
        self._k32.OpenProcess.restype = ctypes.c_void_p
        process = self._k32.OpenProcess(_ASSIGN_ACCESS, False, pid)
        assert process, ctypes.WinError(ctypes.get_last_error())
        try:
            ok = self._k32.AssignProcessToJobObject(
                ctypes.c_void_p(self.handle), ctypes.c_void_p(process)
            )
            assert ok, ctypes.WinError(ctypes.get_last_error())
        finally:
            self._k32.CloseHandle(ctypes.c_void_p(process))

    def pids(self) -> set[int]:
        listing = _PidList()
        ok = self._k32.QueryInformationJobObject(
            ctypes.c_void_p(self.handle),
            _BASIC_PROCESS_ID_LIST,
            ctypes.byref(listing),
            ctypes.sizeof(listing),
            None,
        )
        assert ok, ctypes.WinError(ctypes.get_last_error())
        return {int(listing.pids[i]) for i in range(listing.listed)}

    def close(self) -> None:
        """The client exiting: its last handle on the job goes, and the job kills."""
        if self.handle:
            self._k32.CloseHandle(ctypes.c_void_p(self.handle))
            self.handle = None


@pytest.fixture
def daemon_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[Harness]:
    """Isolated daemon for one test (see :mod:`tests.daemon_harness`)."""
    yield from daemon_session(monkeypatch)


def _spawn_under_job(job: _ClientJob, stderr_path: Path) -> tuple[subprocess.Popen, dict]:
    """Run the spawn path from a process inside ``job``; return it and the daemon health."""
    with stderr_path.open("wb") as stderr:
        proxy = subprocess.Popen(
            [sys.executable, "-c", _PROXY_SIDE],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=stderr,
            env=dict(os.environ),
            text=True,
        )
    job.assign(proxy.pid)  # before it spawns anything: it waits for this line
    proxy.stdin.write("in the job\n")
    proxy.stdin.flush()
    line = proxy.stdout.readline()
    assert line, f"the proxy side died: {stderr_path.read_text(errors='replace')}"
    return proxy, json.loads(line)


def _close_client(job: _ClientJob, proxy: subprocess.Popen) -> None:
    """Close the job and wait for its kill to land on the proxy side."""
    job.close()
    proxy.wait(timeout=DEADLINE_S)
    for stream in (proxy.stdin, proxy.stdout):
        stream.close()


def test_daemon_outlives_a_kill_on_close_job_that_allows_breakaway(
    daemon_env: Harness, tmp_path: Path
) -> None:
    cfg = daemon_env.cfg
    job = _ClientJob(_BREAKAWAY_OK)
    try:
        proxy, health = _spawn_under_job(job, tmp_path / "proxy.stderr")
        pid = int(health["pid"])
        daemon_env.track(pid)
        assert pid not in job.pids(), "the daemon was spawned inside the client's job"
        _close_client(job, proxy)
    finally:
        job.close()

    def same_daemon_answers() -> bool:
        answer = probe_health(cfg, ENDPOINT)
        return answer is not None and int(answer["pid"]) == pid

    assert poll_until_sync(same_daemon_answers, deadline=DEADLINE_S), daemon_diagnostics(
        cfg, "the daemon died with the client's job"
    )
    assert STILL_IN_JOB_WARNING not in (tmp_path / "proxy.stderr").read_text(errors="replace")


def test_a_job_forbidding_breakaway_is_reported_not_fatal(
    daemon_env: Harness, tmp_path: Path
) -> None:
    cfg = daemon_env.cfg
    job = _ClientJob(0)
    try:
        proxy, health = _spawn_under_job(job, tmp_path / "proxy.stderr")
        pid = int(health["pid"])
        daemon_env.track(pid)
        assert pid in job.pids()
        _close_client(job, proxy)
    finally:
        job.close()

    assert STILL_IN_JOB_WARNING in (tmp_path / "proxy.stderr").read_text(errors="replace")
    assert wait_gone(cfg), daemon_diagnostics(cfg, "the job's kill should have reached the daemon")
