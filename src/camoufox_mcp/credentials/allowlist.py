"""Which vault items this server may ever read: the collections and folders bearing the
configured name (``CAMOUFOX_BITWARDEN_ALLOWLIST``, ``Agents`` by default).

Containers are resolved by NAME on every call, so renaming or deleting the collection in
Bitwarden withdraws access at once. Everything here is read-only: no ``bw`` command that
creates, edits or deletes is ever issued.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from camoufox_mcp.credentials.bw_output import load_json, unparsable
from camoufox_mcp.credentials.items import VaultItem, parse_items

if TYPE_CHECKING:
    from camoufox_mcp.config_bitwarden import AccountConfig, BitwardenConfig
    from camoufox_mcp.credentials.bw_cli import BwRunner
    from camoufox_mcp.credentials.secret import Secret


@dataclass(frozen=True)
class AllowedContainers:
    """Ids of the collections and folders whose items are readable."""

    collection_ids: frozenset[str]
    folder_ids: frozenset[str]


async def allowed_containers(
    runner: BwRunner, account: AccountConfig, session: Secret, config: BitwardenConfig
) -> AllowedContainers:
    """Resolve ``config.allowlist_name`` to the ids of the collections and folders bearing it."""
    name = config.allowlist_name
    return AllowedContainers(
        collection_ids=await _resolve(runner, account, session, "collections", name),
        folder_ids=await _resolve(runner, account, session, "folders", name),
    )


def is_allowlisted(item: VaultItem, allowed: AllowedContainers) -> bool:
    """In an allowed collection, or a personal item in an allowed folder.

    A folder is a per-user view, so an organization item filed there by one member is
    not thereby allowlisted: only the collection grants an organization item.
    """
    if item.collection_ids & allowed.collection_ids:
        return True
    return item.organization_id is None and item.folder_id in allowed.folder_ids


async def allowlisted_items(
    runner: BwRunner, account: AccountConfig, session: Secret, allowed: AllowedContainers
) -> list[VaultItem]:
    """Every allowlisted login item, one ``bw list items`` per container, deduplicated.

    ``bw`` ORs combined filters, so each container is listed on its own call.
    """
    queries = [("--collectionid", cid) for cid in sorted(allowed.collection_ids)]
    queries += [("--folderid", fid) for fid in sorted(allowed.folder_ids)]
    by_id: dict[str, VaultItem] = {}
    for flag, container_id in queries:
        raw = await runner.run(account, ("list", "items", flag, container_id), session)
        for item in parse_items(raw):
            if is_allowlisted(item, allowed):
                by_id.setdefault(item.id, item)
    return list(by_id.values())


async def _resolve(
    runner: BwRunner, account: AccountConfig, session: Secret, kind: str, name: str
) -> frozenset[str]:
    data = load_json(await runner.run(account, ("list", kind), session))
    if not isinstance(data, list):
        raise unparsable()
    ids: set[str] = set()
    for obj in data:
        if isinstance(obj, dict) and obj.get("name") == name and isinstance(obj.get("id"), str):
            ids.add(obj["id"])
    return frozenset(ids)
