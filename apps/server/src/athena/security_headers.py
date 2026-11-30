"""Response headers that pages and API answers carry (pentest F2).

A pure ASGI middleware, not `BaseHTTPMiddleware`, so streamed bodies (zips, SSE, logs)
aren't buffered. A route that sets one of these itself (the share page's
`Referrer-Policy: no-referrer`, downloads' own `X-Content-Type-Options`) keeps its value.
Not covered: the HTTPS redirect (outermost) and Starlette's own 500 page.

No `Content-Security-Policy` or HSTS here: the static UI needs inline scripts, and HTTPS
is optional (docs/design/security.md).
"""

import contextlib

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

HEADERS = {
    "X-Content-Type-Options": "nosniff",
    # Athena's own pages are never framed by another site (clickjacking).
    "X-Frame-Options": "SAMEORIGIN",
    "Referrer-Policy": "same-origin",
}


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in HEADERS.items():
                    if name not in headers:
                        headers[name] = value
            await send(message)

        await self.app(scope, receive, with_headers)


# Routes anyone can reach without signing in. Their JSON bodies are a few hundred bytes, so a
# 3 MB one is an attack on memory, not a request. Signed-in routes (file text, assistant
# chat) and raw uploads are not limited here.
UNAUTHENTICATED_PREFIXES = ("/api/auth/", "/api/public/", "/api/automation/webhook/")
JSON_LIMIT = 64 * 1024


class _TooLarge(Exception):
    pass


class JsonBodyLimitMiddleware:
    """413 for a JSON body over JSON_LIMIT on an unauthenticated route (pentest G5)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith(UNAUTHENTICATED_PREFIXES):
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        if not headers.get("content-type", "").startswith("application/json"):
            await self.app(scope, receive, send)
            return
        reply = JSONResponse({"detail": "The request body is too large"}, status_code=413)
        declared = headers.get("content-length", "")
        if declared.isdigit() and int(declared) > JSON_LIMIT:
            await reply(scope, receive, send)
            return
        seen = 0
        exceeded = False
        replied = False

        async def limited() -> Message:
            nonlocal seen, exceeded
            message = await receive()
            if message["type"] == "http.request":
                seen += len(message.get("body", b""))
                if seen > JSON_LIMIT:
                    exceeded = True
                    raise _TooLarge
            return message

        async def tracked(message: Message) -> None:
            # The framework turns the exception above into its own 400: answer 413 instead.
            nonlocal replied
            if not exceeded:
                await send(message)
            elif not replied:
                replied = True
                await reply(scope, receive, send)

        with contextlib.suppress(_TooLarge):
            await self.app(scope, limited, tracked)
        if exceeded and not replied:
            await reply(scope, receive, send)
