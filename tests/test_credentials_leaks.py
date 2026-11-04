"""No value the vault holds ever leaves through a channel this server writes on its own.

Every credential path is exercised: 2 fills that type, a refusal, a fill into an element
that is not a text field, a ref whose ``bw`` call fails while printing the password to
its stderr, a listing, and a read-back of the password field. Then every tool result,
every file under the logs directory (telemetry and a server log installed the way
``server.py`` installs it), every captured log record and the process's own stdout and
stderr are searched for the passwords, the TOTP code and seed, the session key and the
master password.

A page that echoes what was typed into it, read back through ``get_html`` or
``evaluate``, is out of reach by design: nothing remembers a secret to redact it later
(``docs/credentials.md``, "Limits, stated").
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING

import pytest
from fastmcp import Client

from tests import server_login
from tests.credentials_harness import (
    MASTER_PASSWORD,
    SKIP_ON_WINDOWS,
    CredentialWorld,
    login_item,
    uri,
)
from tests.credentials_vaults import (
    AGELY_SESSION,
    COLLECTION_AGENTS,
    LOGIN_ID,
    LOGIN_PASSWORD,
    LOGIN_TOTP_CODE,
    LOGIN_TOTP_SEED,
    MATCH_EXACT,
    login_vault,
    ref,
)
from tests.fake_bw import LEAKY_ITEM_ID
from tests.helpers import goto_and_find, tool_text
from tests.waits import completed_entry, poll_tool_or_last

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

pytestmark = SKIP_ON_WINDOWS

LEAKY_PASSWORD = "Leaky-Pw-91xQzT"


@pytest.fixture
def server_log(data_dir: Path) -> Iterator[Path]:
    """A root FileHandler under ``logs/``, as ``server.py`` installs before building."""
    logs = data_dir / "logs"
    logs.mkdir(parents=True)
    path = logs / "server-test.log"
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    try:
        yield path
    finally:
        root.removeHandler(handler)
        handler.close()


@pytest.fixture
def world(tmp_path: Path, flask_server: str) -> CredentialWorld:
    world = CredentialWorld(tmp_path)
    leaky = login_item(
        LEAKY_ITEM_ID,
        "Leaky",
        username="leaky-user",
        password=LEAKY_PASSWORD,
        uris=[uri(f"{flask_server}/login", MATCH_EXACT)],
        collection_ids=(COLLECTION_AGENTS,),
    )
    world.add_account("agely", login_vault(flask_server, AGELY_SESSION, leaky))
    world.store_session("agely", unlocked_at=time.time())
    return world


async def _exercise(client: Client, results: dict[str, str]) -> None:
    """Every credential path, plus the one read-back that must stay elided."""

    async def call(label: str, tool: str, **args: object) -> None:
        results[label] = tool_text(await client.call_tool(tool, {"profile": "test", **args}))

    login = ref("agely", LOGIN_ID)
    await call(
        "fill password", "fill_credential", ref=login, field="password", selector="#password"
    )
    await call("fill totp", "fill_credential", ref=login, field="totp", selector="#otp")
    await call("checkbox", "fill_credential", ref=login, field="password", selector="#remember")
    await call("bad field", "fill_credential", ref=login, field="pin", selector="#otp")
    leaky = ref("agely", LEAKY_ITEM_ID)
    await call("leaky", "fill_credential", ref=leaky, field="password", selector="#password")
    await call("listing", "list_credentials")
    await call("value password", "get_element", prop="value", selector="#password")


def _post(listing: str) -> int | None:
    """The reqid of the answered ``POST /login``, or ``None`` while it is not there yet."""
    for line in listing.splitlines():
        if line.strip().split(" ")[1:2] == ["POST"] and completed_entry(line, "/login"):
            return int(line.strip()[1:].split("]", 1)[0])
    return None


async def _posted_login(client: Client) -> str:
    """The rendered sign-in POST, once it has an answer."""
    listing = await poll_tool_or_last(
        client,
        "list_network_requests",
        # Preserved too: whether the POST's own document has rotated it out is a race.
        {"profile": "test", "include_preserved": True},
        lambda text: _post(text) is not None,
    )
    reqid = _post(listing)
    assert reqid is not None, listing
    return tool_text(
        # Without the response body: the test site echoes the form back, as a careless
        # site would, and what a site writes into its own page is not ours to elide.
        await client.call_tool(
            "get_network_request", {"profile": "test", "reqid": reqid, "include_body": False}
        )
    )


async def test_no_vault_value_reaches_any_channel(
    world: CredentialWorld,
    monkeypatch: pytest.MonkeyPatch,
    data_dir: Path,
    flask_server: str,
    server_log: Path,
    caplog: pytest.LogCaptureFixture,
    capfd: pytest.CaptureFixture[str],
) -> None:
    caplog.set_level(logging.DEBUG)
    server_login.SUBMISSIONS.clear()
    results: dict[str, str] = {}
    async with Client(world.server(monkeypatch, data_dir)) as client:
        await goto_and_find(client, f"{flask_server}/login", "test", "Password")
        await _exercise(client, results)
        await client.call_tool("click", {"profile": "test", "selector": "#sign-in"})
        results["posted"] = await _posted_login(client)

    assert results["fill password"] == "ok" and results["fill totp"] == "ok", results
    assert results["checkbox"] == "refused: element <input> is not a text field", results
    assert results["leaky"] == "refused: account agely unavailable", results
    assert results["value password"].count("<redacted") == 1, results["value password"]
    # The whole body is withheld, the username field with it: no word list decides.
    posted = results["posted"]
    assert "(sent after fill_credential typed into this tab)" in posted, posted
    assert "email=" not in posted and "otp=" not in posted, posted

    secrets = (
        LOGIN_PASSWORD,
        LOGIN_TOTP_CODE,
        LOGIN_TOTP_SEED,
        AGELY_SESSION,
        MASTER_PASSWORD,
        LEAKY_PASSWORD,
    )
    captured = capfd.readouterr()
    channels = {f"result {label}": text for label, text in results.items()}
    channels |= {
        f"file {path.name}": path.read_text(encoding="utf-8", errors="replace")
        for path in (data_dir / "logs").rglob("*")
        if path.is_file()
    }
    channels["caplog"] = "\n".join(record.getMessage() for record in caplog.records)
    channels["stdout"] = captured.out
    channels["stderr"] = captured.err
    assert "file test.jsonl" in channels, sorted(channels)
    for channel, text in channels.items():
        for secret in secrets:
            assert secret not in text, f"{secret!r} leaked through {channel}"
