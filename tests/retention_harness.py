"""A ``SessionManager`` on a fake wall clock over profiles seeded straight onto disk.

Days of disuse are out of reach of a real-time test, so the manager gets a fake wall
clock and each test calls its public sweep. No browser is launched: the profiles are
directories as an earlier process would have left them, with or without the metadata
this server writes.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from camoufox_mcp.config import ServerConfig
from camoufox_mcp.sessions import SessionManager
from camoufox_mcp.sessions.retention_store import ProfileMeta, RetentionStore
from tests.fake_clocks import Clocks
from tests.helpers import isolate_camoufox_env

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

    from camoufox_mcp.sessions.profile_retention import ProfileDeletion


class SweepHarness:
    def __init__(self, config: ServerConfig, clock: Clocks | None = None) -> None:
        self.config = config
        self.clock = clock or Clocks()
        self.deleted: list[ProfileDeletion] = []
        self.store = RetentionStore(config.data_dir)
        self.manager = SessionManager(
            config, wall=lambda: self.clock.wall, on_deleted=self.deleted.append
        )

    def meta(self, retention_days: int | None = None) -> ProfileMeta:
        """Metadata as this harness's server would stamp it now."""
        return ProfileMeta(retention_days, self.clock.wall, self.config.profile_retention_days)

    def seed(self, profile: str, retention_days: int | None = None, *, stamp: bool = True) -> Path:
        """A profile directory as a previous process left it, with a file inside."""
        profile_dir = self.config.ensure_profile_dir(profile)
        (profile_dir / "cookies.sqlite").write_bytes(b"x" * 1024)
        if stamp:
            self.store.write(profile, self.meta(retention_days))
        return profile_dir

    async def sweep(self) -> list[str]:
        return [d.profile for d in await self.manager.sweep_profiles()]


def sweep_harness(
    monkeypatch: pytest.MonkeyPatch, data_dir: Path, clock: Clocks | None = None, **env: str
) -> SweepHarness:
    """A harness over ``data_dir`` with the ``CAMOUFOX_*`` overrides in ``env``.

    Pass another harness's ``clock`` to run 2 servers sharing 1 data dir on 1 time line.
    """
    isolate_camoufox_env(monkeypatch, data_dir, **env)
    return SweepHarness(ServerConfig.from_env(), clock)
