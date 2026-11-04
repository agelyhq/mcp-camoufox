"""A value that never renders itself: the only way to the plaintext is :meth:`reveal`."""

from __future__ import annotations

from typing import NoReturn

_MASK = "<secret>"


class Secret:
    """Wraps a credential so repr, str, f-strings and logs show ``<secret>``.

    Equality and hashing stay identity-based, so a secret cannot be probed by
    comparison, and pickling is refused so it never leaves the process by accident.
    """

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        self._value = value

    def reveal(self) -> str:
        """The plaintext. Call it only at the point the value is handed to the page."""
        return self._value

    def __repr__(self) -> str:
        return _MASK

    def __str__(self) -> str:
        return _MASK

    def __format__(self, format_spec: str) -> str:
        return _MASK

    def __reduce__(self) -> NoReturn:
        raise TypeError("a Secret is never pickled")
