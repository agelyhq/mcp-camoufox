"""``CAMOUFOX_CAPMONSTER_KEY`` reaches ``ServerConfig`` and blank means unset."""

from __future__ import annotations

from typing import TYPE_CHECKING

from camoufox_mcp.config import ServerConfig

if TYPE_CHECKING:
    import pytest


def _bare(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CAMOUFOX_CAPMONSTER_KEY", raising=False)


def test_the_key_is_read_into_the_config(monkeypatch: pytest.MonkeyPatch) -> None:
    _bare(monkeypatch)
    monkeypatch.setenv("CAMOUFOX_CAPMONSTER_KEY", "cm-secret-key")
    assert ServerConfig.from_env().capmonster_key == "cm-secret-key"


def test_an_unset_key_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    _bare(monkeypatch)
    assert ServerConfig.from_env().capmonster_key is None


def test_a_blank_key_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    """A blank line copied out of .env.example disables the feature, never a server crash."""
    _bare(monkeypatch)
    monkeypatch.setenv("CAMOUFOX_CAPMONSTER_KEY", "")
    assert ServerConfig.from_env().capmonster_key is None
