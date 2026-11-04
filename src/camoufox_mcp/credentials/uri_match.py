"""Bitwarden login-URI matching against the page a credential would be filled into.

Pure apart from the lazily built Public Suffix List, which ships with the
``publicsuffixlist`` package and loads offline. The match types and their numbers are
Bitwarden's own (``UriMatchType``); ``None`` means the vault default, base domain.
"""

from __future__ import annotations

import ipaddress
import re
import threading
from dataclasses import dataclass
from enum import IntEnum
from typing import TYPE_CHECKING, Any
from urllib.parse import SplitResult, urlsplit

from camoufox_mcp.credentials.errors import BitwardenUnavailableError

if TYPE_CHECKING:
    from collections.abc import Sequence

_WEB_SCHEMES = ("http", "https")
_DEFAULT_PORTS = {"http": 80, "https": 443}
_INSTALL_HINT = "install mcp-camoufox[bitwarden]"


class MatchType(IntEnum):
    DOMAIN = 0
    HOST = 1
    STARTS_WITH = 2
    EXACT = 3
    REGEX = 4
    NEVER = 5


@dataclass(frozen=True)
class LoginUri:
    """One URI of a vault login item and its match type (``None``: the default)."""

    uri: str
    match: int | None


_psl_lock = threading.Lock()
_psl: Any = None


def _public_suffix_list() -> Any:
    global _psl
    with _psl_lock:
        if _psl is None:
            try:
                from publicsuffixlist import PublicSuffixList
            except ImportError as exc:
                raise BitwardenUnavailableError(_INSTALL_HINT) from exc
            # The full list, private section included: `github.io` sites are distinct.
            _psl = PublicSuffixList(only_icann=False)
        return _psl


def base_domain(host: str) -> str:
    """The registrable domain (eTLD+1) of ``host``, or ``host`` itself when it has none:
    an IP literal, a dotless name, or a host that is itself a public suffix."""
    host = _ascii_host(host)
    if "." not in host or _is_ip(host):
        return host
    registrable = _public_suffix_list().privatesuffix(host)
    return registrable if registrable else host


def page_domain(page_url: str) -> str | None:
    """The base domain of the page's host, or ``None`` for a non-http(s) page."""
    parts = urlsplit(page_url)
    if parts.scheme.lower() not in _WEB_SCHEMES or not parts.hostname:
        return None
    return base_domain(parts.hostname)


def uri_matches(page_url: str, login_uri: LoginUri) -> bool:
    """Whether a vault URI authorises filling into ``page_url``."""
    page = urlsplit(page_url)
    page_scheme = page.scheme.lower()
    if page_scheme not in _WEB_SCHEMES:
        return False
    uri = login_uri.uri.strip()
    if uri == "":
        return False
    match = MatchType.DOMAIN if login_uri.match is None else login_uri.match
    if match == MatchType.REGEX:
        return _regex_matches(page_url, page_scheme, uri)
    if "://" not in uri:
        uri = f"https://{uri}"
    target = urlsplit(uri)
    target_scheme = target.scheme.lower()
    # A non-web URI (androidapp://, iosapp://, ftp://) never authorises a web page: an
    # Android package id is a reversed name whose "base domain" is someone else's site.
    if target_scheme not in _WEB_SCHEMES:
        return False
    if page_scheme == "http" and target_scheme != "http":
        return False
    if match == MatchType.DOMAIN:
        return _domain_matches(page, target)
    if match == MatchType.HOST:
        return _host_matches(page, target)
    if match == MatchType.STARTS_WITH:
        return _same_origin(page, target) and _tail(page).startswith(_tail(target))
    if match == MatchType.EXACT:
        return _same_origin(page, target) and _tail(page) == _tail(target)
    return False


def item_matches(page_url: str, uris: Sequence[LoginUri]) -> bool:
    """Whether any URI of a login item matches ``page_url``; an item without URIs never does."""
    return any(uri_matches(page_url, login_uri) for login_uri in uris)


def _ascii_host(host: str) -> str:
    """``host`` lowercased, trailing dot dropped, in its punycode form: the browser reports
    ``xn--bcher-kva.de`` where a vault may store ``bücher.de``. A label IDNA refuses is
    kept as typed, so it can only fail to match."""
    host = host.lower().rstrip(".")
    try:
        return host.encode("idna").decode("ascii")
    except UnicodeError:
        return host


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def _regex_matches(page_url: str, page_scheme: str, pattern: str) -> bool:
    if page_scheme == "http" and not pattern.lower().startswith(("http:", "^http:")):
        return False
    try:
        return re.search(pattern, page_url, re.IGNORECASE) is not None
    except re.error:
        return False


def _domain_matches(page: SplitResult, target: SplitResult) -> bool:
    if not page.hostname or not target.hostname:
        return False
    return base_domain(page.hostname) == base_domain(target.hostname)


def _host_matches(page: SplitResult, target: SplitResult) -> bool:
    if not page.hostname or not target.hostname:
        return False
    if _ascii_host(page.hostname) != _ascii_host(target.hostname):
        return False
    page_port = _port(page)
    return page_port is not None and page_port == _port(target)


def _same_origin(page: SplitResult, target: SplitResult) -> bool:
    """Same scheme, host and effective port, parsed, never compared as raw text.

    A raw prefix test lets ``https://bank.com`` match ``https://bank.com.evil.example``
    and ``https://bank.com@evil.example``: the prefix (starts-with) and exact rules
    compare the path only once the origin is the item's own.
    """
    return page.scheme.lower() == target.scheme.lower() and _host_matches(page, target)


def _tail(parts: SplitResult) -> str:
    """Path, query and fragment as written, an empty path read as ``/``."""
    tail = parts.path or "/"
    if parts.query:
        tail += f"?{parts.query}"
    if parts.fragment:
        tail += f"#{parts.fragment}"
    return tail


def _port(parts: SplitResult) -> int | None:
    """The explicit port, else the scheme default; ``None`` for an unparsable port."""
    try:
        port = parts.port
    except ValueError:
        return None
    if port is not None:
        return port
    return _DEFAULT_PORTS.get(parts.scheme.lower())
