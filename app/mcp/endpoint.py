"""/mcp: what stands between the network and the MCP SDK.

Each POST is one request with one short JSON answer: no sessions, no GET
stream, no subscriptions, so nothing is held open and the service still
sleeps when idle. In order: Host, Origin, method, rate limit, bearer token,
body shape, the tool's scopes; only then the SDK."""

import json
import logging
import re
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import urlsplit

import anyio
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers
from starlette.exceptions import HTTPException
from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import Settings
from app.db import get_sessionmaker
from app.deps import client_ip, get_fetcher, get_limiter
from app.errors import describe_db_error
from app.mcp.server import ACCESS_KEY, CONTEXT_KEY, build_server
from app.mcp.tools import Tool, ToolContext, find_tool, permission_needed
from app.services.oauth import Access, check_access, looks_like_access_token, offered_scopes
from app.services.ratelimit import Limit

log = logging.getLogger(__name__)

# Well-formed tokens we don't know: the only refusals that cost a lookup, and
# what guessing looks like. An app's first call (no token) never counts: AI
# companies call from a few shared addresses, and one person's broken app
# must not lock everyone else's out.
BAD_TOKEN_PER_IP = Limit("mcp-bad-token-ip", 120, 60)
# Every request, tool call or not.
REQUESTS_PER_USER = Limit("mcp-requests", 300, 60)
# Lookups take up to about 10 s; nothing else comes near this.
MAX_SECONDS = 30
_BEARER = re.compile(r"[Bb][Ee][Aa][Rr][Ee][Rr] +([A-Za-z0-9._~+/=-]{1,200}) *")


def rpc_error(status: int, code: int, message: str, headers: dict[str, str]) -> Response:
    return JSONResponse(
        {"jsonrpc": "2.0", "id": None, "error": {"code": code, "message": message}},
        status_code=status,
        headers=headers,
    )


class Transport:
    """What every endpoint here shares: one JSON-RPC message in, one JSON
    answer out, through the SDK."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.manager: StreamableHTTPSessionManager | None = None
        # The SDK's log lines can quote what clients send; ours never do.
        logging.getLogger("mcp").setLevel(logging.CRITICAL + 1)

    def server(self, limiter: anyio.CapacityLimiter) -> Server[Any]:
        raise NotImplementedError

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        raise NotImplementedError

    @asynccontextmanager
    async def run(self, limiter: anyio.CapacityLimiter) -> AsyncIterator[None]:
        """One manager per start of the app (it can't be restarted). `limiter`
        holds how many tools run at once, over every endpoint."""
        manager = StreamableHTTPSessionManager(
            self.server(limiter),
            json_response=True,
            stateless=True,
            max_request_body_size=self.settings.max_body_bytes,
        )
        async with manager.run():
            self.manager = manager
            try:
                yield
            finally:
                self.manager = None

    async def _message(
        self, request: Request, cors: dict[str, str]
    ) -> tuple[bytes, dict[str, Any]] | Response:
        """The body and the one message in it, or why it was refused."""
        try:
            body = await request.body()
        except HTTPException as exc:
            return rpc_error(
                exc.status_code, -32600, str(exc.detail), {**cors, **(exc.headers or {})}
            )
        try:
            message = json.loads(body)
        except ValueError, RecursionError:
            return rpc_error(400, -32700, "Parse error", cors)
        if not isinstance(message, dict):
            return rpc_error(400, -32600, "Send one JSON-RPC message", cors)
        if message.get("method") == "subscriptions/listen":
            return rpc_error(404, -32601, "Method not found", cors)
        return body, message

    async def _serve(
        self, scope: Scope, body: bytes, receive: Receive, send: Send, cors: dict[str, str]
    ) -> Response | None:
        if self.manager is None:
            return rpc_error(503, -32000, "Starting up", {"Retry-After": "5", **cors})
        sent = False
        delivered = False

        async def replay() -> Message:
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        async def send_with_cors(message: Message) -> None:
            nonlocal sent
            if message["type"] == "http.response.start":
                sent = True
                extra = [(k.lower().encode(), v.encode()) for k, v in cors.items()]
                extra.append((b"cache-control", b"no-store"))
                message["headers"] = [
                    (k, v) for k, v in message.get("headers", []) if k.lower() != b"cache-control"
                ] + extra
            await send(message)

        with anyio.move_on_after(MAX_SECONDS):
            await self.manager.handle_request(scope, replay, send_with_cors)
        if not sent:
            log.warning("mcp: a request ran past %d s and was dropped", MAX_SECONDS)
            return rpc_error(504, -32000, "That took too long. Please try again.", cors)
        return None


class MCPEndpoint(Transport):
    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self.host = urlsplit(settings.issuer).netloc
        self.metadata = f"{settings.issuer}/.well-known/oauth-protected-resource/mcp"
        self.scopes = offered_scopes(settings.dira_enabled)

    def server(self, limiter: anyio.CapacityLimiter) -> Server[Any]:
        return build_server(self.settings, limiter)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        headers = Headers(scope=scope)
        origin = headers.get("origin")
        if headers.get("host") != self.host:
            await Response(status_code=421)(scope, receive, send)
            return
        if origin is not None and origin not in self.settings.mcp_origins:
            await rpc_error(403, -32600, "Origin not allowed", {})(scope, receive, send)
            return
        cors = self._cors(origin)
        if scope["method"] == "OPTIONS" and origin is not None:
            await Response(status_code=204, headers=cors)(scope, receive, send)
            return
        if scope["method"] != "POST":
            # No GET stream to listen on, and no session to DELETE.
            await Response(status_code=405, headers={"Allow": "POST", **cors})(scope, receive, send)
            return
        try:
            answer = await self._refuse_or_serve(scope, headers, receive, send, cors)
        except ClientDisconnect:
            return
        except (DBAPIError, PoolTimeout) as exc:
            # Outside FastAPI's handlers: without this the server would log
            # the whole traceback, message included.
            log.error("database error on /mcp: %s", describe_db_error(exc))
            answer = rpc_error(503, -32000, "Please try again.", {"Retry-After": "5", **cors})
        if answer is not None:
            await answer(scope, receive, send)

    async def _refuse_or_serve(
        self, scope: Scope, headers: Headers, receive: Receive, send: Send, cors: dict[str, str]
    ) -> Response | None:
        request = Request(scope, receive)
        limiter = get_limiter(request)
        ip = client_ip(request)
        token = _bearer(headers)
        access = None
        if token is not None:
            access = await run_in_threadpool(
                check_access, get_sessionmaker(request), self.settings.mcp_resource, token
            )
            if access is None and not limiter.hit(BAD_TOKEN_PER_IP, ip):
                return rpc_error(429, -32000, "Too many requests", {"Retry-After": "60", **cors})
        if access is None:
            return self._unauthorized("authorization" in headers, cors)
        if not limiter.hit(REQUESTS_PER_USER, str(access.user_id)):
            return rpc_error(429, -32000, "Too many requests", {"Retry-After": "60", **cors})

        read = await self._message(request, cors)
        if isinstance(read, Response):
            return read
        body, message = read
        tool = _called(message, dira=self.settings.dira_enabled)
        if tool is not None and (missing := tool.scopes - access.scopes):
            return self._forbidden(missing, access, cors)

        scope[ACCESS_KEY] = access
        scope[CONTEXT_KEY] = ToolContext(
            sessions=get_sessionmaker(request),
            fetcher=get_fetcher(request),
            limiter=limiter,
            user_id=access.user_id,
            counting=self.settings.daily_counts_enabled,
        )
        return await self._serve(scope, body, receive, send, cors)

    def _cors(self, origin: str | None) -> dict[str, str]:
        """For the few allowed web pages. No cookies are ever read here, so
        none are allowed either."""
        if origin is None:
            return {}
        return {
            "Access-Control-Allow-Origin": origin,
            "Vary": "Origin",
            "Access-Control-Allow-Methods": "POST",
            "Access-Control-Allow-Headers": (
                "authorization, content-type, accept, mcp-protocol-version, mcp-method, mcp-name"
            ),
            "Access-Control-Expose-Headers": "WWW-Authenticate",
            "Access-Control-Max-Age": "600",
        }

    def _unauthorized(self, sent_one: bool, cors: dict[str, str]) -> Response:
        parts = [f'resource_metadata="{self.metadata}"', f'scope="{" ".join(self.scopes)}"']
        if sent_one:
            parts.insert(0, 'error="invalid_token"')
        challenge = {"WWW-Authenticate": "Bearer " + ", ".join(parts), **cors}
        return rpc_error(401, -32000, "Sign in to connect.", challenge)

    def _forbidden(self, missing: frozenset[str], access: Access, cors: dict[str, str]) -> Response:
        """Asks for what's missing and for what it has: a new connection replaces
        the old one, so asking for the new permission alone would take the
        others away."""
        needed = [s for s in self.scopes if s in missing | access.scopes]
        told = permission_needed(missing)
        challenge = (
            f'Bearer error="insufficient_scope", scope="{" ".join(needed)}", '
            f'resource_metadata="{self.metadata}", '
            f'error_description="{told}"'
        )
        return rpc_error(403, -32000, told, {"WWW-Authenticate": challenge, **cors})


def _bearer(headers: Headers) -> str | None:
    """The one token in the one Authorization header, if it looks like ours."""
    values = headers.getlist("authorization")
    match = _BEARER.fullmatch(values[0]) if len(values) == 1 else None
    return match[1] if match and looks_like_access_token(match[1]) else None


def _called(message: dict[str, Any], *, dira: bool) -> Tool | None:
    params = message.get("params")
    if message.get("method") != "tools/call" or not isinstance(params, dict):
        return None
    name = params.get("name")
    return find_tool(name, dira=dira) if isinstance(name, str) else None


class MCPRoute:
    """Sends each endpoint its own path and everything else on to the app."""

    def __init__(self, app: ASGIApp, *, endpoints: Mapping[str, Transport]) -> None:
        self.app = app
        self.endpoints = endpoints

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        endpoint = self.endpoints.get(scope["path"]) if scope["type"] == "http" else None
        await (endpoint or self.app)(scope, receive, send)
