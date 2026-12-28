"""Pure-ASGI middleware: security headers and the request body size cap."""

import asyncio
from time import monotonic

from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

CONSENT_PATH = "/oauth/authorize"

# What the chat on /ask connects to from the visitor's browser: OpenRouter and
# TensorPass (sign-in and answers), and the TensorPass app on the same phone.
# web/src/ask/connectSources.test.ts keeps this in step with the package.
ASSISTANT_SOURCES = (
    "https://openrouter.ai",
    "https://plan.tensorpass.app",
    *(f"ws://127.0.0.1:{port}" for port in range(47760, 47770)),
)

CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data:; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'none'; "
    "form-action 'self'; "
    "frame-ancestors 'none'"
)


def page_policy(*, assistant: bool) -> str:
    """The same for every page: the site is one page to the browser, so the
    policy of the first one opened is the one /ask gets."""
    if not assistant:
        return CSP
    return CSP.replace("connect-src 'self'", " ".join(["connect-src 'self'", *ASSISTANT_SOURCES]))


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp, *, hsts: bool, assistant: bool = False) -> None:
        self.app = app
        self.hsts = hsts
        self.policy = page_policy(assistant=assistant).encode()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                present = {k.lower() for k, _ in headers}
                extra: list[tuple[bytes, bytes]] = [
                    (b"content-security-policy", self.policy),
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"strict-origin-when-cross-origin"),
                    (b"x-frame-options", b"DENY"),
                    (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
                    (b"cross-origin-opener-policy", b"same-origin"),
                ]
                if scope["path"] == CONSENT_PATH:
                    # AI apps may open this page in a popup and wait for it to
                    # come back; same-origin would cut that link. It can't be
                    # framed, and its address (state, challenge) isn't shared.
                    extra = [
                        (k, v)
                        for k, v in extra
                        if k not in (b"cross-origin-opener-policy", b"referrer-policy")
                    ]
                    extra.append((b"cross-origin-opener-policy", b"unsafe-none"))
                    extra.append((b"referrer-policy", b"no-referrer"))
                elif scope["path"] == "/mcp" or scope["path"].startswith("/oauth/"):
                    extra.append((b"cache-control", b"no-store"))
                if scope["path"].startswith("/api/"):
                    # Private data must not linger in browser or shared caches
                    # (cybercafés, family phones), including back/forward.
                    extra.append((b"cache-control", b"no-store"))
                if self.hsts:
                    extra.append(
                        (b"strict-transport-security", b"max-age=63072000; includeSubDomains")
                    )
                headers.extend((k, v) for k, v in extra if k not in present)
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_headers)


class SameOriginMiddleware:
    """CSRF defence in depth for /api: state-changing requests must be JSON
    (a cross-site form can't send that without a CORS preflight, and CORS is
    closed) and, when the browser says where they came from, from our origin."""

    UNSAFE = frozenset({"POST", "PUT", "PATCH", "DELETE"})

    def __init__(self, app: ASGIApp, *, allowed_origins: frozenset[str]) -> None:
        self.app = app
        self.allowed = allowed_origins

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] == "http"
            and scope["method"] in self.UNSAFE
            and scope["path"].startswith("/api/")
        ):
            headers = {k.lower(): v for k, v in scope.get("headers", [])}
            origin = headers.get(b"origin")
            if origin is not None and origin.decode("latin-1") not in self.allowed:
                await _reject(send, 403, b'{"detail":"Cross-origin request refused"}')
                return
            has_body = headers.get(b"content-length", b"0") != b"0" or (
                b"transfer-encoding" in headers
            )
            content_type = headers.get(b"content-type", b"").split(b";")[0].strip()
            if has_body and content_type != b"application/json":
                await _reject(send, 415, b'{"detail":"Send JSON (application/json)"}')
                return
        await self.app(scope, receive, send)


class BodySizeLimitMiddleware:
    """Rejects bodies over the cap, whether or not Content-Length is honest,
    and bodies that take too long to arrive: the server takes 64 connections
    and can't sleep while one is open, so a trickle must not hold them."""

    def __init__(self, app: ASGIApp, *, max_bytes: int, max_seconds: float = 30) -> None:
        self.app = app
        self.max_bytes = max_bytes
        self.max_seconds = max_seconds

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        for key, value in scope.get("headers", []):
            if key == b"content-length":
                try:
                    declared = int(value)
                except ValueError:
                    await _reject(send, 400, b'{"detail":"Invalid Content-Length"}')
                    return
                if declared > self.max_bytes:
                    await _reject(send, 413, b'{"detail":"Request body too large"}')
                    return

        received = 0
        too_large = False
        too_slow = False
        complete = False
        deadline = monotonic() + self.max_seconds

        async def limited_receive() -> Message:
            nonlocal received, too_large, too_slow, complete
            if complete:
                # Only waiting to hear that the client has gone.
                return await receive()
            try:
                async with asyncio.timeout(max(deadline - monotonic(), 0)):
                    message = await receive()
            except TimeoutError:
                too_slow = True
                # Close it: a kept-alive connection would go on counting.
                raise HTTPException(
                    status_code=408,
                    detail="Request body too slow",
                    headers={"Connection": "close"},
                ) from None
            complete = not message.get("more_body", False)
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    too_large = True
                    # Raised inside the endpoint's body read, so the app's own
                    # exception handling turns it into a clean 413.
                    raise HTTPException(status_code=413, detail="Request body too large")
            return message

        response_started = False

        async def tracking_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except HTTPException:
            if response_started or not (too_large or too_slow):
                raise
            if too_slow:
                await _reject(send, 408, b'{"detail":"Request body too slow"}', close=True)
            else:
                await _reject(send, 413, b'{"detail":"Request body too large"}')


async def _reject(send: Send, status: int, body: bytes, *, close: bool = False) -> None:
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
                *([(b"connection", b"close")] if close else []),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})
