"""What a credential call did, carried from the tool body to the record it earns.

The same channel as ``_target_notes``, for the 2 credential tools: the ``@tool`` wrapper
sees neither which vault item was picked nor what the vault answered, and the record is
written after the body returns. Each credential body opens a fresh note first, so
nothing one call noted can reach the next.

Only descriptions are ever noted (a ref, an account, a domain, a field name, an
outcome word, a count): never a value the vault returned.
"""

from __future__ import annotations

from contextvars import ContextVar
from typing import Any

from camoufox_mcp.telemetry import truncate_arg

_NOTE: ContextVar[dict[str, Any] | None] = ContextVar("camoufox_credential_note", default=None)

# The closed set of keys a note may carry: anything else is a programming error, and
# refusing it keeps an accidental ``value=`` from ever reaching the log.
_KEYS = frozenset({"ref", "account", "domain", "field", "result", "count", "locked", "unavailable"})


def begin_credential_note() -> None:
    """Open this call's note, discarding whatever an earlier call left in the context."""
    _NOTE.set({})


def note_credential(**fields: Any) -> None:
    """Record descriptive fields of the current credential call.

    Raises ``ValueError`` for a key outside the closed set, so a value can never be
    noted by mistake.
    """
    unknown = set(fields) - _KEYS
    if unknown:
        raise ValueError(f"unknown credential note key(s): {', '.join(sorted(unknown))}")
    note = _NOTE.get()
    if note is not None:
        note.update(fields)


def credential_analytics(_args: dict[str, Any]) -> dict[str, Any]:
    """The telemetry enrichment of a credential tool: ``{"credential": {...}}``.

    Total: it reads only the note this module owns, and returns ``{}`` on anything
    unexpected. The key does not collide with any ``UsageRecord`` field, and every
    string is capped at the argument ceiling because this dict bypasses
    ``truncate_args``.
    """
    try:
        note = _NOTE.get()
        if not note:
            return {}
        return {"credential": {key: _capped(value) for key, value in note.items()}}
    except Exception:
        return {}


def _capped(value: Any) -> Any:
    if isinstance(value, str):
        return truncate_arg(value)
    if isinstance(value, (list, tuple)):
        return [_capped(item) for item in value]
    return value
