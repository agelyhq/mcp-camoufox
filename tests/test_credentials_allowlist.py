"""Which vault items a page can see: the container allowlist and the URI match rules.

The allowlist is 1 configured NAME for both kinds of container, so each scenario also
proves the server resolved the ids itself. Real Camoufox and Flask, a fake ``bw`` and keyring.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

import pytest
from fastmcp import Client

from tests.credentials_harness import (
    SKIP_ON_WINDOWS,
    CredentialWorld,
    VaultSpec,
    collection,
    folder,
    login_item,
    uri,
)
from tests.credentials_listing import (
    parse_listing,
)
from tests.credentials_vaults import (
    AGELY_SESSION,
    COLLECTION_AGENTS,
    COLLECTION_PRIVATE,
    FOLDER_AGENTS,
    FOLDER_OTHER,
    LOGIN_ID,
    MATCH_DOMAIN,
    MATCH_EXACT,
    MATCH_HOST,
    MATCH_NEVER,
    MATCH_REGEX,
    MATCH_STARTS_WITH,
    login_vault,
    make_id,
    ref,
)
from tests.helpers import open_page, tool_text

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = SKIP_ON_WINDOWS

UNKNOWN = "refused: unknown credential"
NO_MATCH = "refused: page does not match the credential's URIs"


@pytest.fixture
def world(tmp_path: Path) -> CredentialWorld:
    return CredentialWorld(tmp_path)


def _item(n: int, uris: list[dict], **where: object) -> dict:
    return login_item(
        make_id(n), f"Item {n}", username=f"user{n}", password=f"pw-{n}-Zq8", uris=uris, **where
    )


async def _listing_and_fills(
    world: CredentialWorld,
    monkeypatch: pytest.MonkeyPatch,
    data_dir: Path,
    url: str,
    refs: list[str],
) -> tuple[set[str], dict[str, str]]:
    """The refs ``url`` lists, and what filling a password from each of ``refs`` answers."""
    world.store_session("agely", unlocked_at=time.time())
    async with Client(world.server(monkeypatch, data_dir)) as client:
        await open_page(client, url)
        args = {"profile": "test"}
        listing = parse_listing(tool_text(await client.call_tool("list_credentials", args)))
        fills = {}
        for item_ref in refs:
            fill = {**args, "ref": item_ref, "field": "password", "selector": "#password"}
            fills[item_ref] = tool_text(await client.call_tool("fill_credential", fill))
    return set(listing.entries), fills


async def test_default_allowlist_is_the_agents_collection_and_folder(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    here = [uri(f"{flask_server}/login", MATCH_EXACT)]
    in_folder = _item(201, here, folder_id=FOLDER_AGENTS)
    foreign_collection = _item(202, here, collection_ids=(COLLECTION_PRIVATE,))
    foreign_folder = _item(203, here, folder_id=FOLDER_OTHER)
    # An organization item a member filed in their own Agents folder: a folder is a
    # per-user view, so only a collection grants an organization item.
    org_in_folder = _item(204, here, collection_ids=(COLLECTION_PRIVATE,), folder_id=FOLDER_AGENTS)
    vault = login_vault(
        flask_server, AGELY_SESSION, in_folder, foreign_collection, foreign_folder, org_in_folder
    )
    world.add_account("agely", vault)
    hidden = [ref("agely", make_id(n)) for n in (202, 203, 204)]

    listed, fills = await _listing_and_fills(
        world, monkeypatch, data_dir, f"{flask_server}/login", hidden
    )

    assert listed == {ref("agely", LOGIN_ID), ref("agely", make_id(201))}, listed
    assert fills == dict.fromkeys(hidden, UNKNOWN), fills
    assert not any(COLLECTION_AGENTS in v or FOLDER_AGENTS in v for v in world.env().values())
    commands = world.commands("agely")
    assert f"list items --collectionid {COLLECTION_PRIVATE}" not in commands, commands
    assert f"list items --folderid {FOLDER_OTHER}" not in commands, commands


async def test_one_custom_name_selects_both_collection_and_folder(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    """``CAMOUFOX_BITWARDEN_ALLOWLIST=Bots``: the Bots collection and folder, not Agents."""
    bots_collection, bots_folder = make_id(11), make_id(12)
    here = [uri(f"{flask_server}/login", MATCH_EXACT)]
    vault = login_vault(
        flask_server,
        AGELY_SESSION,
        _item(211, here, collection_ids=(bots_collection,)),
        _item(212, here, folder_id=bots_folder),
        _item(213, here, folder_id=FOLDER_AGENTS),
    )
    vault.collections.append(collection(bots_collection, "Bots"))
    vault.folders.append(folder(bots_folder, "Bots"))
    world.add_account("agely", vault)
    world.allowlist = "Bots"
    hidden = [ref("agely", LOGIN_ID), ref("agely", make_id(213))]

    listed, fills = await _listing_and_fills(
        world, monkeypatch, data_dir, f"{flask_server}/login", hidden
    )

    assert listed == {ref("agely", make_id(211)), ref("agely", make_id(212))}, listed
    assert fills == dict.fromkeys(hidden, UNKNOWN), fills
    commands = world.commands("agely")
    assert f"list items --collectionid {COLLECTION_AGENTS}" not in commands, commands
    assert f"list items --folderid {FOLDER_AGENTS}" not in commands, commands


async def test_uri_match_types_decide_what_a_page_sees(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    page = f"{flask_server}/login"
    port = flask_server.rsplit(":", 1)[1]
    other_port = str(int(port) + 1)
    agents = {"collection_ids": (COLLECTION_AGENTS,)}
    cases = {
        301: ([uri(f"{flask_server}/log", MATCH_STARTS_WITH)], True),
        302: ([uri(f"http://127.0.0.1:{port}/elsewhere", MATCH_HOST)], True),
        303: ([uri(f"http://127.0.0.1:{other_port}/login", MATCH_HOST)], False),
        304: ([uri(r"^http://127\.0\.0\.1:\d+/log", MATCH_REGEX)], True),
        305: ([uri(page, MATCH_NEVER)], False),
        306: ([uri(f"{flask_server}/elsewhere", None)], True),
        307: ([uri(f"{flask_server}/elsewhere", MATCH_DOMAIN)], True),
        308: ([uri(f"https://127.0.0.1:{port}/login", MATCH_EXACT)], False),
        309: ([uri(f"https://127.0.0.1:{port}/", None)], False),
        310: ([], False),
        311: ([uri(f"{flask_server}/login?next=1", MATCH_EXACT)], False),
    }
    items = [_item(n, uris, **agents) for n, (uris, _) in cases.items()]
    world.add_account("agely", login_vault(flask_server, AGELY_SESSION, *items))
    refused = [ref("agely", make_id(n)) for n, (_, matches) in cases.items() if not matches]

    listed, fills = await _listing_and_fills(world, monkeypatch, data_dir, page, refused)

    expected = {ref("agely", make_id(n)) for n, (_, matches) in cases.items() if matches}
    assert listed == expected | {ref("agely", LOGIN_ID)}, listed ^ expected
    assert fills == dict.fromkeys(refused, NO_MATCH), fills


async def test_vault_without_allowed_containers_lists_nothing(
    world: CredentialWorld, monkeypatch: pytest.MonkeyPatch, data_dir: Path, flask_server: str
) -> None:
    """No collection or folder carries the configured names: nothing is readable."""
    vault = VaultSpec(session=AGELY_SESSION, items=login_vault(flask_server, "x").items)
    world.add_account("agely", vault)

    listed, fills = await _listing_and_fills(
        world, monkeypatch, data_dir, f"{flask_server}/login", [ref("agely", LOGIN_ID)]
    )

    assert listed == set()
    assert fills == {ref("agely", LOGIN_ID): UNKNOWN}
    assert not [c for c in world.commands("agely") if c.startswith("list items")]
