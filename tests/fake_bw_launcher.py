"""The launcher that puts the fake ``bw`` on ``PATH``, and seeing through it.

:func:`write_fake_bw` (harness side) writes it: POSIX gets an executable ``#!/bin/sh``
script that ``exec``s the interpreter; Windows a ``bw.cmd`` batch file, the shape npm
installs the real CLI in, found by ``shutil.which`` through ``PATHEXT``.

:func:`spawner_pid` (fake side) names the process that ran ``bw``. On POSIX it is the
parent. On Windows ``bw.cmd`` runs under its own ``cmd.exe``, and a venv's ``python.exe``
is a redirector that starts the base interpreter as ITS child, so the spawner is the
parent of the nearest ``cmd.exe`` ancestor, read from a Toolhelp process snapshot.
``fake_bw.py`` imports this module as ``tests.fake_bw_launcher`` (the harness puts the
repo root on ``PYTHONPATH`` for every child); stdlib only, like the fake itself.
"""

from __future__ import annotations

import ctypes
import os
import stat
import sys
from pathlib import Path

FAKE_BW_SCRIPT = Path(__file__).resolve().parent / "fake_bw.py"

_TH32CS_SNAPPROCESS = 0x00000002
_INVALID_HANDLE = ctypes.c_void_p(-1).value
_LAUNCHER_IMAGE = "cmd.exe"
# cmd.exe, then at most the venv redirector between it and this interpreter.
_MAX_LAUNCHER_DEPTH = 2
_DWORD = ctypes.c_uint32


class _ProcessEntry(ctypes.Structure):
    """``PROCESSENTRY32W``."""

    _fields_ = (
        ("dwSize", _DWORD),
        ("cntUsage", _DWORD),
        ("th32ProcessID", _DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", _DWORD),
        ("cntThreads", _DWORD),
        ("th32ParentProcessID", _DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", _DWORD),
        ("szExeFile", ctypes.c_wchar * 260),
    )


def write_fake_bw(bin_dir: Path) -> Path:
    """Write the launcher ``shutil.which("bw")`` finds in ``bin_dir``; return its path."""
    if sys.platform == "win32":
        launcher = bin_dir / "bw.cmd"
        launcher.write_text(f'@"{sys.executable}" "{FAKE_BW_SCRIPT}" %*\n', encoding="utf-8")
        return launcher
    launcher = bin_dir / "bw"
    launcher.write_text(
        f'#!/bin/sh\nexec "{sys.executable}" "{FAKE_BW_SCRIPT}" "$@"\n', encoding="utf-8"
    )
    launcher.chmod(launcher.stat().st_mode | stat.S_IXUSR)
    return launcher


def spawner_pid() -> int:
    """The pid of the process that ran ``bw``, past the Windows launcher chain."""
    parent = os.getppid()
    if sys.platform != "win32":
        return parent
    table = _process_table()
    pid = parent
    for _ in range(_MAX_LAUNCHER_DEPTH):
        if pid not in table:
            break
        image, grandparent = table[pid]
        if image.lower() == _LAUNCHER_IMAGE:
            return grandparent
        pid = grandparent
    return parent


def process_alive(pid: int) -> bool:
    """Whether ``pid`` names a live process (signal 0 on POSIX; on Windows
    ``os.kill`` would terminate it, so the Toolhelp snapshot answers)."""
    if sys.platform == "win32":
        return pid in _process_table()
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _process_table() -> dict[int, tuple[str, int]]:
    """Every live process: pid -> (image name, parent pid)."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    kernel32.Process32FirstW.argtypes = (ctypes.c_void_p, ctypes.POINTER(_ProcessEntry))
    kernel32.Process32NextW.argtypes = (ctypes.c_void_p, ctypes.POINTER(_ProcessEntry))
    kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
    snapshot = kernel32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if snapshot in (None, _INVALID_HANDLE):
        raise OSError(ctypes.get_last_error(), "CreateToolhelp32Snapshot failed")
    table: dict[int, tuple[str, int]] = {}
    try:
        entry = _ProcessEntry()
        entry.dwSize = ctypes.sizeof(_ProcessEntry)
        found = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while found:
            table[int(entry.th32ProcessID)] = (entry.szExeFile, int(entry.th32ParentProcessID))
            found = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
        return table
    finally:
        kernel32.CloseHandle(snapshot)
