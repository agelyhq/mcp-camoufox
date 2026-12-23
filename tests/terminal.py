"""The entry point run from a terminal, as a person types it: a prompt, keys, an echo.

``getpass`` opens ``/dev/tty``, not stdin, so a password prompt only exists for a process
that has a controlling terminal. :class:`Terminal` gives it a pseudo-terminal of its own.
POSIX only: ``pty`` does not exist on Windows.
"""

from __future__ import annotations

import os
import select
import subprocess
import sys
import time
from typing import TYPE_CHECKING, Self

from tests.stdio_server import EXIT_DEADLINE_S, SERVER_ARGS

if TYPE_CHECKING:
    from types import TracebackType

CTRL_C = "\x03"
CTRL_D = "\x04"

# Run in the new session: takes the pseudo-terminal as its controlling one, then becomes
# the entry point, so the keys typed reach the real process and no wrapper.
_TAKE_TERMINAL = """
import fcntl, os, sys, termios
fcntl.ioctl(0, termios.TIOCSCTTY, 0)
os.execv(sys.executable, [sys.executable, *sys.argv[1:]])
"""


class Terminal:
    """``python -m camoufox_mcp.server <args>`` on a pseudo-terminal.

    ``output`` is everything the terminal showed so far, echo included.
    """

    def __init__(self, *args: str) -> None:
        self.output = ""
        self._master, slave = os.openpty()
        try:
            self._process = subprocess.Popen(
                [sys.executable, "-c", _TAKE_TERMINAL, *SERVER_ARGS, *args],
                stdin=slave,
                stdout=slave,
                stderr=slave,
                start_new_session=True,
            )
        finally:
            os.close(slave)

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if self._process.poll() is None:
            self._process.kill()
        self._process.wait()
        os.close(self._master)

    def wait_for(self, text: str) -> None:
        """Read until the terminal shows ``text``."""
        end = time.monotonic() + EXIT_DEADLINE_S
        while text not in self.output:
            assert self._read(end), f"the terminal never showed {text!r}:\n{self.output}"

    def type(self, keys: str) -> None:
        os.write(self._master, keys.encode("utf-8"))

    def exit_code(self) -> int:
        """Read what is left, then the status the process ended with."""
        end = time.monotonic() + EXIT_DEADLINE_S
        while self._read(end):
            pass
        assert time.monotonic() < end, f"still running:\n{self.output}"
        return self._process.wait(timeout=EXIT_DEADLINE_S)

    def lines(self) -> list[str]:
        """The non-blank lines shown, without the terminal's carriage returns."""
        shown = (line.strip() for line in self.output.splitlines())
        return [line for line in shown if line]

    def _read(self, end: float) -> bool:
        """Take the next output; ``False`` once the process hung up or ``end`` passed."""
        ready, _, _ = select.select([self._master], [], [], max(0.0, end - time.monotonic()))
        if not ready:
            return False
        try:
            chunk = os.read(self._master, 4096)
        except OSError:  # EIO: the last process holding the terminal is gone
            return False
        self.output += chunk.decode("utf-8", errors="replace")
        return bool(chunk)
