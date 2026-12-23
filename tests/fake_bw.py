"""A stand-in for the Bitwarden CLI, driven by argv like the real ``bw``.

Its whole world is ``$BITWARDENCLI_APPDATA_DIR``: the vault it serves is
``fake_vault.json`` there, and every invocation appends one line to ``calls.jsonl``
there (argv, appdata dir, whether the session was valid, its own pid, the calling
process, the names of the Bitwarden variables it received), so a test can prove which
account directory each call carried. It never looks
anywhere else, and refuses to run at all without that variable: a server that forgot to
set it would otherwise be one PATH lookup away from a real, unlocked vault.

Vault document::

    {"session": str, "master_password": str, "status": "unlocked"|"unauthenticated",
     "revoked": bool, "collections": [...], "folders": [...], "items": [...],
     "totp": {item_id: code}}

The session is valid only when ``BW_SESSION`` equals ``session`` and ``revoked`` is
false. ``lock`` revokes it; ``unlock`` mints the next one and clears ``revoked``.

An optional ``"unlock_behind": {"keyring_file", "service", "account", "value"}`` makes
the first ``list``/``get`` refused as locked also write ``value`` into that keyring file:
a ``bitwarden unlock`` from another process landing while the server's call was in flight.

An optional ``"hold": {"<command> <target>": path}`` (e.g. ``"get item"``) makes that
call wait, after its record is written, until ``path`` exists (bounded): a test acts on
the page while the server is inside the call, then releases it by creating the file.

``sync`` refreshes the local copy from ``"server_items"`` when the document has it (the
vault as Bitwarden's server holds it after a change made elsewhere), and counts
``"syncs"``. Every record carries the wall-clock ``time`` the call started.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

from tests.fake_bw_launcher import spawner_pid

VAULT_FILE = "fake_vault.json"
CALLS_FILE = "calls.jsonl"

# `get item` on this id prints the item's password to stderr and fails: what a CLI
# bug dumping its payload into an error message looks like. The server must never
# surface that text.
LEAKY_ITEM_ID = "deadbeef-dead-4bee-8eef-deadbeefdead"

EXIT_FAILURE = 1
EXIT_USAGE = 2
EXIT_INTERACTIVE = 3
EXIT_NO_APPDATA = 4
EXIT_SESSION_FLAG = 5
HOLD_DEADLINE_S = 30.0
_HOLD_POLL_S = 0.02


def _fail(message: str, code: int = EXIT_FAILURE) -> int:
    sys.stderr.write(message + "\n")
    return code


def _print_json(value: object) -> int:
    sys.stdout.write(json.dumps(value))
    return 0


def _option(args: list[str], name: str) -> str | None:
    if name not in args:
        return None
    index = args.index(name)
    return args[index + 1] if index + 1 < len(args) else None


class FakeVault:
    def __init__(self, appdata: Path) -> None:
        self.path = appdata / VAULT_FILE
        self.data: dict = json.loads(self.path.read_text(encoding="utf-8"))

    def save(self) -> None:
        staging = self.path.with_name(VAULT_FILE + ".tmp")
        staging.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
        staging.replace(self.path)

    @property
    def authenticated(self) -> bool:
        return self.data.get("status") != "unauthenticated"

    def session_ok(self, presented: str | None) -> bool:
        return (
            self.authenticated
            and not self.data.get("revoked", False)
            and presented is not None
            and presented == self.data.get("session")
        )

    def item(self, item_id: str) -> dict | None:
        for item in self.data.get("items", []):
            if item["id"] == item_id:
                return item
        return None


def _status(vault: FakeVault, ok: bool) -> int:
    state = "unlocked" if ok else "locked"
    if not vault.authenticated:
        state = "unauthenticated"
    return _print_json({"serverUrl": None, "userEmail": "agent@example.test", "status": state})


def _list(vault: FakeVault, args: list[str]) -> int:
    kind = args[1] if len(args) > 1 else ""
    if kind == "collections":
        return _print_json(vault.data.get("collections", []))
    if kind == "folders":
        return _print_json(vault.data.get("folders", []))
    if kind != "items":
        return _fail(f"fake bw: unsupported list target {kind!r}", EXIT_USAGE)
    items = vault.data.get("items", [])
    collection = _option(args, "--collectionid")
    folder = _option(args, "--folderid")
    if collection is not None:
        items = [item for item in items if collection in (item.get("collectionIds") or [])]
    if folder is not None:
        items = [item for item in items if item.get("folderId") == folder]
    return _print_json(items)


def _get(vault: FakeVault, args: list[str]) -> int:
    kind = args[1] if len(args) > 1 else ""
    item_id = args[2] if len(args) > 2 else ""
    item = vault.item(item_id)
    if item is None:
        return _fail("Not found.")
    if kind == "item":
        if item_id == LEAKY_ITEM_ID:
            return _fail(f"internal error while decrypting {item['login']['password']}")
        return _print_json(item)
    if kind == "totp":
        code = vault.data.get("totp", {}).get(item_id)
        if code is None:
            return _fail("No TOTP available for this login.")
        sys.stdout.write(code)
        return 0
    return _fail(f"fake bw: unsupported get target {kind!r}", EXIT_USAGE)


def _unlock(vault: FakeVault, args: list[str]) -> int:
    if not vault.authenticated:
        return _fail("You are not logged in.")
    variable = _option(args, "--passwordenv")
    if "--raw" not in args or variable is None:
        return _fail("fake bw: unlock needs --raw --passwordenv <VAR>", EXIT_USAGE)
    if os.environ.get(variable) != vault.data["master_password"]:
        return _fail("Invalid master password.")
    count = int(vault.data.get("unlock_count", 0)) + 1
    vault.data["unlock_count"] = count
    vault.data["session"] = f"fake-session-{count}-{vault.data['master_password'][:3]}"
    vault.data["revoked"] = False
    vault.save()
    sys.stdout.write(vault.data["session"])
    return 0


def _lock(vault: FakeVault) -> int:
    vault.data["revoked"] = True
    vault.save()
    sys.stdout.write("Your vault is locked.")
    return 0


def _record(appdata: Path, argv: list[str], ok: bool) -> None:
    record = {
        "argv": argv,
        "appdata": str(appdata),
        "session_ok": ok,
        "parent_pid": spawner_pid(),
        "pid": os.getpid(),
        "time": time.time(),
        # Names only: which Bitwarden variables the caller let through.
        "env": sorted(k for k in os.environ if k.startswith(("BW_", "BITWARDENCLI_"))),
    }
    line = json.dumps(record)
    with (appdata / CALLS_FILE).open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def _unlock_behind(vault: FakeVault) -> None:
    behind = vault.data.pop("unlock_behind", None)
    if behind is None:
        return
    vault.save()
    path = Path(behind["keyring_file"])
    store = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    store.setdefault(behind["service"], {})[behind["account"]] = behind["value"]
    staging = path.with_name(f"{path.name}.bw.tmp")
    staging.write_text(json.dumps(store, indent=2), encoding="utf-8")
    staging.replace(path)


def _sync(vault: FakeVault) -> int:
    if "server_items" in vault.data:
        vault.data["items"] = vault.data["server_items"]
    vault.data["syncs"] = int(vault.data.get("syncs", 0)) + 1
    vault.save()
    sys.stdout.write("Syncing complete.")
    return 0


def _hold(vault: FakeVault, args: list[str]) -> None:
    gate = vault.data.get("hold", {}).get(" ".join(args[:2]))
    if gate is None:
        return
    deadline = time.monotonic() + HOLD_DEADLINE_S
    while not Path(gate).exists() and time.monotonic() < deadline:
        time.sleep(_HOLD_POLL_S)


def main(argv: list[str]) -> int:
    raw_appdata = os.environ.get("BITWARDENCLI_APPDATA_DIR")
    if not raw_appdata:
        return _fail(
            "FAKE BW REFUSES TO RUN: BITWARDENCLI_APPDATA_DIR is unset, so a real bw "
            "would have used the user's own vault",
            EXIT_NO_APPDATA,
        )
    appdata = Path(raw_appdata)
    vault = FakeVault(appdata)
    ok = vault.session_ok(os.environ.get("BW_SESSION"))
    _record(appdata, argv, ok)

    if "--nointeraction" not in argv:
        return _fail("fake bw: --nointeraction is mandatory", EXIT_INTERACTIVE)
    if "--session" in argv:
        return _fail("fake bw: the session must travel in BW_SESSION only", EXIT_SESSION_FLAG)
    args = [arg for arg in argv if arg != "--nointeraction"]
    command = args[0] if args else ""

    if command == "status":
        return _status(vault, ok)
    if command == "unlock":
        return _unlock(vault, args)
    if command == "lock":
        return _lock(vault)
    if command not in ("list", "get", "sync"):
        return _fail(f"fake bw: unsupported command {command!r}", EXIT_USAGE)
    if not vault.authenticated:
        return _fail("You are not logged in.")
    if not ok:
        _unlock_behind(vault)
        return _fail("Vault is locked.")
    if command == "sync":
        return _sync(vault)
    _hold(vault, args)
    return _list(vault, args) if command == "list" else _get(vault, args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
