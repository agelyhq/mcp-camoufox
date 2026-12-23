"""Both directions of the ``CAMOUFOX_PROXY`` URL: the parse, and the redaction.

Playwright wants the credentials out of the URL and in their own keys, so the string
has to be taken apart and put back together twice: once into the launch option, once
into the ``server_start`` telemetry record.
"""

from __future__ import annotations

from urllib.parse import unquote, urlparse


def parse_proxy(raw: str | None) -> dict[str, str] | None:
    """Parse ``CAMOUFOX_PROXY`` into a Playwright proxy dict, or ``None`` when unset.

    An IPv6 literal is refused: the driver hands it to the browser with its brackets on,
    and the browser looks ``[::1]`` up as a name, so no page would ever load (measured on
    159.0-beta.43: ``NS_ERROR_UNKNOWN_HOST``). A name resolving to the same address works.

    Credentials are percent-decoded. Percent-encoding is the only way a URL can carry a
    password containing ``@`` or ``:``, so without this those passwords cannot be
    configured at all: the literal ``%40`` reached the proxy and every request got a 407.
    The cost is that a password holding a real ``%`` must now be written ``%25``, which is
    what the URL grammar required of it in the first place.
    """
    if not raw:
        return None
    parsed = urlparse(raw)
    try:
        port = parsed.port
    except ValueError as exc:
        # urlparse defers this to the property, so the raise lands at startup, before
        # logging is configured, as Python's own "Port could not be cast to integer"
        # without ever naming the variable that carried it.
        raise ValueError(f"Invalid CAMOUFOX_PROXY={raw!r}: {exc}") from exc
    if not parsed.hostname:
        raise ValueError(f"Invalid CAMOUFOX_PROXY: {raw!r}")
    if ":" in parsed.hostname:
        raise ValueError(
            f"Invalid CAMOUFOX_PROXY: the browser cannot use an IPv6 address "
            f"([{parsed.hostname}]); give a host name that resolves to it"
        )
    host = parsed.hostname if port is None else f"{parsed.hostname}:{port}"
    proxy: dict[str, str] = {"server": f"{parsed.scheme or 'http'}://{host}"}
    if parsed.username:
        proxy["username"] = unquote(parsed.username)
    if parsed.password:
        proxy["password"] = unquote(parsed.password)
    return proxy


def redact_proxy(proxy: dict[str, str] | None) -> str | None:
    """Reduce a parsed proxy to ``scheme://host``: never log credentials or port."""
    if not proxy:
        return None
    parsed = urlparse(proxy.get("server", ""))
    if not parsed.hostname:
        return "REDACTED"
    return f"{parsed.scheme or 'http'}://{parsed.hostname}"
