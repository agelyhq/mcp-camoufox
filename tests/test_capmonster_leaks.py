"""The client key must never be rendered: it is config, logged only as a bool."""

from __future__ import annotations

from typing import TYPE_CHECKING

from camoufox_mcp.bootstrap import _log_server_start
from camoufox_mcp.telemetry import TelemetryLogger
from tests.helpers import telemetry_records
from tests.updater_harness import config_for

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

_KEY = "cm-super-secret-key-value"


def test_the_server_start_record_flags_captcha_but_never_the_key(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = config_for(data_dir, monkeypatch, CAMOUFOX_CAPMONSTER_KEY=_KEY)
    config.ensure_private_dirs()
    telemetry = TelemetryLogger(config.logs_dir)

    _log_server_start(config, telemetry)

    log_file = config.logs_dir / "_server.jsonl"
    record = telemetry_records(log_file)[-1]
    assert record["args"]["captcha"] is True
    assert _KEY not in log_file.read_text(encoding="utf-8")


def test_an_unconfigured_start_records_no_captcha_flag(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = config_for(data_dir, monkeypatch)
    config.ensure_private_dirs()
    telemetry = TelemetryLogger(config.logs_dir)

    _log_server_start(config, telemetry)

    record = telemetry_records(config.logs_dir / "_server.jsonl")[-1]
    assert "captcha" not in record["args"]
