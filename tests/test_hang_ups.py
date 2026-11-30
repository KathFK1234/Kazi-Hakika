"""Clients that leave, or stall, half way through sending a body."""

import logging
from typing import Any

import pytest
from fastapi.testclient import TestClient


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
