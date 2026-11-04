"""A sealed Bitwarden world for the credential tests: fake ``bw``, fake keyring, env.

Everything lives under one directory inside ``tmp_path``. The safety rule this module
enforces before any server or CLI is built: ``bw`` on ``PATH`` resolves to the fake
wrapper, the data root (every account's ``BITWARDENCLI_APPDATA_DIR`` parent) is inside
the world, and the keyring backend is :class:`tests.fake_keyring.FileKeyring`. The
user's own vaults are unlocked on this machine, and a stray ``bw lock`` on one of them
is destructive.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from tests.fake_keyring import FAKE_KEYRING_ENV, read_store, write_store
from tests.helpers import isolate_camoufox_env, server_for

if TYPE_CHECKING:
    from collections.abc import Callable

    from fastmcp import FastMCP

    from camoufox_mcp.config_bitwarden import BitwardenConfig
    from camoufox_mcp.credentials.vault import CredentialVault

REPO_ROOT = Path(__file__).resolve().parent.parent
FAKE_BW_SCRIPT = REPO_ROOT / "tests" / "fake_bw.py"
KEYRING_BACKEND = "tests.fake_keyring.FileKeyring"
KEYRING_SERVICE = "mcp-camoufox-bitwarden"
ACCOUNTS_ENV = "CAMOUFOX_BITWARDEN_ACCOUNTS"
DATA_ROOT_ENV = "CAMOUFOX_BITWARDEN_DATA_ROOT"
EXPIRY_ENV = "CAMOUFOX_BITWARDEN_EXPIRY_HOURS"
ALLOWLIST_ENV = "CAMOUFOX_BITWARDEN_ALLOWLIST"
KEYRING_ENV = "CAMOUFOX_BITWARDEN_KEYRING"

# The fake is reached through a #!/bin/sh wrapper.
SKIP_ON_WINDOWS = pytest.mark.skipif(
    sys.platform == "win32", reason="the fake bw is a POSIX shell wrapper"
)

ORG_ID = "0a0a0a0a-0000-4000-8000-00000000000a"
MASTER_PASSWORD = "correct-horse-master-9f3"


def make_id(n: int) -> str:
    """A deterministic 36-char UUID-shaped id, distinct per ``n``."""
    return f"{n:08x}-0000-4000-8000-{n:012x}"


def uri(value: str, match: int | None = None) -> dict:
    """One login URI with its Bitwarden match type (None: the vault default)."""
    return {"uri": value, "match": match}


def login_item(
    item_id: str,
    name: str,
    *,
    username: str | None,
    password: str | None,
    uris: list[dict],
    totp: str | None = None,
    collection_ids: tuple[str, ...] = (),
    folder_id: str | None = None,
) -> dict:
    """A login item as ``bw get item`` prints it (type 1)."""
    return {
        "object": "item",
        "id": item_id,
        "organizationId": ORG_ID if collection_ids else None,
        "folderId": folder_id,
        "type": 1,
        "name": name,
        "collectionIds": list(collection_ids),
        "login": {"username": username, "password": password, "totp": totp, "uris": uris},
    }


@dataclass
class VaultSpec:
    """What one account's fake vault serves."""

    session: str
    collections: list[dict] = field(default_factory=list)
    folders: list[dict] = field(default_factory=list)
    items: list[dict] = field(default_factory=list)
    totp: dict[str, str] = field(default_factory=dict)
    status: str = "unlocked"
    master_password: str = MASTER_PASSWORD

    def document(self) -> dict:
        return {
            "session": self.session,
            "master_password": self.master_password,
            "status": self.status,
            "revoked": False,
            "collections": self.collections,
            "folders": self.folders,
            "items": self.items,
            "totp": self.totp,
        }


def collection(collection_id: str, name: str) -> dict:
    return {"object": "collection", "id": collection_id, "name": name, "organizationId": ORG_ID}


def folder(folder_id: str, name: str) -> dict:
    return {"object": "folder", "id": folder_id, "name": name}


class CredentialWorld:
    """The fake ``bw``, the keyring file and the accounts of one test.

    ``allowlist`` set to a name exports ``CAMOUFOX_BITWARDEN_ALLOWLIST``; ``None`` leaves
    the server's default. Accounts are listed in the order they were added.
    """

    def __init__(self, tmp_path: Path) -> None:
        self.root = (tmp_path / "bitwarden").resolve()
        self.bin_dir = self.root / "bin"
        self.bin_dir.mkdir(parents=True)
        self.bw = self.bin_dir / "bw"
        self.bw.write_text(
            f'#!/bin/sh\nexec "{sys.executable}" "{FAKE_BW_SCRIPT}" "$@"\n', encoding="utf-8"
        )
        self.bw.chmod(self.bw.stat().st_mode | stat.S_IXUSR)
        self.keyring_file = self.root / "keyring.json"
        self.data_root = self.root / "appdata"
        self.allowlist: str | None = None
        self._accounts: dict[str, float | None] = {}

    # -- accounts and vaults -------------------------------------------------------

    def add_account(
        self,
        name: str,
        vault: VaultSpec,
        expiry_hours: float | None = None,
        *,
        listed: bool = True,
    ) -> Path:
        """Create ``name``'s data dir and vault; ``listed`` puts it in the accounts list."""
        appdata = self.data_root / name
        appdata.mkdir(parents=True)
        (appdata / "fake_vault.json").write_text(
            json.dumps(vault.document(), indent=2), encoding="utf-8"
        )
        if listed:
            self._accounts[name] = expiry_hours
        return appdata

    def appdata(self, name: str) -> Path:
        return self.data_root / name

    def vault(self, name: str) -> dict:
        return json.loads((self.appdata(name) / "fake_vault.json").read_text(encoding="utf-8"))

    def calls(self, name: str) -> list[dict]:
        """Every ``bw`` invocation this account's directory saw, oldest first."""
        log = self.appdata(name) / "calls.jsonl"
        if not log.exists():
            return []
        lines = log.read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines if line.strip()]

    def commands(self, name: str) -> list[str]:
        """Each call's argv without ``--nointeraction``, as one string."""
        return [
            " ".join(arg for arg in call["argv"] if arg != "--nointeraction")
            for call in self.calls(name)
        ]

    # -- keyring -------------------------------------------------------------------

    def store_raw(self, name: str, value: str, service: str = KEYRING_SERVICE) -> None:
        """Put any string in the fake keyring, as a hand-made or older entry would be."""
        store = read_store(self.keyring_file)
        store.setdefault(service, {})[name] = value
        write_store(self.keyring_file, store)

    def store_session(self, name: str, unlocked_at: float, session: str | None = None) -> None:
        """Put an unlocked session in the fake keyring, the vault's own unless given."""
        value = self.key_entry(name, unlocked_at, session or self.vault(name)["session"])
        self.store_raw(name, json.dumps(value))

    def key_entry(self, name: str, unlocked_at: float, session: str) -> dict:
        """The keyring value ``bitwarden unlock`` writes for ``name`` in this world."""
        return {
            "v": 2,
            "session": session,
            "unlocked_at": unlocked_at,
            "appdata_dir": str(self.appdata(name)),
        }

    def edit_vault(self, name: str, **changes: object) -> None:
        """Rewrite keys of ``name``'s fake vault document."""
        path = self.appdata(name) / "fake_vault.json"
        document = json.loads(path.read_text(encoding="utf-8"))
        document.update(changes)
        path.write_text(json.dumps(document, indent=2), encoding="utf-8")

    def keyring_entry(self, name: str) -> dict | None:
        raw = self.keyring_raw(name)
        return None if raw is None else json.loads(raw)

    def keyring_raw(self, name: str, service: str = KEYRING_SERVICE) -> str | None:
        return read_store(self.keyring_file).get(service, {}).get(name)

    # -- environment ---------------------------------------------------------------

    def env(self) -> dict[str, str]:
        """The variables that switch credentials on, for ``server_for`` overrides."""
        env = {
            ACCOUNTS_ENV: ",".join(self._accounts),
            DATA_ROOT_ENV: str(self.data_root),
            KEYRING_ENV: KEYRING_BACKEND,
        }
        expiry = [f"{n}={h}" for n, h in self._accounts.items() if h is not None]
        if expiry:
            env[EXPIRY_ENV] = ",".join(expiry)
        if self.allowlist is not None:
            env[ALLOWLIST_ENV] = self.allowlist
        return env

    def apply(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Export the world (accounts, keyring, PATH, PYTHONPATH), then prove it is sealed."""
        for key in (EXPIRY_ENV, ALLOWLIST_ENV):
            monkeypatch.delenv(key, raising=False)
        for key, value in self.env().items():
            monkeypatch.setenv(key, value)
        monkeypatch.setenv(FAKE_KEYRING_ENV, str(self.keyring_file))
        path = os.environ.get("PATH", "")
        if not path.startswith(f"{self.bin_dir}{os.pathsep}"):
            monkeypatch.setenv("PATH", f"{self.bin_dir}{os.pathsep}{path}")
        # A daemon or CLI child must import tests.fake_keyring too.
        python_path = os.environ.get("PYTHONPATH")
        monkeypatch.setenv(
            "PYTHONPATH", str(REPO_ROOT) + (os.pathsep + python_path if python_path else "")
        )
        self.assert_sealed()

    def assert_sealed(self) -> None:
        """Refuse to go on unless nothing can reach a real ``bw``, vault or keyring."""
        assert os.environ.get(KEYRING_ENV) == KEYRING_BACKEND, "fake keyring not selected"
        keyring_file = Path(os.environ.get(FAKE_KEYRING_ENV, ""))
        assert keyring_file.is_relative_to(self.root), "fake keyring file outside the world"
        resolved = shutil.which("bw", path=os.environ.get("PATH"))
        assert resolved == str(self.bw), f"bw on PATH is {resolved}, not the fake"
        data_root = Path(os.environ.get(DATA_ROOT_ENV, ""))
        assert data_root == self.data_root and data_root.is_relative_to(self.root), data_root
        assert "bitwarden-cli" not in data_root.parts, data_root

    def server(self, monkeypatch: pytest.MonkeyPatch, data_dir: Path) -> FastMCP:
        """A credentials-enabled in-process server, built only once the world is sealed."""
        self.apply(monkeypatch)
        mcp = server_for(monkeypatch, data_dir, **self.env())
        self.assert_sealed()
        return mcp

    def server_with_vault(
        self,
        monkeypatch: pytest.MonkeyPatch,
        data_dir: Path,
        make_vault: Callable[[BitwardenConfig], CredentialVault],
    ) -> FastMCP:
        """A sealed server whose vault ``make_vault`` composes (its clocks, its intervals).

        The composition root's public seam: ``build_server`` takes the deps, and the
        vault is built from the same config the server reads.
        """
        import dataclasses

        from camoufox_mcp.bootstrap import build_deps, build_server
        from camoufox_mcp.config import ServerConfig

        self.apply(monkeypatch)
        isolate_camoufox_env(monkeypatch, data_dir, **self.env())
        self.assert_sealed()
        config = ServerConfig.from_env()
        assert config.bitwarden is not None
        deps = dataclasses.replace(build_deps(config), credentials=make_vault(config.bitwarden))
        return build_server(config, deps)
