"""The profile cleanup deletes what is due and never anything else.

A deletion takes a profile's logins with it and cannot be undone. Every scenario starts a
real server process, whose first act is a sweep of the data dir, over directories a wrong
sweep would delete. A control that is due, and sorts last, goes in each: it proves the
sweep ran and had reviewed all the others.
"""

from __future__ import annotations

import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from camoufox_mcp.sessions.profile_trash import TRASH_DIR_NAME
from tests.helpers import evaluate, isolate_camoufox_env, tool_text
from tests.profile_disk import (
    age_log,
    deleted_profiles,
    intact,
    make_dir,
    make_due,
    meta_file,
    swept_past,
    write_meta,
)
from tests.stdio_server import stdio_client

if TYPE_CHECKING:
    from pathlib import Path

    from fastmcp import Client

CONTROL = "zz-control"
SESSION_ID_JS = "document.getElementById('session-id').textContent"

# Holds a profile's lock as any process of ours would, with no server and no browser.
_LOCK_HOLDER = """
import sys
from filelock import FileLock
lock = FileLock(sys.argv[1])  # named: a lock nothing refers to is released at once
lock.acquire(timeout=0)
print("held", flush=True)
sys.stdin.read()
"""


@pytest.fixture(autouse=True)
def _isolated(monkeypatch: pytest.MonkeyPatch, data_dir: Path) -> None:
    isolate_camoufox_env(monkeypatch, data_dir)


async def _signed_in(client: Client, url: str, profile: str, **options: object) -> str:
    """Open the page that mints a persistent cookie; the cookie's value."""
    opened = await client.call_tool("navigate", {"profile": profile, "url": url, **options})
    assert tool_text(opened).startswith("Navigated to: Profile Test"), tool_text(opened)
    return await evaluate(client, profile, SESSION_ID_JS)


async def test_a_profile_open_in_another_process_is_never_deleted(
    data_dir: Path, flask_server: str
) -> None:
    """Due by its retention and by its age, but another server's browser runs in it."""
    url = f"{flask_server}/profile"
    profiles = data_dir / "profiles"
    async with stdio_client() as owner:
        zero = await _signed_in(owner, url, "open-zero", retention_days=0)
        expired = await _signed_in(owner, url, "open-expired")
        for name, retention in (("open-zero", 0), ("open-expired", None)):
            write_meta(data_dir, name, retention_days=retention, unused_days=10)
            age_log(data_dir, name, 10)
        control = make_due(data_dir, CONTROL)

        async with stdio_client():
            await swept_past(data_dir, CONTROL)

        assert not control.exists()
        assert deleted_profiles(data_dir) == [CONTROL]
        assert (profiles / "open-zero").is_dir() and (profiles / "open-expired").is_dir()

        # Still whole for its owner: closed, then opened again, it is signed in as before.
        closed = tool_text(await owner.call_tool("close_session", {"profile": "open-expired"}))
        assert "preserved on disk" in closed, closed
        assert await _signed_in(owner, url, "open-expired") == expired
        assert await _signed_in(owner, url, "open-zero") == zero

        # Once closed it is due like any other, and its owner deletes it.
        closed = tool_text(await owner.call_tool("close_session", {"profile": "open-zero"}))
        assert "profile data deleted: retention 0" in closed, closed
    assert not (profiles / "open-zero").exists()


async def test_a_profile_locked_by_another_process_is_kept_until_the_lock_goes(
    data_dir: Path,
) -> None:
    """The lock alone protects it, whoever holds it; without it the same profile goes."""
    locked = make_due(data_dir, "locked")
    aged = make_due(data_dir, "locked-aged", retention_days=None)
    make_due(data_dir, CONTROL)
    holders = [_hold_lock(data_dir, name) for name in ("locked", "locked-aged")]
    try:
        async with stdio_client():
            await swept_past(data_dir, CONTROL)
        assert intact(locked) and intact(aged)
        assert deleted_profiles(data_dir) == [CONTROL]
    finally:
        for holder in holders:
            holder.kill()
            holder.communicate()

    async with stdio_client():
        await swept_past(data_dir, "locked-aged")
    assert not locked.exists() and not aged.exists()
    assert deleted_profiles(data_dir) == [CONTROL, "locked", "locked-aged"]


def _hold_lock(data_dir: Path, profile: str) -> subprocess.Popen[str]:
    holder = subprocess.Popen(
        [sys.executable, "-c", _LOCK_HOLDER, str(data_dir / "profiles" / f"{profile}.lock")],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert holder.stdout is not None
    assert holder.stdout.readline().strip() == "held"
    return holder


async def test_nothing_but_a_valid_profile_is_ever_deleted(data_dir: Path, tmp_path: Path) -> None:
    """Every entry here has metadata making it due at once, and none is a profile.

    Names no profile can take, a plain file, a link to a directory outside; and the
    outside is reached by no other way: not through a link inside a deleted profile, not
    through one left in the trash, not through metadata whose name climbs out.
    """
    profiles = data_dir / "profiles"
    outside = make_dir(tmp_path / "outside")
    invalid = ["_server", ".hidden", "with space", "x" * 65, "-dash", "quote'", "é"]
    kept = [make_dir(profiles / name) for name in invalid]
    plain_file = profiles / "plain-file"
    plain_file.write_text("mine", encoding="utf-8")
    link = profiles / "link"
    link.symlink_to(outside, target_is_directory=True)
    for name in (*invalid, "plain-file", "link", "."):
        write_meta(data_dir, name, retention_days=0, unused_days=10)

    control = make_due(data_dir, CONTROL)
    (control / "link").symlink_to(outside, target_is_directory=True)
    trash = profiles / TRASH_DIR_NAME
    trash.mkdir()
    (trash / "leftover").symlink_to(outside, target_is_directory=True)
    neighbour = make_dir(data_dir / "addons" / "neighbour")

    async with stdio_client() as client:
        await swept_past(data_dir, CONTROL)
        # A tool cannot name a way out either.
        for name in ("..", "../../outside", str(outside)):
            closed = tool_text(await client.call_tool("close_session", {"profile": name}))
            assert "deleted" not in closed, closed

    assert deleted_profiles(data_dir) == [CONTROL]
    assert not control.exists()
    assert [path.name for path in kept if not intact(path)] == []
    assert plain_file.read_text(encoding="utf-8") == "mine"
    assert link.is_symlink()
    assert intact(outside) and intact(neighbour)


async def test_a_profile_is_kept_whenever_its_last_use_or_its_choice_is_in_doubt(
    data_dir: Path,
) -> None:
    """Doubt keeps: no metadata, unreadable metadata, a fresher log, a longer default."""
    profiles = data_dir / "profiles"
    unreadable = {
        "bad-empty": "",
        "bad-truncated": '{"retention_days": 0, "last',
        "bad-values": '{"retention_days": -2, "default_days": 0, "last_used": 1}',
        "bad-bool": '{"retention_days": false, "default_days": 0, "last_used": 1}',
        "bad-date": '{"retention_days": 0, "default_days": 0, "last_used": "yesterday"}',
        "bad-shape": "[0]",
    }
    for name, text in unreadable.items():
        make_dir(profiles / name)
        path = meta_file(data_dir, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    make_dir(profiles / "never-stamped")
    make_dir(profiles / "chose-forever")
    write_meta(data_dir, "chose-forever", retention_days=-1, unused_days=400)
    make_dir(profiles / "chose-30-days")
    write_meta(data_dir, "chose-30-days", retention_days=30, unused_days=29)
    make_dir(profiles / "longer-default")
    write_meta(data_dir, "longer-default", unused_days=10, default_days=30)
    make_dir(profiles / "used-yesterday")
    write_meta(data_dir, "used-yesterday", unused_days=1)
    make_dir(profiles / "logged-yesterday")
    write_meta(data_dir, "logged-yesterday", unused_days=10)
    age_log(data_dir, "logged-yesterday", 1)
    make_due(data_dir, "yy-expired", retention_days=None)
    make_due(data_dir, CONTROL)

    async with stdio_client():
        await swept_past(data_dir, CONTROL)

    assert deleted_profiles(data_dir) == ["yy-expired", CONTROL]
    left = sorted(p.name for p in profiles.iterdir() if intact(p))
    assert left == sorted(
        [
            *unreadable,
            "never-stamped",
            "chose-forever",
            "chose-30-days",
            "longer-default",
            "used-yesterday",
            "logged-yesterday",
        ]
    )
    for name, text in unreadable.items():
        assert meta_file(data_dir, name).read_text(encoding="utf-8") == text, name
    assert meta_file(data_dir, "never-stamped").is_file(), "its retention counts from now"
