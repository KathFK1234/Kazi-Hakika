"""Database errors are logged by code and constraint only.

Postgres puts the failing row in its error detail ("Failing row contains
(email, ...)"), so the message itself must never reach the logs.
"""

import logging

from fastapi import Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError

log = logging.getLogger("app.errors")


def describe_db_error(exc: BaseException) -> str:
    """Safe to log: the SQLSTATE and constraint name, never values."""
    orig = getattr(exc, "orig", None)
    sqlstate = getattr(orig, "sqlstate", None) or "unknown"
    diag = getattr(orig, "diag", None)
    constraint = getattr(diag, "constraint_name", None) or "-"
    table = getattr(diag, "table_name", None) or "-"
    return f"{type(orig or exc).__name__} sqlstate={sqlstate} table={table} constraint={constraint}"


UNSTORABLE = "Some of that text has characters we can't store. Please type it again."


def is_unstorable(exc: BaseException) -> bool:
    """Text Postgres refuses (a NUL character), caught before it was sent:
    the caller's mistake, not a fault."""
    return isinstance(exc, DataError) and getattr(exc.orig, "sqlstate", None) is None


async def hung_up_handler(request: Request, exc: Exception) -> Response:
    """The client left before sending its whole body: nobody to answer, and
    nothing worth a traceback in the logs."""
    return Response(status_code=400)


def _printable(value: object) -> str:
    """Lone surrogates can't be sent as UTF-8; a field's name may hold one."""
    return str(value).encode("utf-8", "replace").decode()[:200]


async def validation_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """FastAPI's answer, without the value that was refused: it may be a
    password, or text that can't be encoded."""
    errors = exc.errors() if isinstance(exc, RequestValidationError) else []
    detail = [
        {
            "type": e["type"],
            "loc": [p if isinstance(p, int) else _printable(p) for p in e["loc"]],
            "msg": _printable(e["msg"]),
        }
        for e in errors[:20]
    ]
    return JSONResponse({"detail": detail}, status_code=422)


async def gone_handler(request: Request, exc: Exception) -> JSONResponse:
    """Deleted (in another tab, by the person or a moderator) between reading
    it and saving the change."""
    return JSONResponse({"detail": "That has just been deleted."}, status_code=404)


async def database_error_handler(request: Request, exc: Exception) -> JSONResponse:
    if is_unstorable(exc):
        return JSONResponse({"detail": UNSTORABLE}, status_code=422)
    log.error(
        "database error on %s %s: %s", request.method, request.url.path, describe_db_error(exc)
    )
    return JSONResponse({"detail": "Something went wrong. Please try again."}, status_code=500)
