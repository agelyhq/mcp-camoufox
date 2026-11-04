"""The vault contents the credential scenarios share: ids, values and one standard layout.

Every value here is distinctive enough that finding it in a result, a log line or a
telemetry record can only mean it leaked. None of the container ids appear in any
config a test writes: the server must find them by name.
"""

from __future__ import annotations

from tests.credentials_harness import VaultSpec, collection, folder, login_item, make_id, uri

# Bitwarden's UriMatchType numbers.
MATCH_DOMAIN = 0
MATCH_HOST = 1
MATCH_STARTS_WITH = 2
MATCH_EXACT = 3
MATCH_REGEX = 4
MATCH_NEVER = 5

COLLECTION_AGENTS = make_id(1)
COLLECTION_PRIVATE = make_id(2)
FOLDER_AGENTS = make_id(3)
FOLDER_OTHER = make_id(4)

LOGIN_ID = make_id(101)
LOGIN_NAME = "Test login"
LOGIN_USER = "agent@example.test"
LOGIN_PASSWORD = "Pw-7Hq2xKv9Lm3zR"
LOGIN_TOTP_SEED = "otpauth://totp/test?secret=JBSWY3DPEHPK3PXP"
LOGIN_TOTP_CODE = "492817"

# The refusal of a one-time code typed anywhere but a text, number, tel or password input.
CODE_REFUSED = (
    "refused: a one-time code goes only into an <input> of type text, number, tel or password"
)

AGELY_SESSION = "agely-session-6dG2pQ8vYw"
PERSO_SESSION = "perso-session-3tR8wZ1nXk"


def ref(account: str, item_id: str) -> str:
    return f"{account}/{item_id}"


def standard_containers() -> tuple[list[dict], list[dict]]:
    """An allowed and a foreign collection, an allowed and a foreign folder."""
    collections = [
        collection(COLLECTION_AGENTS, "Agents"),
        collection(COLLECTION_PRIVATE, "Private"),
    ]
    folders = [folder(FOLDER_AGENTS, "Agents"), folder(FOLDER_OTHER, "Other")]
    return collections, folders


def standard_login(base_url: str) -> dict:
    """The one fully populated login: Agents collection, exact URI of the sign-in page."""
    return login_item(
        LOGIN_ID,
        LOGIN_NAME,
        username=LOGIN_USER,
        password=LOGIN_PASSWORD,
        totp=LOGIN_TOTP_SEED,
        uris=[uri(f"{base_url}/login", MATCH_EXACT)],
        collection_ids=(COLLECTION_AGENTS,),
    )


def login_vault(base_url: str, session: str, *extra_items: dict) -> VaultSpec:
    """The standard containers, the standard login, then ``extra_items``."""
    collections, folders = standard_containers()
    return VaultSpec(
        session=session,
        collections=collections,
        folders=folders,
        items=[standard_login(base_url), *extra_items],
        totp={LOGIN_ID: LOGIN_TOTP_CODE},
    )
