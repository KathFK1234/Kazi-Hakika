"""/api/assistant/public/mcp: the two public tools, for the chat on /ask.

The chat runs in the visitor's browser and answers with the visitor's own AI
account; no model is ever called from here. Nobody signs in, so everything is
counted by address, on the same counters as the public pages (/api/board,
/api/check): the chat is no way around their limits. SameOriginMiddleware has
already refused other sites' pages. Nothing that is asked or found is logged."""

import logging
import re
from collections.abc import Callable
from dataclasses import replace
from functools import partial
from typing import Any

import anyio
import anyio.to_thread
import mcp_types as types
from mcp.server.context import ServerRequestContext
from mcp.server.lowlevel import Server
from mcp.shared.exceptions import MCPError
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from starlette.requests import ClientDisconnect, Request
from starlette.responses import Response
from starlette.types import Receive, Scope, Send

from app.db import get_sessionmaker
from app.deps import client_ip, get_fetcher, get_limiter
from app.errors import describe_db_error
from app.mcp.endpoint import Transport, rpc_error
from app.mcp.server import (
    CONTEXT_KEY,
    VERSION,
    attempt,
    compact,
    input_schema,
    listed,
    text_result,
)
from app.mcp.tools import (
    NOTICE,
    TOOLS,
    CallContext,
    CheckArgs,
    SearchArgs,
    Tool,
    VisitorContext,
    check_job,
    search_board,
)
from app.routers.board import BOARD_READ_PER_IP
from app.services import metrics
from app.services.ratelimit import Limit
from app.services.verify import parse_link

log = logging.getLogger(__name__)

PUBLIC_PATH = "/api/assistant/public/mcp"
# One question is about 2 to 6 requests (the first also opens the connection),
# and in Kenya hundreds of phones can share one address: this is room for
# about 100 questions a minute. What costs something has its own limit.
REQUESTS_PER_IP = Limit("assistant-requests-ip", 600, 60)
# More than this and a model's context fills with one answer.
MAX_RESULT_BYTES = 20_000
# Fields the shared tools leave undescribed: a model reads nothing but these.
DESCRIPTIONS = {
    "location": "A place in the role's location, such as Nairobi. Leave out for anywhere.",
    "remote": "true for remote roles only, false for on-site only. Leave out for both.",
    "due_within_days": "Only roles whose deadline is within this many days. Leave out for all.",
    "verified_only": "true for only the roles that passed every check.",
}
# The answer guard in the visitor's browser lets an answer link to any web
# address, and name any email address, that is a whole field of a result.
_ADDRESS = re.compile(r"\s*(?:https?://.*|\S+@\S+)\s*", re.IGNORECASE | re.DOTALL)


def plain(value: Any, *, links: frozenset[str] = frozenset({"job_url"}), key: str = "") -> Any:
    """The same data, where only the fields in `links` can become a link: a
    title that is an address goes in quotes, which makes it text."""
    if isinstance(value, dict):
        return {k: plain(v, links=links, key=k) for k, v in value.items()}
    if isinstance(value, list):
        return [plain(v, links=links, key=key) for v in value]
    if isinstance(value, str) and key not in links and _ADDRESS.fullmatch(value):
        return f'"{value.strip()}"'
    return value


def fitted(result: dict[str, Any], rows: str, offset: int) -> dict[str, Any]:
    """As many rows as fit; next_offset says where the rest start."""
    room = MAX_RESULT_BYTES - len(compact({"notice": NOTICE, **result, rows: []}).encode()) - 20
    kept: list[Any] = []
    for row in result[rows]:
        room -= len(compact(row).encode()) + 1
        if room < 0:
            return {**result, rows: kept, "next_offset": offset + len(kept)}
        kept.append(row)
    return result


def _search(ctx: CallContext, args: SearchArgs) -> dict[str, Any]:
    ctx.limit(BOARD_READ_PER_IP)
    found = plain(search_board(ctx, args))
    if not found["total"]:
        filtered = args.model_dump(exclude_defaults=True, exclude={"offset", "limit"})
        found["message"] = (
            "No open role on the board matches this search."
            if filtered
            else "The board has no open roles right now."
        )
    return fitted(found, "roles", args.offset)


def _check(ctx: CallContext, args: CheckArgs) -> dict[str, Any]:
    result = check_job(ctx, args)
    # The site's name only, never the address: a whole address in a result
    # becomes a link in the answer, and this one may be a scam's.
    link = parse_link(args.url) if args.url else None
    return {"checked_site": link.host if link else None, **plain(result)}


def _tool(name: str, run: Callable[[Any, Any], dict[str, Any]]) -> Tool:
    return replace(TOOLS[name], run=run)


PUBLIC_TOOLS = {t.name: t for t in (_tool("search_board", _search), _tool("check_job", _check))}


def described(tool: Tool) -> dict[str, Any]:
    schema = input_schema(tool)
    for name, field in schema["properties"].items():
        if "description" not in field:
            field["description"] = DESCRIPTIONS[name]
    return schema


def run_for_visitor(tool: Tool, ctx: CallContext, arguments: Any) -> types.CallToolResult:
    """One call, in a worker thread. The answer is JSON and nothing else, with
    the notice as a field: the browser reads links from it only then."""
    result = attempt(tool, ctx, arguments, ())
    if isinstance(result, types.CallToolResult):
        return result
    if tool.counts_as:
        metrics.count(ctx.counting, ctx.sessions, tool.counts_as)
    return text_result(compact({"notice": NOTICE, **result}))


def build_chat_server(tools: dict[str, Tool], limiter: anyio.CapacityLimiter) -> Server[Any]:
    listing = types.ListToolsResult(tools=[listed(t, described(t)) for t in tools.values()])
    schemas = {t.name: t.input_schema for t in listing.tools}

    async def on_list_tools(
        ctx: ServerRequestContext[Any], params: types.PaginatedRequestParams | None
    ) -> types.ListToolsResult:
        return listing

    async def on_call_tool(
        ctx: ServerRequestContext[Any], params: types.CallToolRequestParams
    ) -> types.CallToolResult:
        tool = tools.get(params.name)
        if tool is None:
            raise MCPError(code=types.INVALID_PARAMS, message="Unknown tool")
        if ctx.request is None:
            raise MCPError(code=types.INVALID_REQUEST, message="No request")
        return await anyio.to_thread.run_sync(
            partial(run_for_visitor, tool, ctx.request.scope[CONTEXT_KEY], params.arguments),
            limiter=limiter,
        )

    return Server(
        "kazi-hakika-ask",
        version=VERSION,
        instructions=NOTICE,
        get_tool_input_schema=schemas.get,
        on_list_tools=on_list_tools,
        on_call_tool=on_call_tool,
    )


class PublicAssistant(Transport):
    def server(self, limiter: anyio.CapacityLimiter) -> Server[Any]:
        return build_chat_server(PUBLIC_TOOLS, limiter)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["method"] != "POST":
            # No GET stream to listen on, and no session to DELETE.
            await Response(status_code=405, headers={"Allow": "POST"})(scope, receive, send)
            return
        try:
            answer = await self._refuse_or_serve(scope, receive, send)
        except ClientDisconnect:
            return
        except (DBAPIError, PoolTimeout) as exc:
            log.error("database error on the assistant: %s", describe_db_error(exc))
            answer = rpc_error(503, -32000, "Please try again.", {"Retry-After": "5"})
        if answer is not None:
            await answer(scope, receive, send)

    async def _refuse_or_serve(self, scope: Scope, receive: Receive, send: Send) -> Response | None:
        request = Request(scope, receive)
        limiter = get_limiter(request)
        address = client_ip(request)
        if not limiter.hit(REQUESTS_PER_IP, address):
            wait = str(limiter.retry_after(REQUESTS_PER_IP, address))
            return rpc_error(429, -32000, "Too many requests", {"Retry-After": wait})
        read = await self._message(request, {})
        if isinstance(read, Response):
            return read
        scope[CONTEXT_KEY] = VisitorContext(
            sessions=get_sessionmaker(request),
            fetcher=get_fetcher(request),
            limiter=limiter,
            address=address,
            counting=self.settings.daily_counts_enabled,
        )
        return await self._serve(scope, read[0], receive, send, {})
