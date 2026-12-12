"""Lock-down for the local server. Every request passes these checks, in this order:

1. Host header: must be 127.0.0.1:<port> or localhost:<port>. A web page on another site can make your browser
   resolve its own domain name to 127.0.0.1 ("DNS rebinding"); its requests then carry that domain as Host and
   are refused here.
2. Origin header (sent by browsers on cross-site requests): if present it must be this server's own origin.
3. Token: every /api request needs `X-MDQ-Token: <the per-launch token>`. Other local programs and other
   browser tabs don't know it.

Every response, including refusals, carries strict security headers (CSP, nosniff, no-referrer, no-store).
"""
from __future__ import annotations

import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from fastapi import Request, Response
from fastapi.responses import JSONResponse

__all__ = ["SECURITY_HEADERS", "TOKEN_HEADER", "Guard", "new_token"]

TOKEN_HEADER = "X-MDQ-Token"

# 'self' only: the page may load its own scripts, styles and images (R1.4) and nothing from anywhere else.
# `style-src-attr 'unsafe-inline'` lets table cells keep `style="text-align:..."`; the sanitiser allows no other
# style property, and inline <style> elements and scripts stay forbidden. `font-src 'self'`: KaTeX's bundled fonts
# (R3.5). `img-src blob:`: Mermaid diagrams are shown as images made by the page itself (R3.6); a document's own
# images can never use blob: (the sanitiser keeps only relative sources).
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; style-src-attr 'unsafe-inline'; img-src 'self' blob:; "
        "font-src 'self'; "
        "connect-src 'self'; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "Cross-Origin-Resource-Policy": "same-origin",
}


def new_token() -> str:
    """A fresh random token for one launch (256 bits)."""
    return secrets.token_urlsafe(32)


@dataclass(frozen=True)
class Guard:
    """The checks above, for one server: its port and its token."""

    port: int
    token: str

    @property
    def hosts(self) -> frozenset[str]:
        return frozenset({f"127.0.0.1:{self.port}", f"localhost:{self.port}"})

    @property
    def origins(self) -> frozenset[str]:
        return frozenset(f"http://{h}" for h in self.hosts)

    def refusal(self, request: Request) -> Response | None:
        """None if the request may proceed, otherwise the response that refuses it."""
        if request.headers.get("host", "") not in self.hosts:
            return _error(400, "MDQ_READER_BAD_HOST", "requests must be addressed to 127.0.0.1 or localhost")
        origin = request.headers.get("origin")
        if origin is not None and origin not in self.origins:
            return _error(403, "MDQ_READER_BAD_ORIGIN", "cross-site requests are not allowed")
        if request.url.path.startswith("/api/"):
            sent = request.headers.get(TOKEN_HEADER, "")
            # compare_digest takes the same time whether the first or the last character differs.
            if not secrets.compare_digest(sent.encode(), self.token.encode()):
                return _error(401, "MDQ_READER_BAD_TOKEN", f"missing or wrong {TOKEN_HEADER} header")
        return None

    async def middleware(self, request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        response = self.refusal(request) or await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)  # a route may set a stricter one (document files do)
        return response


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)
