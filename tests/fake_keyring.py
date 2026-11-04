"""A keyring backend backed by one JSON file, so no test ever reaches the OS keyring.

The server loads it from ``CAMOUFOX_BITWARDEN_KEYRING="tests.fake_keyring.FileKeyring"``
and the file it reads is named by ``FAKE_KEYRING_FILE``. Test code may read the
environment; ``src/`` may not, which is why the path travels this way. A missing
variable raises instead of falling back anywhere: a fake that quietly picked a default
location is one refactor away from a real one.

Every write replaces the file atomically, so a daemon process and the test process
reading the same file never see half a document.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from keyring.backend import KeyringBackend
from keyring.errors import PasswordDeleteError

FAKE_KEYRING_ENV = "FAKE_KEYRING_FILE"


def keyring_path() -> Path:
    """The file this process's fake keyring reads, refusing to run without one."""
    raw = os.environ.get(FAKE_KEYRING_ENV)
    if not raw:
        msg = f"{FAKE_KEYRING_ENV} is unset: the fake keyring refuses to guess a file"
        raise RuntimeError(msg)
    return Path(raw)


def read_store(path: Path) -> dict[str, dict[str, str]]:
    """``{service: {username: value}}``, empty when the file does not exist yet."""
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8") or "{}")


def write_store(path: Path, store: dict[str, dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    staging = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    staging.write_text(json.dumps(store, indent=2), encoding="utf-8")
    staging.replace(path)


class FileKeyring(KeyringBackend):
    """``get_password``/``set_password``/``delete_password`` over :func:`keyring_path`."""

    priority = 1  # type: ignore[assignment]

    def get_password(self, service: str, username: str) -> str | None:
        return read_store(keyring_path()).get(service, {}).get(username)

    def set_password(self, service: str, username: str, password: str) -> None:
        path = keyring_path()
        store = read_store(path)
        store.setdefault(service, {})[username] = password
        write_store(path, store)

    def delete_password(self, service: str, username: str) -> None:
        path = keyring_path()
        store = read_store(path)
        entries = store.get(service, {})
        if username not in entries:
            msg = f"no fake keyring entry for {service}/{username}"
            raise PasswordDeleteError(msg)
        del entries[username]
        write_store(path, store)
