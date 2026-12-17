"""The shared cache and its 24h throttle, fully offline via injected seams.

No AMO, no CapMonster, no network: ``query`` returns a canned ``(version, url)`` and
``download`` writes a fixture ``.xpi`` built in-test. The fixture carries the Turnstile
snippet so the patch step is exercised on real bytes.
"""

from __future__ import annotations

import io
import json
import zipfile
from typing import TYPE_CHECKING

import pytest

from camoufox_mcp.sessions.capmonster_cache import (
    cached_base_dir,
    cached_version,
    ensure_cache,
    refresh_cache,
)
from camoufox_mcp.sessions.capmonster_refresh import (
    STAMP_NAME,
    is_due,
    schedule_capmonster_refresh,
    write_stamp,
)
from camoufox_mcp.sessions.capmonster_settings import TURNSTILE_FILTER_SNIPPET
from tests.updater_harness import config_for

if TYPE_CHECKING:
    from pathlib import Path

    from camoufox_mcp.config import ServerConfig

_FILTER_LINE = f"const x=t instanceof Array?t{TURNSTILE_FILTER_SNIPPET}:t;"


def _xpi_bytes(*, client_key: str = "vendor-demo", with_snippet: bool = True) -> bytes:
    """An inert CapMonster-shaped bundle: manifest, settings and two patchable scripts."""
    script = _FILTER_LINE if with_snippet else "const x=t;"
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as xpi:
        xpi.writestr("manifest.json", json.dumps({"manifest_version": 2, "version": "x"}))
        xpi.writestr("defaultSettings.json", json.dumps({"clientKey": client_key}))
        xpi.writestr("content.js", script)
        xpi.writestr("background.js", script)
    return archive.getvalue()


def _xpi_with_raw_settings(raw_settings: bytes) -> bytes:
    """A bundle whose ``defaultSettings.json`` carries arbitrary (here, unparseable) bytes."""
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as xpi:
        xpi.writestr("manifest.json", json.dumps({"manifest_version": 2, "version": "x"}))
        xpi.writestr("defaultSettings.json", raw_settings)
        xpi.writestr("content.js", "const x=t;")
        xpi.writestr("background.js", "const x=t;")
    return archive.getvalue()


def _downloader(payload: bytes, calls: list[str]):
    def download(url: str, dest: Path) -> None:
        calls.append(url)
        dest.write_bytes(payload)

    return download


def _query(version: str, url: str = "http://amo.test/cm.xpi"):
    def query(_endpoint: str) -> tuple[str, str]:
        return version, url

    return query


def _config(data_dir: Path, monkeypatch: pytest.MonkeyPatch, **env: str) -> ServerConfig:
    return config_for(data_dir, monkeypatch, CAMOUFOX_CAPMONSTER_KEY="k", **env)


def test_a_cold_cache_downloads_extracts_and_marks_the_version(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(data_dir, monkeypatch)
    calls: list[str] = []
    changed = refresh_cache(
        config, query=_query("1.4.6"), download=_downloader(_xpi_bytes(), calls)
    )
    assert changed is True
    assert calls == ["http://amo.test/cm.xpi"]
    assert cached_version(config) == "1.4.6"
    base = cached_base_dir(config)
    assert base is not None and (base / "manifest.json").is_file()


def test_the_turnstile_filter_is_patched_in_the_cache(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(data_dir, monkeypatch)
    refresh_cache(config, query=_query("1.4.6"), download=_downloader(_xpi_bytes(), []))
    base = cached_base_dir(config)
    assert base is not None
    for name in ("content.js", "background.js"):
        assert TURNSTILE_FILTER_SNIPPET not in (base / name).read_text()


def test_the_cache_is_keyless(data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The vendor demo key is blanked: no key, ours or theirs, sits in the shared cache."""
    config = _config(data_dir, monkeypatch)
    refresh_cache(
        config, query=_query("1.4.6"), download=_downloader(_xpi_bytes(client_key="demo"), [])
    )
    base = cached_base_dir(config)
    assert base is not None
    assert json.loads((base / "defaultSettings.json").read_text())["clientKey"] == ""


def test_unparseable_settings_refuses_the_cache(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A settings file that does not parse might still hold the demo key, so the install
    is refused rather than promoted keyed: ``refresh_cache`` raises and nothing is cached,
    and the launch-critical ``ensure_cache`` swallows it to ``None`` (fail-open)."""
    config = _config(data_dir, monkeypatch)
    payload = _xpi_with_raw_settings(b"{not json")
    with pytest.raises(ValueError, match="does not parse"):
        refresh_cache(config, query=_query("1.4.6"), download=_downloader(payload, []))
    assert cached_base_dir(config) is None
    assert ensure_cache(config, query=_query("1.4.6"), download=_downloader(payload, [])) is None


def test_a_missing_snippet_warns_and_does_not_raise(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(data_dir, monkeypatch)
    changed = refresh_cache(
        config,
        query=_query("1.4.6"),
        download=_downloader(_xpi_bytes(with_snippet=False), []),
    )
    assert changed is True
    assert cached_base_dir(config) is not None


def test_the_same_version_is_not_re_downloaded(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(data_dir, monkeypatch)
    calls: list[str] = []
    download = _downloader(_xpi_bytes(), calls)
    refresh_cache(config, query=_query("1.4.6"), download=download)
    second = refresh_cache(config, query=_query("1.4.6"), download=download)
    assert second is False
    assert len(calls) == 1


def test_a_newer_version_swaps_the_cache(data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = _config(data_dir, monkeypatch)
    calls: list[str] = []
    download = _downloader(_xpi_bytes(), calls)
    refresh_cache(config, query=_query("1.4.6"), download=download)
    changed = refresh_cache(
        config, query=_query("1.5.0", "http://amo.test/new.xpi"), download=download
    )
    assert changed is True
    assert cached_version(config) == "1.5.0"
    assert len(calls) == 2


def test_ensure_cache_does_no_network_when_cached(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(data_dir, monkeypatch)
    refresh_cache(config, query=_query("1.4.6"), download=_downloader(_xpi_bytes(), []))

    def forbidden_query(_endpoint: str) -> tuple[str, str]:
        raise AssertionError("ensure_cache hit the network on a warm cache")

    def forbidden_download(_url: str, _dest: Path) -> None:
        raise AssertionError("ensure_cache downloaded on a warm cache")

    base = ensure_cache(config, query=forbidden_query, download=forbidden_download)
    assert base is not None and (base / "manifest.json").is_file()


def test_ensure_cache_fetches_once_on_a_cold_cache(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(data_dir, monkeypatch)
    calls: list[str] = []
    base = ensure_cache(config, query=_query("1.4.6"), download=_downloader(_xpi_bytes(), calls))
    assert base is not None
    assert len(calls) == 1


def test_ensure_cache_returns_none_when_the_fetch_fails(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(data_dir, monkeypatch)

    def failing_query(_endpoint: str) -> tuple[str, str]:
        raise OSError("AMO unreachable")

    assert ensure_cache(config, query=failing_query, download=_downloader(b"", [])) is None


def test_the_stamp_governs_whether_a_checkis_due(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(data_dir, monkeypatch)
    assert is_due(config) is True
    write_stamp(config)
    assert is_due(config) is False


def test_schedule_is_none_without_a_key(data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = config_for(data_dir, monkeypatch)
    assert config.capmonster_key is None
    assert schedule_capmonster_refresh(config) is None


def test_schedule_is_none_when_not_due(data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = _config(data_dir, monkeypatch)
    write_stamp(config)
    assert schedule_capmonster_refresh(config) is None


async def test_a_due_check_runs_and_writes_the_stamp(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(data_dir, monkeypatch)
    task = schedule_capmonster_refresh(
        config, query=_query("1.4.6"), download=_downloader(_xpi_bytes(), [])
    )
    assert task is not None
    await task
    assert cached_version(config) == "1.4.6"
    assert (data_dir / STAMP_NAME).is_file()


async def test_a_failed_check_leaves_the_next_one_due(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(data_dir, monkeypatch)

    def failing_query(_endpoint: str) -> tuple[str, str]:
        raise OSError("AMO down")

    task = schedule_capmonster_refresh(config, query=failing_query, download=_downloader(b"", []))
    assert task is not None
    await task
    assert not (data_dir / STAMP_NAME).is_file()
    assert is_due(config) is True


def test_write_stamp_is_an_empty_touch(data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The stamp carries no content: its mtime is the whole state ``is_due`` reads, so a
    written timestamp would be dead, misleading bytes."""
    config = _config(data_dir, monkeypatch)
    write_stamp(config)
    stamp = data_dir / STAMP_NAME
    assert stamp.is_file()
    assert stamp.read_text(encoding="utf-8") == ""
