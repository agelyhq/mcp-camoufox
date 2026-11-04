"""Focused tests of the URI matcher, the one credential rule with no public-surface path.

Justified as pure logic: the scenarios run offline against 127.0.0.1, so real
registrable domains (a multi-label public suffix, the AWS sign-in hosts, a lookalike
domain) can only be exercised here. The tool-level scenarios prove the matcher is the
one the tools consult (``test_credentials_allowlist.py``).
"""

from __future__ import annotations

import pytest

from camoufox_mcp.credentials.uri_match import (
    LoginUri,
    base_domain,
    item_matches,
    page_domain,
    uri_matches,
)
from tests.credentials_vaults import (
    MATCH_DOMAIN,
    MATCH_EXACT,
    MATCH_HOST,
    MATCH_NEVER,
    MATCH_REGEX,
    MATCH_STARTS_WITH,
)

AWS_URIS = (
    LoginUri("https://signin.aws", None),
    LoginUri("https://signin.aws.amazon.com", None),
)


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("www.example.co.uk", "example.co.uk"),
        ("example.co.uk", "example.co.uk"),
        ("a.b.example.com", "example.com"),
        ("WWW.Example.COM.", "example.com"),
        ("127.0.0.1", "127.0.0.1"),
        ("::1", "::1"),
        ("localhost", "localhost"),
        ("co.uk", "co.uk"),
        ("user.github.io", "user.github.io"),
    ],
)
def test_base_domain_is_the_registrable_domain(host: str, expected: str) -> None:
    assert base_domain(host) == expected


def test_page_domain_only_for_web_pages() -> None:
    assert page_domain("https://www.example.co.uk/login") == "example.co.uk"
    assert page_domain("http://127.0.0.1:5123/login") == "127.0.0.1"
    for url in ("about:blank", "file:///etc/passwd", "data:text/html,x", "ftp://example.com/"):
        assert page_domain(url) is None, url


@pytest.mark.parametrize(
    "page",
    [
        "https://eu-north-1.signin.aws.amazon.com/oauth?client_id=x",
        "https://signin.aws.amazon.com/signin",
        "https://signin.aws/platform/login",
        "https://us-east-1.signin.aws/",
    ],
)
def test_aws_item_matches_its_sign_in_hosts(page: str) -> None:
    assert item_matches(page, AWS_URIS)


@pytest.mark.parametrize(
    "page",
    [
        "https://evil-amazon.com/signin",
        "https://amazon.com.evil.io/signin",
        "https://signin.aws.evil.io/",
        "https://aws/",
        "http://signin.aws.amazon.com/signin",
    ],
)
def test_aws_item_refuses_lookalikes_and_plain_http(page: str) -> None:
    assert not item_matches(page, AWS_URIS)


def test_scheme_rule() -> None:
    """An http page never receives an https credential; an https page takes either."""
    https_uri = LoginUri("https://example.com/login", None)
    http_uri = LoginUri("http://example.com/login", None)
    assert not uri_matches("http://example.com/login", https_uri)
    assert uri_matches("http://example.com/login", http_uri)
    assert uri_matches("https://example.com/login", https_uri)
    assert uri_matches("https://example.com/login", http_uri)
    # A bare host is read as https, so it never reaches an http page either.
    assert uri_matches("https://example.com/", LoginUri("example.com", None))
    assert not uri_matches("http://example.com/", LoginUri("example.com", None))
    for page in ("about:blank", "file:///tmp/login.html", "javascript:alert(1)"):
        assert not uri_matches(page, LoginUri(".*", MATCH_REGEX)), page


@pytest.mark.parametrize(
    ("match", "login_uri", "page", "expected"),
    [
        (MATCH_DOMAIN, "https://example.com", "https://app.example.com/x", True),
        (MATCH_DOMAIN, "https://example.com", "https://example.org/x", False),
        (None, "https://example.com", "https://app.example.com/x", True),
        (MATCH_HOST, "https://app.example.com", "https://app.example.com/x", True),
        (MATCH_HOST, "https://app.example.com", "https://www.example.com/x", False),
        (MATCH_HOST, "https://app.example.com:8443", "https://app.example.com/x", False),
        (MATCH_HOST, "https://app.example.com:443", "https://app.example.com/x", True),
        (MATCH_STARTS_WITH, "https://example.com/acc", "https://example.com/account", True),
        (MATCH_STARTS_WITH, "https://example.com/acc", "https://example.com/login", False),
        (MATCH_EXACT, "https://example.com/login", "https://example.com/login", True),
        (MATCH_EXACT, "https://example.com/login", "https://example.com/login?x=1", False),
        (MATCH_REGEX, r"^https://[a-z]+\.example\.com/", "https://app.example.com/", True),
        (MATCH_REGEX, r"^https://[a-z]+\.example\.com/", "https://example.org/", False),
        (MATCH_REGEX, "([unclosed", "https://example.com/", False),
        (MATCH_NEVER, "https://example.com/login", "https://example.com/login", False),
    ],
)
def test_every_match_type(match: int | None, login_uri: str, page: str, expected: bool) -> None:
    assert uri_matches(page, LoginUri(login_uri, match)) is expected


def test_an_item_without_uris_matches_nothing() -> None:
    assert not item_matches("https://example.com/", ())
    assert not uri_matches("https://example.com/", LoginUri("   ", None))


@pytest.mark.parametrize(
    "app_uri", ["androidapp://com.example.app", "iosapp://com.example.app", "ftp://example.app"]
)
def test_a_non_web_uri_never_authorises_a_web_page(app_uri: str) -> None:
    """``com.example.app`` reversed is ``example.app``, an open-registration domain."""
    for match in (None, MATCH_DOMAIN, MATCH_HOST):
        login_uri = LoginUri(app_uri, match)
        assert not uri_matches("https://example.app/", login_uri), (app_uri, match)
        assert not item_matches("https://www.example.app/login", (login_uri,)), (app_uri, match)


def test_unicode_and_punycode_hosts_match_each_other() -> None:
    """The browser reports punycode; a vault may store the Unicode spelling, or the reverse."""
    page = "https://xn--bcher-kva.de/login"
    assert base_domain("bücher.de") == "xn--bcher-kva.de"
    assert uri_matches(page, LoginUri("https://bücher.de", None))
    assert uri_matches(page, LoginUri("https://BÜCHER.de/", MATCH_HOST))
    assert uri_matches("https://www.bücher.de/", LoginUri("https://xn--bcher-kva.de", None))
    assert not uri_matches(page, LoginUri("https://bucher.de", None))


@pytest.mark.parametrize("match", [MATCH_STARTS_WITH, MATCH_EXACT])
@pytest.mark.parametrize("login_uri", ["bank.com", "https://bank.com"])
@pytest.mark.parametrize(
    "page",
    [
        "https://bank.com.evil.example/",
        "https://bank.com.evil.example/login",
        "https://bank.com@evil.example/",
        "https://bank.com:8443/",
        "http://bank.com/",
    ],
)
def test_prefix_and_exact_uris_never_reach_another_origin(
    match: int, login_uri: str, page: str
) -> None:
    """A raw string prefix would let a vault URI without a trailing slash match these."""
    assert not uri_matches(page, LoginUri(login_uri, match))


@pytest.mark.parametrize(
    ("match", "login_uri", "page"),
    [
        (MATCH_STARTS_WITH, "bank.com", "https://bank.com/login"),
        (MATCH_STARTS_WITH, "https://BANK.com/log", "https://bank.com/login?next=1"),
        (MATCH_STARTS_WITH, "https://bank.com:443/", "https://bank.com/x"),
        (MATCH_EXACT, "https://bank.com", "https://bank.com/"),
        (MATCH_EXACT, "https://bank.com/login?a=1", "https://bank.com/login?a=1"),
    ],
)
def test_prefix_and_exact_uris_still_match_their_own_origin(
    match: int, login_uri: str, page: str
) -> None:
    assert uri_matches(page, LoginUri(login_uri, match))


def test_a_regex_reaches_an_http_page_only_when_it_names_http() -> None:
    """An unanchored regex meant for https must not authorise a plain-http page."""
    unanchored = LoginUri(r"example\.com/login", MATCH_REGEX)
    assert not uri_matches("http://example.com/login", unanchored)
    assert uri_matches("https://example.com/login", unanchored)
    assert uri_matches("http://example.com/login", LoginUri(r"^http://example\.com/", MATCH_REGEX))
    assert uri_matches("http://example.com/login", LoginUri(r"http:.*example", MATCH_REGEX))
