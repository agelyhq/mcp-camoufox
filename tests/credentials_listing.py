"""Reading a ``list_credentials`` result back into a structure a test can assert on."""

from __future__ import annotations

import re
from dataclasses import dataclass

_LISTING = re.compile(
    r"^(?P<count>\d+) credential\(s\) for (?P<domain>\S+)"
    r"(?:: (?P<items>.*?))?(?: \| locked: (?P<locked>.*?))?(?: \| unavailable: (?P<unav>.*))?$"
)
_ENTRY = re.compile(r'^(?P<ref>\S+) "(?P<name>.*)" user=(?P<user>\S+) fields=(?P<fields>\S*)$')


@dataclass(frozen=True)
class ListedCredential:
    name: str
    user: str
    fields: tuple[str, ...]


@dataclass(frozen=True)
class Listing:
    count: int
    domain: str
    entries: dict[str, ListedCredential]
    locked: tuple[str, ...]
    unavailable: tuple[str, ...]


def parse_listing(text: str) -> Listing:
    """Parse a ``list_credentials`` result, failing loudly on any other shape."""
    assert "\n" not in text, f"listing must be one line: {text!r}"
    match = _LISTING.match(text)
    assert match, f"not a listing: {text!r}"
    entries: dict[str, ListedCredential] = {}
    chunks = match["items"].split("; ") if match["items"] else []
    for chunk in chunks:
        entry = _ENTRY.match(chunk)
        assert entry, f"not a listing entry: {chunk!r} in {text!r}"
        fields = tuple(entry["fields"].split(",")) if entry["fields"] else ()
        entries[entry["ref"]] = ListedCredential(entry["name"], entry["user"], fields)
    assert len(entries) == int(match["count"]), text
    locked = tuple(match["locked"].split(", ")) if match["locked"] else ()
    unavailable = tuple(match["unav"].split(", ")) if match["unav"] else ()
    return Listing(int(match["count"]), match["domain"], entries, locked, unavailable)
