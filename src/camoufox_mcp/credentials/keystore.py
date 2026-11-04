"""Where an account's ``bw`` session key lives between unlock and expiry: the OS keyring.

``keyring`` is imported on first use only, so the base install, which lacks the
``bitwarden`` extra, never needs it. The backend is chosen per store and never installed
process-wide with ``keyring.set_keyring``.

The schema is ours: service :data:`KEYRING_SERVICE`, username the account name, value a
JSON object ``{"v": 2, "session": ..., "unlocked_at": <epoch seconds>, "appdata_dir":
<the bw data dir it was unlocked in>}``. An entry that is missing, unparsable, of another
version (version 1 had no data dir), without a numeric unlock time or without a data dir
reads as absent, i.e. locked: a session of unknown age or unknown vault is never used. An entry stored by hand
under another service (``secret-tool store service=bitwarden-cli account=<name>``) is
never looked up at all.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

from camoufox_mcp.credentials.errors import BitwardenUnavailableError
from camoufox_mcp.credentials.secret import Secret

if TYPE_CHECKING:
    from collections.abc import Callable

KEYRING_SERVICE = "mcp-camoufox-bitwarden"
_FORMAT_VERSION = 2
_INSTALL_HINT = "install mcp-camoufox[bitwarden]"


@dataclass(frozen=True)
class StoredKey:
    """A session key, the wall-clock time its vault was unlocked, and the bw data dir
    that vault lives in: a shell whose ``CAMOUFOX_BITWARDEN_DATA_ROOT`` differs from the
    server's unlocks another directory under the same account name."""

    session: Secret
    unlocked_at: float
    appdata_dir: str


class KeyStore(Protocol):
    """Persistence of one session key per account name."""

    def load(self, account: str) -> StoredKey | None: ...

    def save(self, account: str, key: StoredKey) -> None: ...

    def delete(self, account: str) -> None: ...


class KeyringStore:
    """A :class:`KeyStore` on the OS keyring, under :data:`KEYRING_SERVICE`.

    ``backend_name`` is a fully qualified backend class name; ``None`` takes the
    platform's default keyring. Every keyring failure surfaces as
    :class:`BitwardenUnavailableError` naming the exception type only.
    """

    def __init__(self, backend_name: str | None) -> None:
        self._backend_name = backend_name
        self._backend: Any = None

    def load(self, account: str) -> StoredKey | None:
        raw = self._call(lambda backend: backend.get_password(KEYRING_SERVICE, account))
        if raw is None:
            return None
        return _decode(raw)

    def save(self, account: str, key: StoredKey) -> None:
        value = json.dumps(
            {
                "v": _FORMAT_VERSION,
                "session": key.session.reveal(),
                "unlocked_at": key.unlocked_at,
                "appdata_dir": key.appdata_dir,
            }
        )
        self._call(lambda backend: backend.set_password(KEYRING_SERVICE, account, value))

    def delete(self, account: str) -> None:
        def remove(backend: Any) -> None:
            # Checked first rather than catching PasswordDeleteError, which some backends
            # also raise for real failures that must not pass as "already gone".
            if backend.get_password(KEYRING_SERVICE, account) is not None:
                backend.delete_password(KEYRING_SERVICE, account)

        self._call(remove)

    def _call[T](self, operation: Callable[[Any], T]) -> T:
        backend = self._load_backend()
        try:
            return operation(backend)
        except Exception as exc:
            raise BitwardenUnavailableError(f"keyring unavailable: {type(exc).__name__}") from None

    def _load_backend(self) -> Any:
        if self._backend is not None:
            return self._backend
        try:
            import keyring
            import keyring.core
        except ImportError:
            raise BitwardenUnavailableError(_INSTALL_HINT) from None
        try:
            if self._backend_name:
                backend = keyring.core.load_keyring(self._backend_name)
            else:
                backend = keyring.get_keyring()
        except Exception as exc:
            raise BitwardenUnavailableError(f"keyring unavailable: {type(exc).__name__}") from None
        self._backend = backend
        return backend


def _decode(raw: Any) -> StoredKey | None:
    if not isinstance(raw, str):
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get("v") != _FORMAT_VERSION:
        return None
    session = data.get("session")
    unlocked_at = data.get("unlocked_at")
    if not isinstance(session, str) or session == "":
        return None
    if isinstance(unlocked_at, bool) or not isinstance(unlocked_at, int | float):
        return None
    appdata_dir = data.get("appdata_dir")
    if not isinstance(appdata_dir, str) or appdata_dir == "":
        return None
    return StoredKey(
        session=Secret(session), unlocked_at=float(unlocked_at), appdata_dir=appdata_dir
    )
