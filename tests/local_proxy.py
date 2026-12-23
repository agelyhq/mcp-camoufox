"""An HTTP proxy of ours, standing between the browser and a site only it can reach.

A launch behind a proxy first asks a public service, over HTTPS and through that proxy,
which address it leaves from. The proxy answers that too, with a certificate the launch is
told to trust, so the whole path runs with no network. Everything else it is asked for is
refused, except :data:`SITE`, which it serves from the test site.
"""

from __future__ import annotations

import base64
import contextlib
import datetime
import ssl
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from tests.conftest import FLASK_URL

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

# Resolves nowhere (RFC 6761), so a page from it can only have come through the proxy.
SITE = "proxied.test"
# Where the proxy claims to leave from, and the first service a launch asks.
EXIT_IP = "8.8.8.8"
EXIT_IP_HOST = "api.ipify.org"
_TIMEOUT_S = 15


class LocalProxy(ThreadingHTTPServer):
    """``credentials`` as ``user:password``, or ``None`` for a proxy open to all."""

    daemon_threads = True

    def __init__(self, credentials: str | None, certificate: Path) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.credentials = credentials
        self.presented: set[str] = set()
        self.served: list[str] = []
        self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.tls.load_cert_chain(certificate)


class _Handler(BaseHTTPRequestHandler):
    server: LocalProxy
    protocol_version = "HTTP/1.1"

    def do_CONNECT(self) -> None:
        if not self._admitted():
            return
        self.close_connection = True
        if self.path != f"{EXIT_IP_HOST}:443":
            self._answer(502, b"")
            return
        self.send_response(200)
        self.end_headers()
        with (
            contextlib.suppress(OSError),
            self.server.tls.wrap_socket(self.connection, server_side=True) as tunnel,
        ):
            tunnel.recv(65536)
            tunnel.sendall(
                f"HTTP/1.1 200 OK\r\nContent-Length: {len(EXIT_IP)}\r\n"
                f"Connection: close\r\n\r\n{EXIT_IP}".encode()
            )

    def do_GET(self) -> None:
        if not self._admitted():
            return
        asked = urlsplit(self.path)
        if asked.hostname != SITE:
            self._answer(502, b"")
            return
        self.server.served.append(asked.path)
        with urllib.request.urlopen(FLASK_URL, timeout=_TIMEOUT_S) as page:
            self._answer(200, page.read())

    def _admitted(self) -> bool:
        if self.server.credentials is None:
            return True
        scheme, _, token = self.headers.get("Proxy-Authorization", "").partition(" ")
        if scheme == "Basic":
            presented = base64.b64decode(token).decode()
            self.server.presented.add(presented)
            if presented == self.server.credentials:
                return True
        self._answer(407, b"", **{"Proxy-Authenticate": 'Basic realm="test"'})
        return False

    def _answer(self, status: int, body: bytes, **headers: str) -> None:
        self.send_response(status)
        for name, value in {"Content-Type": "text/html", **headers}.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        """Quiet: what matters is on the server object."""


@contextlib.contextmanager
def local_proxy(credentials: str | None, directory: Path) -> Iterator[LocalProxy]:
    """A proxy listening on a free port; its certificate is ``directory / "ca.pem"``."""
    proxy = LocalProxy(credentials, _write_certificate(directory / "ca.pem"))
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    try:
        yield proxy
    finally:
        proxy.shutdown()
        proxy.server_close()


def _write_certificate(path: Path) -> Path:
    """A self-signed certificate for :data:`EXIT_IP_HOST`, its key in the same file."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, EXIT_IP_HOST)])
    now = datetime.datetime.now(datetime.UTC)
    day = datetime.timedelta(days=1)
    signer = key.public_key()
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(signer)
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - day)
        .not_valid_after(now + day)
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(EXIT_IP_HOST)]), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(signer), critical=False)
        .sign(key, hashes.SHA256())
    )
    path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        + certificate.public_bytes(serialization.Encoding.PEM)
    )
    return path
