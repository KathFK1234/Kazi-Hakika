"""FastAPI entry point: API, built frontend and the MCP endpoint in one service."""

import html
import logging
import mimetypes
import re
import sys
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from anyio import CapacityLimiter
from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm.exc import StaleDataError
from starlette.datastructures import Headers
from starlette.requests import ClientDisconnect
from starlette.types import Scope

from app.config import Settings, get_settings
from app.errors import (
    database_error_handler,
    gone_handler,
    hung_up_handler,
    validation_error_handler,
)
from app.middleware import (
    BodySizeLimitMiddleware,
    SameOriginMiddleware,
    SecurityHeadersMiddleware,
)
from app.routers import (
    account,
    admin,
    applications,
    auth,
    board,
    checker,
    connections,
    context,
    dira,
    health,
    maps,
    meta,
    oauth,
    rules,
)
from app.services.ratelimit import RateLimiter

if TYPE_CHECKING:
    from app.mcp.endpoint import Transport

STATIC_DIR = Path(__file__).parent / "static"


def configure_logging(settings: Settings) -> None:
    # stdout: Railway shows stderr lines as errors.
    logging.basicConfig(
        level=settings.log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        stream=sys.stdout,
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    # Access logs carry query strings (reset tokens); keep them out of production logs.
    if settings.is_production:
        logging.getLogger("uvicorn.access").setLevel(logging.WARNING)


def create_app(settings: Settings | None = None, static_dir: Path = STATIC_DIR) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings)

    # Imported only when on: the MCP SDK costs start-up time and memory.
    endpoints: dict[str, Transport] = {}
    if settings.connector_enabled:
        from app.mcp.endpoint import MCPEndpoint

        endpoints["/mcp"] = MCPEndpoint(settings)
    if settings.assistant_enabled:
        from app.mcp import assistant

        endpoints[assistant.PUBLIC_PATH] = assistant.PublicAssistant(settings)
        if settings.tracker_chat:
            endpoints[assistant.PRIVATE_PATH] = assistant.PrivateAssistant(settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        if not endpoints:
            yield
            return
        from app.mcp.server import MAX_CONCURRENT_TOOLS

        # One for all of them: with everything on, still only so many tools at
        # once, and the pages keep the rest of the threads and connections.
        tools = CapacityLimiter(MAX_CONCURRENT_TOOLS)
        async with AsyncExitStack() as running:
            for endpoint in endpoints.values():
                await running.enter_async_context(endpoint.run(tools))
            yield

    app = FastAPI(
        lifespan=lifespan,
        title=settings.app_name,
        description=f"{settings.app_name}: {settings.app_tagline}",
        # No public schema browser in production.
        docs_url=None if settings.is_production else "/api/docs",
        redoc_url=None,
        openapi_url=None if settings.is_production else "/api/openapi.json",
    )
    app.state.settings = settings
    app.state.limiter = RateLimiter()
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(ClientDisconnect, hung_up_handler)
    app.add_exception_handler(StaleDataError, gone_handler)
    app.add_exception_handler(DBAPIError, database_error_handler)

    app.include_router(health.router)
    app.include_router(meta.router)
    app.include_router(auth.router)
    app.include_router(applications.router)
    app.include_router(account.router)
    app.include_router(board.router)
    app.include_router(admin.router)
    app.include_router(checker.router)
    app.include_router(dira.router)
    app.include_router(maps.router)
    app.include_router(connections.router)
    app.include_router(context.router)
    app.include_router(rules.router)
    if settings.connector_enabled:
        app.include_router(oauth.router)

    _mount_frontend(app, settings, static_dir)

    if endpoints:
        from app.mcp.endpoint import MCPRoute

        app.add_middleware(MCPRoute, endpoints=endpoints)
    # Outermost last: the size cap runs before anything reads the body.
    app.add_middleware(SameOriginMiddleware, allowed_origins=_allowed_origins(settings))
    app.add_middleware(
        SecurityHeadersMiddleware,
        hsts=settings.is_production,
        assistant=settings.assistant_enabled,
    )
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_body_bytes)
    return app


def _allowed_origins(settings: Settings) -> frozenset[str]:
    base = urlsplit(settings.base_url)
    origins = {f"{base.scheme}://{base.netloc}"}
    if not settings.is_production:
        # The Vite dev server proxies /api from here.
        origins |= {"http://localhost:5173", "http://127.0.0.1:5173"}
    return frozenset(origins)


# As web/vite.config.ts packs them, smallest first: what a browser calls it,
# and how the file's name ends.
PACKED = (("br", ".br"), ("gzip", ".gz"))


def _accepts(header: str, encoding: str) -> bool:
    """Whether Accept-Encoding allows it: "br", or "br;q=0.5", but not "br;q=0"."""
    for part in header.lower().split(","):
        name, _, weight = part.partition(";")
        if name.strip() == encoding:
            return re.fullmatch(r"\s*q\s*=\s*0(\.0*)?\s*", weight) is None
    return False


class PackedAssets(StaticFiles):
    """Vite names every file in /assets after its content, so a URL never
    changes meaning: browsers may keep it for a year without asking again.

    The build leaves packed copies beside the scripts and styles. Only these
    public files are sent packed, never an answer of the API: the size of a
    packed page can give away a secret in it (BREACH)."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        accepted = Headers(scope=scope).get("accept-encoding", "")
        for encoding, ending in PACKED:
            if _accepts(accepted, encoding) and self.lookup_path(path + ending)[1]:
                response = await super().get_response(path + ending, scope)
                if response.status_code != 304:
                    response.headers["Content-Encoding"] = encoding
                    media_type = mimetypes.guess_type(path)[0] or "application/octet-stream"
                    charset = "; charset=utf-8" if media_type.startswith("text/") else ""
                    response.headers["Content-Type"] = media_type + charset
                break
        else:
            response = await super().get_response(path, scope)
        response.headers.add_vary_header("Accept-Encoding")
        if response.status_code in (200, 304):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


def _mount_frontend(app: FastAPI, settings: Settings, static_dir: Path) -> None:
    """Serve the Vite build from app/static, with index.html for client-side routes."""
    assets = static_dir / "assets"
    if assets.is_dir():
        app.mount("/assets", PackedAssets(directory=assets), name="assets")

    index_path = static_dir / "index.html"
    index_html = (
        index_path.read_text(encoding="utf-8")
        .replace("__APP_NAME__", html.escape(settings.app_name))
        .replace("__APP_TAGLINE__", html.escape(settings.app_tagline))
        if index_path.is_file()
        else None
    )
    static_root = static_dir.resolve()

    @app.api_route(
        "/{path:path}", methods=["GET", "HEAD"], include_in_schema=False, response_model=None
    )
    async def spa(path: str) -> FileResponse | HTMLResponse:
        # /oauth/authorize is a page of the app; nothing else under these is.
        if path in ("api", "mcp") or path.startswith(("api/", "mcp/", ".well-known/")):
            raise HTTPException(status_code=404)
        if path.startswith("oauth/") and path != "oauth/authorize":
            raise HTTPException(status_code=404)
        if "\x00" in path:
            raise HTTPException(status_code=404)
        if path.startswith("aiconnect/"):
            # Where an AI account's sign-in returns to: a page of its own, not
            # the app's, and only while the chat is on.
            path = f"{path}.html" if settings.assistant_enabled else ""
        if path:
            candidate = (static_dir / path).resolve()
            if candidate.is_relative_to(static_root) and candidate.is_file():
                # Unhashed names (theme.js): always check for a newer copy.
                return FileResponse(candidate, headers={"Cache-Control": "no-cache"})
        if index_html is None:
            raise HTTPException(status_code=404, detail="Frontend not built")
        return HTMLResponse(index_html, headers={"Cache-Control": "no-cache"})


app = create_app()
