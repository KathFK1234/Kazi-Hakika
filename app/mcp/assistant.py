"""What the site's own chats call, from the visitor's browser.

A chat runs in the browser and answers with the visitor's own AI account; no
model is ever called from here. SameOriginMiddleware has already refused other
sites' pages. Nothing that is asked or found is logged.

/api/assistant/public/mcp: the two public tools, for the chat on /ask. Nobody
signs in, so everything is counted by address, on the same counters as the
public pages (/api/board, /api/check): the chat is no way around their limits.

/api/assistant/mcp: the same and the tracker's tools, for the person signed in
to the site: the same session cookie and CSRF header as the tracker's own
pages, the same rows and rules. Not the connector's OAuth."""

import hashlib
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from functools import partial
from typing import Any

import anyio
import anyio.to_thread
import mcp_types as types
from fastapi import HTTPException, status
from mcp.server.context import ServerRequestContext
from mcp.server.lowlevel import Server
from mcp.shared.exceptions import MCPError
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect, Request
from starlette.responses import Response
from starlette.types import Receive, Scope, Send

from app.db import get_sessionmaker
from app.deps import Auth, client_ip, get_fetcher, get_limiter, optional_auth, require_auth
from app.errors import describe_db_error
from app.mcp.endpoint import REQUESTS_PER_USER, Transport, rpc_error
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
    CALLS_PER_USER,
    CALLS_PER_USER_DAY,
    NOTICE,
    TOOLS,
    AddArgs,
    CallContext,
    CheckArgs,
    GetArgs,
    ListArgs,
    SearchArgs,
    Tool,
    ToolContext,
    UpcomingArgs,
    UpdateArgs,
    VisitorContext,
    Write,
    adding,
    application,
    check_job,
    get_application,
    list_applications,
    search_board,
    upcoming_deadlines,
    updating,
)
from app.models import AssistantWrite
from app.routers.board import BOARD_READ_PER_IP
from app.services import metrics
from app.services.digest import eat_date, today_eat
from app.services.ratelimit import Limit
from app.services.verify import parse_link

log = logging.getLogger(__name__)

PUBLIC_PATH = "/api/assistant/public/mcp"
PRIVATE_PATH = "/api/assistant/mcp"
# AI Connect gives each call a key of its own; copies of one call share it.
KEY_META = "app.tensorpass/idempotencyKey"
# Opening a chat page is 2 requests, a question about 1 to 4 more, and in Kenya
# hundreds of phones can share one address: this is room for about 100 people
# opening it and asking in one minute. What costs something has its own limit.
REQUESTS_PER_IP = Limit("assistant-requests-ip", 600, 60)
# More than this and a model's context fills with one answer.
MAX_RESULT_BYTES = 20_000
MAX_EVENTS = 20
# Fields the shared tools leave undescribed: a model reads nothing but these.
DESCRIPTIONS = {
    "location": "A place in the role's location, such as Nairobi. Leave out for anywhere.",
    "remote": "true for remote roles only, false for on-site only. Leave out for both.",
    "due_within_days": "Only roles whose deadline is within this many days. Leave out for all.",
    "verified_only": "true for only verified roles: the automatic checks passed, or a "
    "moderator checked it and said why.",
    "sort": "By deadline, soonest first, or by what changed last.",
    "role_title": "The job's title, as the ad gives it.",
    "company_name": "The company that is hiring.",
    "stage": "How far the application is.",
    "salary_note": "The pay, in the ad's words or the person's.",
    "application_id": "The id from list_applications.",
}
# The answer guard in the visitor's browser lets an answer link to any web
# address, and name any email address, that is a whole field of a result.
_WEB = re.compile(r"https?://", re.IGNORECASE)


def _is_address(value: str) -> bool:
    """In one pass: one pattern for both took ever longer over a long note full of @."""
    value = value.strip()
    if _WEB.match(value):
        return True
    return "@" in value[1:-1] and len(value.split(maxsplit=1)) == 1


def plain(value: Any, *, links: frozenset[str] = frozenset({"job_url"}), key: str = "") -> Any:
    """The same data, where only the fields in `links` can become a link: a
    title that is an address goes in quotes, which makes it text."""
    if isinstance(value, dict):
        return {k: plain(v, links=links, key=k) for k, v in value.items()}
    if isinstance(value, list):
        return [plain(v, links=links, key=key) for v in value]
    if isinstance(value, str) and key not in links and _is_address(value):
        return f'"{value.strip()}"'
    return value


def framed(result: dict[str, Any]) -> dict[str, Any]:
    """What goes to the browser. The model has no calendar: without the date
    it would guess what "this week" is."""
    return {"notice": NOTICE, "today": today_eat().isoformat(), **result}


def fitted(result: dict[str, Any], rows: str, offset: int) -> dict[str, Any]:
    """As many rows as fit; next_offset says where the rest start."""
    room = MAX_RESULT_BYTES - len(compact(framed({**result, rows: []})).encode()) - 20
    kept: list[Any] = []
    for row in result[rows]:
        room -= len(compact(row).encode()) + 1
        if room < 0:
            return {**result, rows: kept, "next_offset": offset + len(kept)}
        kept.append(row)
    return result


# Of a role found, what no answer needs. The visitor's AI reads all of a result
# before it writes a word, and these were 4 of every 10 characters. The checks
# that didn't pass stay, and so does all that the page itself reads. When it was
# posted goes as a day: "what is new this week?" needs no more.
NOT_FOR_ANSWERS = frozenset({"id", "posted_by", "created_at", "checked_at", "passed"})


def _search(
    ctx: CallContext, args: SearchArgs, *, without: frozenset[str] = frozenset()
) -> dict[str, Any]:
    ctx.limit(BOARD_READ_PER_IP)
    found = plain(search_board(ctx, args))
    if without:
        for role in found["roles"]:
            role["posted_on"] = eat_date(datetime.fromisoformat(role["created_at"])).isoformat()
            for field in without:
                del role[field]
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


PUBLIC_TOOLS = {
    t.name: t
    for t in (
        _tool("search_board", partial(_search, without=NOT_FOR_ANSWERS)),
        _tool("check_job", _check),
    )
}


@dataclass(frozen=True)
class ChatContext(ToolContext):
    """The person signed in, and the key of the call they made."""

    key: str | None = None
    page_guards_links = True


def _list(ctx: ToolContext, args: ListArgs) -> dict[str, Any]:
    found = plain(list_applications(ctx, args))
    if not found["total"]:
        filtered = args.stage is not None or args.due_within_days is not None
        found["message"] = (
            "No role in the tracker matches this." if filtered else "The tracker is empty."
        )
    return fitted(found, "applications", args.offset)


def _upcoming(ctx: ToolContext, args: UpcomingArgs) -> dict[str, Any]:
    found = fitted(plain(upcoming_deadlines(ctx, args)), "applications", 0)
    if found.pop("next_offset", None) is not None:
        found["message"] = "Not all are here. list_applications has the rest."
    elif not found["total"]:
        found["message"] = "No role in the tracker has a deadline in these days."
    return found


def _shown(result: dict[str, Any]) -> dict[str, Any]:
    shown: dict[str, Any] = plain(result)
    # Years of stage changes would fill the answer; the newest say where it is.
    shown["application"]["events"] = shown["application"]["events"][-MAX_EVENTS:]
    return shown


def _once(ctx: ChatContext, tool: str, args: BaseModel, write: Write) -> dict[str, Any]:
    """The write, the first time this call arrives; its result, every time.

    A browser can send one approved call several times within milliseconds. The
    key goes in first, in the write's own transaction: a copy waits for that,
    finds the key taken and only reads. If the write fails, the key goes too."""
    if not ctx.key:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail="Nothing was changed: this call came without its key.",
        )
    asked = f"{tool} {args.model_dump_json(exclude_unset=True)}"
    row = {"user_id": ctx.user_id, "key_hash": _sha256(ctx.key)}
    mine = (AssistantWrite.user_id == ctx.user_id, AssistantWrite.key_hash == row["key_hash"])
    with ctx.user_db() as db:
        new = db.scalar(
            insert(AssistantWrite)
            .values(**row, call_hash=_sha256(asked))
            .on_conflict_do_nothing()
            .returning(AssistantWrite.key_hash)
        )
        if new is None:
            first = db.execute(
                select(AssistantWrite.call_hash, AssistantWrite.application_id).where(*mine)
            ).one()
            if first.call_hash != _sha256(asked):
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    detail="Nothing was changed: this call's key was used for another change.",
                )
            if first.application_id is None:
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    detail="That was already done, and the role has been deleted since.",
                )
            return _shown(application(db, ctx.user_id, first.application_id))
        app_id = write(db)
        db.execute(update(AssistantWrite).where(*mine).values(application_id=app_id))
        db.commit()
        return _shown(application(db, ctx.user_id, app_id))


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _add(ctx: ChatContext, args: AddArgs) -> dict[str, Any]:
    return _once(ctx, "add_application", args, adding(ctx, args))


def _update(ctx: ChatContext, args: UpdateArgs) -> dict[str, Any]:
    return _once(ctx, "update_application", args, updating(ctx, args))


def _get(ctx: ToolContext, args: GetArgs) -> dict[str, Any]:
    return _shown(get_application(ctx, args))


# Not here: sharing to the board, which others see, and everything of Dira's.
PRIVATE_TOOLS = {
    t.name: t
    for t in (
        _tool("list_applications", _list),
        _tool("get_application", _get),
        _tool("upcoming_deadlines", _upcoming),
        _tool("add_application", _add),
        _tool("update_application", _update),
        _tool("search_board", _search),
        _tool("check_job", _check),
    )
}


def described(tool: Tool) -> dict[str, Any]:
    schema = input_schema(tool)
    for name, field in schema["properties"].items():
        if "description" not in field:
            field["description"] = DESCRIPTIONS[name]
    return schema


def run_for_chat(
    tool: Tool, ctx: CallContext, arguments: Any, limits: tuple[Limit, ...] = ()
) -> types.CallToolResult:
    """One call, in a worker thread. The answer is JSON and nothing else, with
    the notice as a field: the browser reads links from it only then."""
    result = attempt(tool, ctx, arguments, limits)
    if isinstance(result, types.CallToolResult):
        return result
    if tool.counts_as:
        metrics.count(ctx.counting, ctx.sessions, tool.counts_as)
    return text_result(compact(framed(result)))


def build_chat_server(
    tools: dict[str, Tool], limiter: anyio.CapacityLimiter, limits: tuple[Limit, ...] = ()
) -> Server[Any]:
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
        caller: CallContext = ctx.request.scope[CONTEXT_KEY]
        if isinstance(caller, ChatContext):
            key = (params.meta or {}).get(KEY_META)
            caller = replace(caller, key=key if isinstance(key, str) else None)
        return await anyio.to_thread.run_sync(
            partial(run_for_chat, tool, caller, params.arguments, limits), limiter=limiter
        )

    return Server(
        "kazi-hakika-ask",
        version=VERSION,
        instructions=NOTICE,
        get_tool_input_schema=schemas.get,
        on_list_tools=on_list_tools,
        on_call_tool=on_call_tool,
    )


class ChatEndpoint(Transport):
    """One POST, one JSON answer. Who may call is each chat's own."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["method"] != "POST":
            # No GET stream to listen on, and no session to DELETE.
            await Response(status_code=405, headers={"Allow": "POST"})(scope, receive, send)
            return
        request = Request(scope, receive)
        try:
            caller = await self.caller(request)
            read = await self._message(request, {})
            if isinstance(read, Response):
                answer: Response | None = read
            else:
                scope[CONTEXT_KEY] = caller
                answer = await self._serve(scope, read[0], receive, send, {})
        except ClientDisconnect:
            return
        except HTTPException as exc:
            answer = rpc_error(exc.status_code, -32000, str(exc.detail), dict(exc.headers or {}))
        except (DBAPIError, PoolTimeout) as exc:
            log.error("database error on the assistant: %s", describe_db_error(exc))
            answer = rpc_error(503, -32000, "Please try again.", {"Retry-After": "5"})
        if answer is not None:
            await answer(scope, receive, send)

    async def caller(self, request: Request) -> CallContext:
        """Who is calling, or an HTTPException."""
        raise NotImplementedError

    def _within(self, request: Request, limit: Limit, key: str) -> None:
        limiter = get_limiter(request)
        if not limiter.hit(limit, key):
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests",
                headers={"Retry-After": str(limiter.retry_after(limit, key))},
            )


class PublicAssistant(ChatEndpoint):
    def server(self, limiter: anyio.CapacityLimiter) -> Server[Any]:
        return build_chat_server(PUBLIC_TOOLS, limiter)

    async def caller(self, request: Request) -> CallContext:
        address = client_ip(request)
        self._within(request, REQUESTS_PER_IP, address)
        return VisitorContext(
            sessions=get_sessionmaker(request),
            fetcher=get_fetcher(request),
            limiter=get_limiter(request),
            address=address,
            counting=self.settings.daily_counts_enabled,
        )


class PrivateAssistant(ChatEndpoint):
    # The same counters as the connector: one allowance for each person.
    LIMITS = (CALLS_PER_USER, CALLS_PER_USER_DAY)

    def server(self, limiter: anyio.CapacityLimiter) -> Server[Any]:
        return build_chat_server(PRIVATE_TOOLS, limiter, self.LIMITS)

    async def caller(self, request: Request) -> CallContext:
        auth = await run_in_threadpool(_signed_in, request)
        self._within(request, REQUESTS_PER_USER, str(auth.user_id))
        return ChatContext(
            sessions=get_sessionmaker(request),
            fetcher=get_fetcher(request),
            limiter=get_limiter(request),
            user_id=auth.user_id,
            counting=self.settings.daily_counts_enabled,
        )


def _signed_in(request: Request) -> Auth:
    """As on every page of the tracker: the session cookie and its CSRF token."""
    with get_sessionmaker(request)() as db:
        return require_auth(request, optional_auth(request, db))
