"""The reader's HTTPS transport for mdq's resolver (R5.4). Used only by an explicit Refresh, never on open.

mdq makes every decision (sources-and-permissions.md section 4): it asks this transport to resolve a host, checks
every address it gets back against the policy (no loopback, private, link-local, metadata... addresses), picks one,
and asks for one GET to exactly that address. This module just does what it is told, carefully:

- `{"op": "resolve", "host"}` -> `{"addresses": [...]}`: the system resolver (getaddrinfo), every address it gives.
- `{"op": "get", "url", "address", "headers", "timeout_ms", "max_bytes"}` -> `{"status", "headers", "body", "peer",
  "elapsed_ms"}`: connects to `address` itself (never resolves the name again, so DNS rebinding cannot swap the
  destination), TLS with the URL's host name for SNI and certificate checking (the operating system's trust store,
  via truststore), HTTP/1.1 GET, no redirects followed (mdq decides about a Location), no compression, at most
  `max_bytes` + 1 bytes read (mdq reports the oversize), within `timeout_ms` overall. `peer` is the address the
  socket is really connected to; mdq checks it is the one it asked for.

No proxy: a proxy would make the connection itself, so the pinned address could not be checked. Errors are raised
as exceptions; mdq reports only their class name (never a message that could carry a URL or a body).
"""
from __future__ import annotations

import http.client
import socket
import ssl
import time
from collections.abc import Callable, Mapping
from urllib.parse import urlsplit

__all__ = ["HttpsTransport", "TransportFailed"]

CHUNK = 64 * 1024


class TransportFailed(Exception):
    """A request the transport refuses to make (not https, malformed request) or could not finish in time."""


def _trust_store_context() -> ssl.SSLContext:
    import truststore

    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


class _PinnedConnection(http.client.HTTPSConnection):
    """HTTPS to one already-resolved address; the URL's host is used for SNI, the certificate and `Host`."""

    def __init__(self, host: str, port: int, address: str, timeout: float, context: ssl.SSLContext):
        super().__init__(host, port, timeout=timeout, context=context)
        self._address = address
        self._ctx = context

    def connect(self) -> None:
        sock = socket.create_connection((self._address, self.port), self.timeout)
        try:
            self.sock = self._ctx.wrap_socket(sock, server_hostname=self.host)
        except BaseException:
            sock.close()
            raise


class HttpsTransport:
    """A callable for `mdq.test_source(transport=...)`. `context`: the TLS context (default: the operating system's
    trust store); `resolver`: `getaddrinfo`-like, for tests."""

    def __init__(self, *, context: ssl.SSLContext | None = None,
                 resolver: Callable[..., list] = socket.getaddrinfo):
        self._context = context
        self._resolve = resolver

    @property
    def context(self) -> ssl.SSLContext:
        if self._context is None:
            self._context = _trust_store_context()
        return self._context

    def __call__(self, request: Mapping[str, object]) -> dict[str, object]:
        op = request.get("op")
        if op == "resolve":
            return {"addresses": self.resolve(str(request["host"]))}
        if op == "get":
            return self.get(request)
        raise TransportFailed("unknown operation")

    def resolve(self, host: str) -> list[str]:
        seen: dict[str, None] = {}
        for _family, _type, _proto, _canon, sockaddr in self._resolve(host, 443, type=socket.SOCK_STREAM):
            seen.setdefault(str(sockaddr[0]).split("%")[0], None)  # an IPv6 zone id is not part of the address
        return list(seen)

    def get(self, request: Mapping[str, object]) -> dict[str, object]:
        url = str(request["url"])
        address = str(request["address"])
        headers = request.get("headers") or {}
        timeout_ms = request["timeout_ms"]
        max_bytes = request["max_bytes"]
        if not isinstance(headers, Mapping) or not isinstance(timeout_ms, int) or not isinstance(max_bytes, int):
            raise TransportFailed("malformed request")
        parts = urlsplit(url)
        if parts.scheme != "https" or not parts.hostname:
            raise TransportFailed("only https")
        target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        started = time.monotonic()
        deadline = started + timeout_ms / 1000
        conn = _PinnedConnection(parts.hostname, parts.port or 443, address, timeout_ms / 1000, self.context)
        try:
            conn.connect()
            peer = str(conn.sock.getpeername()[0]).split("%")[0]  # before the response closes the socket
            conn.putrequest("GET", target, skip_accept_encoding=True)
            conn.putheader("Accept-Encoding", "identity")
            conn.putheader("Connection", "close")
            for name, value in headers.items():
                conn.putheader(str(name), str(value))
            conn.endheaders()
            response = conn.getresponse()
            body = bytearray()
            while len(body) <= max_bytes:
                if time.monotonic() > deadline:
                    raise TransportFailed("time limit")
                chunk = response.read(min(CHUNK, max_bytes + 1 - len(body)))
                if not chunk:
                    break
                body += chunk
            return {
                "status": response.status,
                "headers": {k.lower(): v for k, v in response.getheaders()},
                "body": bytes(body),
                "peer": peer,
                "elapsed_ms": int((time.monotonic() - started) * 1000),
            }
        finally:
            conn.close()
