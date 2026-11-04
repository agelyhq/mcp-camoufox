"""Typing one resolved vault secret into the page, and nothing else.

The secret travels the existing ``fill`` path only: real keyboard events through
``dom.fill_field``, no evaluate, no script that reads it. No element identity or text
is recorded for the field, and the confirmation ``fill_field`` returns (it carries the
length) is discarded.

Redaction is by construction, not by memory: the plaintext lives in this call's frame
only, the target must be a field of the kind the secret belongs in (every other ``fill``
path would put the value into a property, a click or an error message), every key is
bound to that field and to a page the item matches (``dom.guarded_typing``), and every
exception raised while typing is replaced by one naming its type alone. The field is
marked in the page's element store as holding a vault secret (the mark, never the
value), so no later snapshot, ``find`` or ``get_element`` renders what was typed.
Nothing here outlives the call.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from camoufox_mcp.credentials.errors import CredentialError
from camoufox_mcp.credentials.uri_match import item_matches
from camoufox_mcp.dom import FocusLostError, PageMovedError, fill_field, stale_uid, vault_filled
from camoufox_mcp.tools._errors import error_type_name

if TYPE_CHECKING:
    from collections.abc import Callable

    from camoufox_mcp.credentials.secret import Secret
    from camoufox_mcp.credentials.uri_match import LoginUri
    from camoufox_mcp.dom import Hit
    from camoufox_mcp.sessions import Page

PAGE_CHANGED = "page changed before typing"
PAGE_CHANGED_WHILE_TYPING = "page changed while typing"
FOCUS_LEFT = "focus left the field while typing"
NOT_A_TEXT_FIELD = "element <{tag}> is not a text field"
DISABLED_FIELD = "element <{tag}> is disabled"
NOT_A_PASSWORD_FIELD = "a password goes only into an <input type=password>"
NOT_A_CODE_FIELD = "a one-time code goes only into an <input> of type text, number, tel or password"
# The ``fill`` kinds that take real key events: an <input> of a text-like type and a
# contenteditable. A select, checkbox, radio, colour or range would receive the value
# as an option name, a toggle word or a property.
_TYPEABLE_KINDS = frozenset({"text", "rich"})
# Where a one-time code may go. Every other text-like type sends its value as something
# else (a search query, an address, a date), and a <textarea> or contenteditable renders
# it as page text. ``Hit.input_type`` is the IDL ``type``, which already reads "text" for
# a missing or unknown attribute.
TOTP_INPUT_TYPES = frozenset({"text", "number", "tel", "password"})
TYPING_TIMED_OUT = "typing the credential timed out"


class _NotTypeableError(Exception):
    """Raised from the resolve hook, before any key is pressed."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _field_gate(page: Page, field: str) -> Callable[[Hit], None]:
    """The resolve hook refusing an element ``field``'s secret does not belong in.

    A password typed into a search box or a username field would be sent to the site
    as such; a contenteditable or a <textarea> renders its content as page text. An
    element that passes marks the tab's network log before the first key: a form the
    page submits from its own key handler is a request whose body carries the secret.
    """

    def check(hit: Hit) -> None:
        if hit.kind not in _TYPEABLE_KINDS:
            raise _NotTypeableError(NOT_A_TEXT_FIELD.format(tag=hit.tag))
        if hit.disabled:
            raise _NotTypeableError(DISABLED_FIELD.format(tag=hit.tag))
        if field == "password" and (hit.tag != "input" or hit.input_type != "password"):
            raise _NotTypeableError(NOT_A_PASSWORD_FIELD)
        if field == "totp" and (hit.tag != "input" or hit.input_type not in TOTP_INPUT_TYPES):
            raise _NotTypeableError(NOT_A_CODE_FIELD)
        page.network.mark_vault_fill()

    return check


async def type_secret(
    page: Page, uid: str, field: str, uris: tuple[LoginUri, ...], secret: Secret
) -> str | None:
    """Type ``secret`` into the element ``uid``; ``None`` on success, else a refusal reason.

    The page URL is read again right before typing: resolving through the vault takes
    seconds, and a redirect in that window must not receive a secret meant for another
    site. The element kind is checked on the same resolve that types, before any key,
    and every key after is bound to that element and to a URL ``uris`` match. After
    typing, the element's document and the URL are checked once more.

    Every exception raised while typing is re-raised without its text: a
    :class:`CredentialError` naming its type, a timeout with a fixed message, or the
    mandated stale-uid string unchanged (it names the uid only).
    """
    if not item_matches(page.url, uris):
        return PAGE_CHANGED
    value = secret.reveal()
    try:
        await fill_field(
            page,
            uid,
            value,
            True,
            on_resolved=_field_gate(page, field),
            vault=True,
            url_ok=lambda href: item_matches(href, uris),
        )
    except _NotTypeableError as refused:
        return refused.reason
    except FocusLostError:
        return FOCUS_LEFT
    except PageMovedError:
        return PAGE_CHANGED_WHILE_TYPING
    except Exception as exc:
        raise _without_text(exc, uid) from None
    if not await _same_document(page, uid) or not item_matches(page.url, uris):
        return PAGE_CHANGED_WHILE_TYPING
    return None


def _without_text(exc: Exception, uid: str) -> Exception:
    """``exc`` as an exception that cannot carry what was typed.

    By construction rather than by search: a page can throw from a getter our op reads
    with any part of the field's content in the message, and a part is not something a
    substring test for the whole value would find.
    """
    if isinstance(exc, TimeoutError):
        return TimeoutError(TYPING_TIMED_OUT)
    if isinstance(exc, ValueError) and str(exc) == stale_uid(uid):
        return ValueError(stale_uid(uid))
    return CredentialError(f"typing the credential failed: {error_type_name(exc)}")


async def _same_document(page: Page, uid: str) -> bool:
    """The typed element is still marked in the document it was resolved in."""
    try:
        return (await vault_filled(page, [uid]))[0]
    except ValueError:
        return False
