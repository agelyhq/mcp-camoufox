"""``mcp-camoufox bitwarden``: unlock, lock and inspect the vaults the server may read.

The only place a master password is ever typed, read through ``getpass`` and handed to
``bw unlock`` in its environment. The session key it returns goes to the keyring and is
never printed. Output goes to ``out`` (``sys.stdout`` read at call time); this module
never assigns the process streams.

``unlock`` and ``lock`` take any valid account name, listed in
``CAMOUFOX_BITWARDEN_ACCOUNTS`` or not: the shell a user unlocks from rarely carries the
MCP client's environment. ``status`` and ``lock --all`` cover the listed accounts, or the
names given. ``CAMOUFOX_BITWARDEN_DATA_ROOT`` and ``CAMOUFOX_BITWARDEN_KEYRING`` must
match the client's: ``unlock`` and ``status`` print the data dir they used, the key
stores it, and the server refuses a key unlocked in another dir.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import getpass
import sys
import time
from datetime import datetime
from typing import TYPE_CHECKING

from camoufox_mcp.credentials.bw_cli import BwLockedError, BwRunner
from camoufox_mcp.credentials.bw_output import decode_text, parse_status
from camoufox_mcp.credentials.errors import BitwardenUnavailableError, CredentialError
from camoufox_mcp.credentials.keystore import KeyringStore, StoredKey
from camoufox_mcp.credentials.secret import Secret
from camoufox_mcp.credentials.session_keys import SessionKeys

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from typing import TextIO

    from camoufox_mcp.config_bitwarden import AccountConfig, BitwardenConfig
    from camoufox_mcp.credentials.keystore import KeyStore

PROG = "mcp-camoufox bitwarden"
EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
_PASSWORD_ENV = "BW_MASTER_PASSWORD"
_NO_ACCOUNTS = (
    "no account given and CAMOUFOX_BITWARDEN_ACCOUNTS is unset: name one, e.g. 'status agely'"
)
_TIME_FORMAT = "%Y-%m-%d %H:%M"


class _Context:
    """What every subcommand needs, built once per invocation."""

    def __init__(self, config: BitwardenConfig, clock: Callable[[], float], out: TextIO) -> None:
        self.config = config
        self.clock = clock
        self.out = out
        self.runner: BwRunner = BwRunner(config)
        self.store: KeyStore = KeyringStore(config.keyring_backend)

    def say(self, line: str) -> None:
        print(line, file=self.out)


def run_cli(
    argv: Sequence[str],
    *,
    getpass_fn: Callable[[str], str] = getpass.getpass,
    clock: Callable[[], float] = time.time,
    out: TextIO | None = None,
) -> int:
    """Run one ``bitwarden`` subcommand and return its exit code."""
    stream = out if out is not None else sys.stdout
    try:
        args = _parser().parse_args(list(argv))
    except SystemExit as exc:
        # argparse already printed its usage message; keep the exit code it chose.
        return exc.code if isinstance(exc.code, int) else EXIT_USAGE
    try:
        from camoufox_mcp.config import bitwarden_from_env

        config = bitwarden_from_env(require_accounts=False)
        if config is None:
            return EXIT_USAGE
        context = _Context(config, clock, stream)
        accounts = _selected_accounts(context, args)
        if accounts is None:
            return EXIT_USAGE
        if args.command == "status":
            return asyncio.run(_status(context, accounts))
        if args.command == "unlock":
            return _unlock(context, accounts[0], getpass_fn)
        return asyncio.run(_lock(context, accounts))
    except TimeoutError:
        print("Error: Timeout: the keyring did not answer in time", file=stream)
        return EXIT_FAILED
    except (CredentialError, ValueError) as exc:
        print(f"Error: {type(exc).__name__}: {exc}", file=stream)
        return EXIT_FAILED


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=PROG, description="Manage Bitwarden vault sessions.")
    commands = parser.add_subparsers(dest="command", required=True)
    status = commands.add_parser("status", help="show whether each account is unlocked")
    status.add_argument("accounts", nargs="*", metavar="account")
    unlock = commands.add_parser("unlock", help="unlock an account's vault")
    unlock.add_argument("account")
    lock = commands.add_parser("lock", help="lock an account's vault and forget its key")
    target = lock.add_mutually_exclusive_group(required=True)
    target.add_argument("account", nargs="?")
    target.add_argument("--all", action="store_true", help="lock every listed account")
    return parser


def _selected_accounts(context: _Context, args: argparse.Namespace) -> list[AccountConfig] | None:
    config = context.config
    if args.command == "status" and args.accounts:
        return [config.account_named(name) for name in args.accounts]
    if args.command == "status" or (args.command == "lock" and args.all):
        if not config.accounts:
            context.say(_NO_ACCOUNTS)
            return None
        return list(config.accounts)
    return [config.account_named(args.account)]


async def _status(context: _Context, accounts: list[AccountConfig]) -> int:
    keys = SessionKeys(context.store, context.runner, context.clock)
    for account in accounts:
        session = await keys.session_for(account)
        state = await _bw_status(context.runner, account, session)
        if state == "unauthenticated":
            context.say(f"{account.name}: {login_hint(account)}")
            continue
        stored = context.store.load(account.name) if session is not None else None
        if state != "unlocked" or stored is None:
            if session is not None:
                await keys.invalidate(account, session)
            context.say(f"{account.name}: locked {_in_dir(account)}")
            continue
        until = _local_time(stored.unlocked_at + account.expiry_seconds)
        context.say(f"{account.name}: unlocked until {until} {_in_dir(account)}")
    return EXIT_OK


def _unlock(context: _Context, account: AccountConfig, getpass_fn: Callable[[str], str]) -> int:
    """Prompt between 2 event loops, never inside one: ``asyncio.run`` takes SIGINT over,
    and a Ctrl-C at a prompt blocking its loop was swallowed."""
    if not asyncio.run(_can_unlock(context, account)):
        return EXIT_FAILED
    try:
        password = getpass_fn(f"Master password for {account.name}: ")
    except (EOFError, KeyboardInterrupt):
        # Ctrl-C at the prompt, or no terminal to read from: one line, never a traceback.
        password = ""
        context.say("")
    if not password:
        context.say(f"{account.name}: no master password given; vault left locked")
        return EXIT_FAILED
    return asyncio.run(_unlock_with(context, account, password))


async def _can_unlock(context: _Context, account: AccountConfig) -> bool:
    if await _bw_status(context.runner, account, None) == "unauthenticated":
        context.say(f"{account.name}: {login_hint(account)}")
        return False
    # An expired key still in the store is locked and forgotten now, before the prompt:
    # left there, a server sweeping it would `bw lock` this data dir after the new
    # unlock, killing the key this command is about to store.
    await SessionKeys(context.store, context.runner, context.clock).session_for(account)
    return True


async def _unlock_with(context: _Context, account: AccountConfig, password: str) -> int:
    raw = await context.runner.run(
        account,
        ("unlock", "--raw", "--passwordenv", _PASSWORD_ENV),
        None,
        extra_env={_PASSWORD_ENV: password},
    )
    session = decode_text(raw).strip()
    if not session:
        raise BitwardenUnavailableError("bw unlock returned no session key")
    unlocked_at = context.clock()
    context.store.save(
        account.name, StoredKey(Secret(session), unlocked_at, str(account.appdata_dir))
    )
    until = _local_time(unlocked_at + account.expiry_seconds)
    context.say(f"{account.name}: unlocked until {until} {_in_dir(account)}")
    return EXIT_OK


async def _lock(context: _Context, accounts: list[AccountConfig]) -> int:
    code = EXIT_OK
    for account in accounts:
        # One account's failure must neither stop `lock --all` nor keep its key: the
        # key is forgotten whatever bw answered, so this server cannot reopen the vault.
        try:
            await _lock_one(context, account)
        except CredentialError as exc:
            context.say(f"{account.name}: lock failed: {type(exc).__name__}: {exc}")
            code = EXIT_FAILED
    return code


async def _lock_one(context: _Context, account: AccountConfig) -> None:
    """``bw lock`` whatever the keyring answers, then forget the key.

    ``bw lock`` needs no session: it locks the data dir. So a keyring that cannot be
    read never keeps the vault open; its failure is raised after the lock ran.
    """
    keyring_failure: CredentialError | None = None
    try:
        stored = context.store.load(account.name)
    except CredentialError as exc:
        stored, keyring_failure = None, exc
    try:
        # BwLockedError: already locked or logged out, so nothing is left open to close.
        with contextlib.suppress(BwLockedError):
            await context.runner.run(
                account, ("lock",), stored.session if stored is not None else None
            )
    finally:
        context.store.delete(account.name)
    if keyring_failure is not None:
        raise keyring_failure
    context.say(f"{account.name}: locked")


async def _bw_status(runner: BwRunner, account: AccountConfig, session: Secret | None) -> str:
    return parse_status(await runner.run(account, ("status",), session))


def login_hint(account: AccountConfig, *, platform: str = sys.platform) -> str:
    """The login command for this account's data dir, in ``platform``'s shell syntax:
    PowerShell on Windows, POSIX sh elsewhere."""
    if platform == "win32":
        quoted = str(account.appdata_dir).replace("'", "''")
        command = f"$env:BITWARDENCLI_APPDATA_DIR='{quoted}'; bw login"
    else:
        command = f"BITWARDENCLI_APPDATA_DIR={account.appdata_dir} bw login"
    return f"not logged in: run {command} (add --sso for an SSO organization)"


def _in_dir(account: AccountConfig) -> str:
    return f"(bw data dir {account.appdata_dir})"


def _local_time(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp).astimezone().strftime(_TIME_FORMAT)
