"""Parse the opt-in Bitwarden credential variables (``CAMOUFOX_BITWARDEN_*``).

Pure: the environment arrives as a ``Mapping``, so ``config.py`` stays the only reader of
``os.environ``. The feature is on only when ``CAMOUFOX_BITWARDEN_ACCOUNTS`` names at
least one account; every other variable is read only then::

    CAMOUFOX_BITWARDEN_ACCOUNTS=agely,perso
    CAMOUFOX_BITWARDEN_DATA_ROOT=~/.config/bitwarden-cli   # account dir = <root>/<name>
    CAMOUFOX_BITWARDEN_EXPIRY_HOURS=perso=4                 # default 12 for every account
    CAMOUFOX_BITWARDEN_ALLOWLIST=Agents                     # collection and folder name
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

ACCOUNTS_ENV = "CAMOUFOX_BITWARDEN_ACCOUNTS"
DATA_ROOT_ENV = "CAMOUFOX_BITWARDEN_DATA_ROOT"
EXPIRY_ENV = "CAMOUFOX_BITWARDEN_EXPIRY_HOURS"
ALLOWLIST_ENV = "CAMOUFOX_BITWARDEN_ALLOWLIST"
KEYRING_ENV = "CAMOUFOX_BITWARDEN_KEYRING"
BW_COMMAND = "bw"
DEFAULT_DATA_ROOT = "~/.config/bitwarden-cli"
DEFAULT_ALLOWLIST_NAME = "Agents"
DEFAULT_EXPIRY_HOURS = 12.0
ACCOUNT_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")

_SECONDS_PER_HOUR = 3600.0
# Variables the bw CLI reads: stripped from the inherited environment so only what this
# server sets per account (appdata dir, session) can steer a bw invocation.
_BW_ENV_PREFIXES = ("BW_", "BITWARDENCLI_")


@dataclass(frozen=True)
class AccountConfig:
    """One Bitwarden account: its own bw data directory and session lifetime."""

    name: str
    appdata_dir: Path
    expiry_seconds: float


@dataclass(frozen=True)
class BitwardenConfig:
    """Immutable Bitwarden feature configuration, built by :func:`load_bitwarden_config`."""

    bw_path: str | None
    allowlist_name: str
    data_root: Path
    accounts: tuple[AccountConfig, ...]
    expiry_overrides: tuple[tuple[str, float], ...]
    keyring_backend: str | None
    base_env: tuple[tuple[str, str], ...]
    digest: str

    def account(self, name: str) -> AccountConfig | None:
        """The configured account named ``name``, or ``None`` when it is not listed."""
        for account in self.accounts:
            if account.name == name:
                return account
        return None

    def account_named(self, name: str) -> AccountConfig:
        """The account ``name`` whether listed or not, for the unlock CLI.

        Raises ``ValueError`` for a name outside :data:`ACCOUNT_NAME`.
        """
        configured = self.account(name)
        if configured is not None:
            return configured
        _check_name(name, "account")
        return _account(name, self.data_root, dict(self.expiry_overrides))

    def bw_env(
        self,
        account: AccountConfig,
        session: str | None,
        extra: Mapping[str, str] | None = None,
    ) -> dict[str, str]:
        """The environment of one bw invocation for ``account``.

        ``BITWARDENCLI_APPDATA_DIR`` is always set, so bw never falls back to its shared
        default data directory; ``BW_SESSION`` only when a session key is given.
        """
        env = dict(self.base_env)
        env["BITWARDENCLI_APPDATA_DIR"] = str(account.appdata_dir)
        if session is not None:
            env["BW_SESSION"] = session
        if extra:
            env.update(extra)
        return env


def load_bitwarden_config(
    environ: Mapping[str, str], *, require_accounts: bool = True
) -> BitwardenConfig | None:
    """Parse the Bitwarden variables of ``environ``.

    Returns ``None`` when ``CAMOUFOX_BITWARDEN_ACCOUNTS`` is unset or blank and
    ``require_accounts`` holds (the server: the feature is off, nothing else is read).
    With ``require_accounts=False`` (the unlock CLI) a config with no listed account is
    returned. Every defect raises ``ValueError`` naming the variable.
    """
    names = _parse_accounts(environ.get(ACCOUNTS_ENV))
    if not names and require_accounts:
        return None
    data_root = _parse_data_root(environ.get(DATA_ROOT_ENV), environ)
    overrides = _parse_expiry(environ.get(EXPIRY_ENV), names)
    allowlist = (environ.get(ALLOWLIST_ENV) or "").strip() or DEFAULT_ALLOWLIST_NAME
    keyring_raw = (environ.get(KEYRING_ENV) or "").strip()
    keyring_backend = keyring_raw or None
    accounts = tuple(_account(name, data_root, overrides) for name in names)
    bw_path = shutil.which(BW_COMMAND, path=environ.get("PATH"))
    return BitwardenConfig(
        bw_path=bw_path,
        allowlist_name=allowlist,
        data_root=data_root,
        accounts=accounts,
        expiry_overrides=tuple(sorted(overrides.items())),
        keyring_backend=keyring_backend,
        base_env=tuple(
            (key, value)
            for key, value in environ.items()
            if not key.upper().startswith(_BW_ENV_PREFIXES)
        ),
        digest=_digest(accounts, allowlist, bw_path, keyring_backend),
    )


def _account(name: str, data_root: Path, overrides: Mapping[str, float]) -> AccountConfig:
    hours = overrides.get(name, DEFAULT_EXPIRY_HOURS)
    return AccountConfig(
        name=name, appdata_dir=data_root / name, expiry_seconds=hours * _SECONDS_PER_HOUR
    )


def _digest(
    accounts: tuple[AccountConfig, ...],
    allowlist: str,
    bw_path: str | None,
    keyring_backend: str | None,
) -> str:
    """What the daemon identity compares: every parsed value that changes behaviour."""
    canonical = {
        "accounts": [[a.name, str(a.appdata_dir), a.expiry_seconds] for a in accounts],
        "allowlist": allowlist,
        "bw": bw_path,
        "keyring": keyring_backend,
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _error(variable: str, detail: str) -> ValueError:
    return ValueError(f"Invalid {variable}: {detail}")


def _check_name(name: str, variable: str) -> None:
    if not ACCOUNT_NAME.match(name):
        raise _error(variable, f"account name {name!r} must match {ACCOUNT_NAME.pattern}")


def _parse_accounts(raw: str | None) -> tuple[str, ...]:
    if raw is None or raw.strip() == "":
        return ()
    names: list[str] = []
    for part in raw.split(","):
        name = part.strip()
        if name == "":
            raise _error(ACCOUNTS_ENV, "empty account name in the list")
        _check_name(name, ACCOUNTS_ENV)
        if name in names:
            raise _error(ACCOUNTS_ENV, f"account {name!r} is listed twice")
        names.append(name)
    return tuple(names)


def _expand_home(raw: str, environ: Mapping[str, str]) -> str:
    """Expand a leading ``~`` from ``HOME``, else ``USERPROFILE``; anything else verbatim."""
    if raw != "~" and not raw.startswith(("~/", "~\\")):
        return raw
    home = environ.get("HOME") or environ.get("USERPROFILE")
    if not home:
        return raw
    return home + raw[1:]


def _parse_data_root(raw: str | None, environ: Mapping[str, str]) -> Path:
    value = (raw or "").strip() or DEFAULT_DATA_ROOT
    root = Path(_expand_home(value, environ))
    if not root.is_absolute():
        raise _error(DATA_ROOT_ENV, f"{value!r} must be an absolute path (or start with ~)")
    return root


def _parse_expiry(raw: str | None, names: tuple[str, ...]) -> dict[str, float]:
    """``name=hours`` pairs, comma-separated. A pair naming an account that is not in
    ``CAMOUFOX_BITWARDEN_ACCOUNTS`` is a typo that would silently leave the default."""
    overrides: dict[str, float] = {}
    if raw is None or raw.strip() == "":
        return overrides
    for part in raw.split(","):
        name, sep, hours_raw = part.partition("=")
        name = name.strip()
        if not sep:
            raise _error(EXPIRY_ENV, f"{part.strip()!r} must be <account>=<hours>")
        _check_name(name, EXPIRY_ENV)
        if names and name not in names:
            raise _error(EXPIRY_ENV, f"account {name!r} is not in {ACCOUNTS_ENV}")
        try:
            hours = float(hours_raw.strip())
        except ValueError:
            raise _error(EXPIRY_ENV, f"hours for {name!r} must be a number") from None
        if not math.isfinite(hours) or hours <= 0:
            raise _error(EXPIRY_ENV, f"hours for {name!r} must be finite and > 0")
        overrides[name] = hours
    return overrides
