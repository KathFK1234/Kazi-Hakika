"""Clients that leave, or stall, half way through sending a body."""

import logging
import socket
import threading
import time
from typing import Any

import pytest
import uvicorn
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.main import create_app
from app.middleware import BodySizeLimitMiddleware
from tests.conftest import make_settings


def _send(client: TestClient, path: str, kind: bytes, receive: Any) -> list[Any]:
    sent: list[Any] = []

    async def send(message: Any) -> None:
        sent.append(message)

    scope = {
        "type": "http", "http_version": "1.1", "method": "POST", "scheme": "http",
        "path": path, "raw_path": path.encode(), "query_string": b"", "state": {},
        "headers": [(b"host", b"localhost:8000"), (b"content-type", kind)],
        "client": ("test", 1), "server": ("localhost", 8000),
    }  # fmt: skip
    assert client.portal is not None
    client.portal.call(client.app, scope, receive, send)
    return sent


@pytest.mark.parametrize(
    ("path", "kind"),
    [
        ("/oauth/token", b"application/x-www-form-urlencoded"),
        ("/oauth/register", b"application/json"),
        ("/api/auth/login", b"application/json"),
    ],
)
def test_hanging_up_is_not_an_error(
    connector: TestClient, path: str, kind: bytes, caplog: pytest.LogCaptureFixture
) -> None:
    async def gone() -> dict[str, Any]:
        return {"type": "http.disconnect"}

    with caplog.at_level(logging.INFO):
        _send(connector, path, kind, gone)
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR or r.exc_info]


@pytest.mark.parametrize(
    "path", ["/oauth/token", "/oauth/register", "/api/auth/login", "/api/check"]
)
def test_a_body_that_never_finishes_is_cut_off(
    settings: Settings, app_sessions: sessionmaker[Session], path: str
) -> None:
    """Over a real socket, on a server whose deadline is short."""
    on = make_settings(database_url=settings.database_url, connector_enabled=True)
    app = create_app(on)
    app.state.sessionmaker = app_sessions
    for middleware in app.user_middleware:
        if middleware.cls is BodySizeLimitMiddleware:  # type: ignore[comparison-overlap]
            middleware.kwargs["max_seconds"] = 0.3
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    try:
        address = server.servers[0].sockets[0].getsockname()
        kind = "application/x-www-form-urlencoded" if path == "/oauth/token" else "application/json"
        head = (
            f"POST {path} HTTP/1.1\r\nHost: x\r\nContent-Type: {kind}\r\nContent-Length: 9\r\n\r\n"
        )
        with socket.create_connection(address, timeout=5) as s:
            s.sendall(head.encode() + b"{")
            started = time.monotonic()
            answer = b""
            while chunk := s.recv(4096):  # until the server closes it
                answer += chunk
        assert answer.startswith((b"HTTP/1.1 408", b"HTTP/1.1 400")), answer
        assert time.monotonic() - started < 3
    finally:
        server.should_exit = True
        thread.join(10)
