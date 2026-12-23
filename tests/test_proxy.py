"""``CAMOUFOX_PROXY``: the browser leaves through it, with the credentials it was given.

The proxy is ours (:mod:`tests.local_proxy`) and the page asked for exists nowhere else, so
a page that loads came through it. Real Camoufox and Flask, no network.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from fastmcp import Client

from tests.helpers import PROFILE, evaluate, server_for, telemetry_records, tool_text
from tests.local_proxy import SITE, local_proxy

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize(
    ("userinfo", "credentials"),
    [
        ("user:pass@", "user:pass"),
        # Percent-encoding is the only way a URL can carry these characters.
        ("user%40corp:p%40ss%3Aw%25rd@", "user@corp:p@ss:w%rd"),
        ("", None),
    ],
    ids=["plain", "percent-encoded", "no-credentials"],
)
async def test_the_browser_goes_through_the_proxy(
    monkeypatch: pytest.MonkeyPatch,
    data_dir: Path,
    tmp_path: Path,
    flask_server: str,
    userinfo: str,
    credentials: str | None,
) -> None:
    with local_proxy(credentials, tmp_path) as proxy:
        url = f"http://{userinfo}127.0.0.1:{proxy.server_address[1]}"
        # Trusted by the lookup of the exit address alone; the browser never sees it.
        monkeypatch.setenv("REQUESTS_CA_BUNDLE", str(tmp_path / "ca.pem"))
        async with Client(server_for(monkeypatch, data_dir, CAMOUFOX_PROXY=url)) as client:
            answer = tool_text(
                await client.call_tool("navigate", {"profile": PROFILE, "url": f"http://{SITE}/"})
            )
            assert answer.startswith("Navigated to: "), answer
            title = json.loads(await evaluate(client, PROFILE, "document.title"))

        assert "MCP Tool Test Pages" in title, answer
        assert "/" in proxy.served
        assert proxy.presented == ({credentials} if credentials else set())

    # The record of the start names the proxy, and neither its port nor its credentials.
    start = telemetry_records(data_dir / "logs" / "_server.jsonl")[0]
    assert (start["tool"], start["args"]["proxy"]) == ("server_start", "http://127.0.0.1")
    written = "".join(p.read_text(encoding="utf-8") for p in (data_dir / "logs").glob("*.jsonl"))
    for secret in (userinfo.rstrip("@"), credentials):
        assert not secret or secret not in written
