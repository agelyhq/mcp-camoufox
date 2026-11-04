"""Decoding what ``bw`` prints on stdout, the one place that knows it may be malformed.

Every failure raises :class:`BitwardenUnavailableError` with the fixed :data:`UNPARSABLE`
message and ``from None``: a decoder's own message quotes the document it choked on,
which may hold vault content.
"""

from __future__ import annotations

import json
from typing import Any

from camoufox_mcp.credentials.errors import BitwardenUnavailableError

UNPARSABLE = "unparsable bw output"


def unparsable() -> BitwardenUnavailableError:
    """The error for a ``bw`` answer whose shape is not the one expected."""
    return BitwardenUnavailableError(UNPARSABLE)


def load_json(raw: bytes) -> Any:
    """``raw`` parsed as JSON."""
    try:
        return json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        raise unparsable() from None


def decode_text(raw: bytes) -> str:
    """``raw`` decoded as UTF-8."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise unparsable() from None


def parse_status(raw: bytes) -> str:
    """The ``status`` word of a ``bw status`` JSON object."""
    text = decode_text(raw)
    try:
        data = json.loads(text)
    except ValueError:
        raise unparsable() from None
    status = data.get("status") if isinstance(data, dict) else None
    if not isinstance(status, str):
        raise unparsable()
    return status
