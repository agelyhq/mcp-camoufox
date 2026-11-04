"""Parse the JSON ``bw list items`` and ``bw get item`` print into vault items.

A :class:`VaultItem` carries what a listing may show and what an allowlist or domain
check needs; it never retains a password. The raw object of ``bw get item`` is kept
only by the caller resolving a field, and read through :func:`login_field`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from camoufox_mcp.credentials.bw_output import load_json, unparsable
from camoufox_mcp.credentials.secret import Secret
from camoufox_mcp.credentials.totp import DEFAULT_PERIOD_S, totp_period
from camoufox_mcp.credentials.uri_match import LoginUri

# Bitwarden's cipher type for a login item.
LOGIN_TYPE = 1
LOGIN_FIELDS = frozenset({"username", "password"})


@dataclass(frozen=True)
class VaultItem:
    """A login item as listed by ``bw``, without its secret values."""

    id: str
    name: str
    username: str | None
    has_password: bool
    has_totp: bool
    uris: tuple[LoginUri, ...]
    collection_ids: frozenset[str]
    folder_id: str | None
    organization_id: str | None


def parse_items(raw: bytes) -> list[VaultItem]:
    """Login items of a ``bw list items`` JSON array; every other type is dropped."""
    data = load_json(raw)
    if not isinstance(data, list):
        raise unparsable()
    items: list[VaultItem] = []
    for obj in data:
        item = _to_item(obj)
        if item is not None:
            items.append(item)
    return items


def parse_item(raw: bytes) -> tuple[VaultItem, dict[str, Any]] | None:
    """The item of a ``bw get item`` object with its raw object; ``None`` if not a login."""
    data = load_json(raw)
    if not isinstance(data, dict):
        raise unparsable()
    item = _to_item(data)
    if item is None:
        return None
    return item, data


def login_field(obj: dict[str, Any], field: str) -> Secret | None:
    """The ``username`` or ``password`` of a raw item object, ``None`` when empty."""
    if field not in LOGIN_FIELDS:
        raise ValueError(f"login_field reads username or password, not {field!r}")
    value = _login(obj).get(field)
    if not isinstance(value, str) or value == "":
        return None
    return Secret(value)


def has_totp(obj: dict[str, Any]) -> bool:
    """Whether a raw item object carries a TOTP seed."""
    value = _login(obj).get("totp")
    return isinstance(value, str) and value != ""


def totp_period_of(obj: dict[str, Any]) -> int:
    """The period of a raw item object's TOTP seed; the seed itself never leaves here."""
    value = _login(obj).get("totp")
    return totp_period(value) if isinstance(value, str) else DEFAULT_PERIOD_S


def _login(obj: dict[str, Any]) -> dict[str, Any]:
    login = obj.get("login")
    return login if isinstance(login, dict) else {}


def _to_item(obj: Any) -> VaultItem | None:
    if not isinstance(obj, dict) or obj.get("type") != LOGIN_TYPE:
        return None
    item_id = obj.get("id")
    if not isinstance(item_id, str):
        raise unparsable()
    login = _login(obj)
    username = login.get("username")
    password = login.get("password")
    return VaultItem(
        id=item_id,
        name=_optional_str(obj.get("name")) or "",
        username=_optional_str(username) or None,
        has_password=isinstance(password, str) and password != "",
        has_totp=has_totp(obj),
        uris=_uris(login.get("uris")),
        collection_ids=_ids(obj.get("collectionIds")),
        folder_id=_optional_str(obj.get("folderId")),
        organization_id=_optional_str(obj.get("organizationId")),
    )


def _uris(raw: Any) -> tuple[LoginUri, ...]:
    if not isinstance(raw, list):
        return ()
    uris: list[LoginUri] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        uri = entry.get("uri")
        if not isinstance(uri, str) or uri.strip() == "":
            continue
        match = entry.get("match")
        valid = isinstance(match, int) and not isinstance(match, bool)
        uris.append(LoginUri(uri=uri, match=match if valid else None))
    return tuple(uris)


def _ids(raw: Any) -> frozenset[str]:
    if not isinstance(raw, list):
        return frozenset()
    return frozenset(value for value in raw if isinstance(value, str))


def _optional_str(value: Any) -> str | None:
    return value if isinstance(value, str) else None
