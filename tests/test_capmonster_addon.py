"""The key-injection seam: the per-launch copy carries the key, the cache never does."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from camoufox_mcp.sessions.capmonster_addon import append_capmonster, prepare_capmonster_dir
from camoufox_mcp.sessions.init_options import SessionInitOptions
from tests.updater_harness import config_for

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

    from camoufox_mcp.config import ServerConfig

_VERSION = "1.4.6"


def _seed_cache(data_dir: Path) -> Path:
    """A warm, keyless cache so ``ensure_cache`` resolves it without any network."""
    base = data_dir / "addons" / "capmonster" / _VERSION
    base.mkdir(parents=True, exist_ok=True)
    (base / "manifest.json").write_text(json.dumps({"manifest_version": 2, "version": _VERSION}))
    (base / "defaultSettings.json").write_text(json.dumps({"clientKey": "", "captchaList": []}))
    (data_dir / "addons" / "capmonster" / "VERSION").write_text(_VERSION)
    return base


def _config(data_dir: Path, monkeypatch: pytest.MonkeyPatch, **env: str) -> ServerConfig:
    return config_for(data_dir, monkeypatch, CAMOUFOX_CAPMONSTER_KEY="my-secret", **env)


def _opts(config: ServerConfig, *, captcha_solver: bool | None = None) -> SessionInitOptions:
    return SessionInitOptions.resolve(config.session_defaults, captcha_solver=captcha_solver)


def test_the_copy_carries_the_key_and_the_cache_stays_keyless(
    data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(data_dir, monkeypatch)
    base = _seed_cache(data_dir)
    root = tmp_path / "addons-tmp"
    root.mkdir()

    path = prepare_capmonster_dir(config, tmp_root=root)

    assert path is not None
    copy_settings = json.loads((root / "capmonster" / "defaultSettings.json").read_text())
    assert copy_settings["clientKey"] == "my-secret"
    assert (root / "capmonster" / "manifest.json").is_file()
    # The shared cache the copy was taken from keeps no key.
    assert json.loads((base / "defaultSettings.json").read_text())["clientKey"] == ""


def test_a_resolve_failure_appends_nothing(
    data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(data_dir, monkeypatch)
    assert prepare_capmonster_dir(config, tmp_root=tmp_path, resolve=lambda _c: None) is None


async def test_append_adds_the_dir_when_enabled(
    data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(data_dir, monkeypatch)
    _seed_cache(data_dir)
    root = tmp_path / "addons-tmp"
    root.mkdir()
    dirs: list[str] = []

    returned = await append_capmonster(config, _opts(config), dirs, root)

    assert returned == root
    assert dirs == [str(root / "capmonster")]


async def test_append_creates_a_temp_root_when_none_exists(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(data_dir, monkeypatch)
    _seed_cache(data_dir)
    dirs: list[str] = []

    returned = await append_capmonster(config, _opts(config), dirs, None)

    assert returned is not None
    assert dirs and dirs[0].endswith("capmonster")


async def test_append_does_nothing_without_a_key(
    data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = config_for(data_dir, monkeypatch)
    dirs: list[str] = []
    returned = await append_capmonster(config, _opts(config), dirs, None)
    assert returned is None
    assert dirs == []


async def test_append_respects_the_per_profile_opt_out(
    data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(data_dir, monkeypatch)
    _seed_cache(data_dir)
    root = tmp_path / "addons-tmp"
    root.mkdir()
    dirs: list[str] = []

    returned = await append_capmonster(config, _opts(config, captcha_solver=False), dirs, root)

    assert returned == root
    assert dirs == []
