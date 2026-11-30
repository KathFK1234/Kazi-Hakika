"""Text Postgres can't hold is the sender's mistake, not a server fault."""

import logging

import pytest
from fastapi.testclient import TestClient

from app.services.email import EmailMessage
from tests.helpers import PASSWORD, signed_in


def login_status(client: TestClient, email: str) -> int:
    r = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    return r.status_code


def test_nul_characters_get_422_everywhere(
    client: TestClient, outbox: list[EmailMessage], caplog: pytest.LogCaptureFixture
) -> None:
    me = signed_in(client, outbox, "wanjiru")
    nul = {"role_title": "a\x00b", "company_name": "X"}
    with caplog.at_level(logging.INFO):
        r = me.post("/api/applications", json=nul)
        assert r.status_code == 422 and "can't store" in r.json()["detail"]
        assert login_status(me, "a\x00@example.com") == 422
        assert me.get("/api/board", params={"q": "a\x00"}).status_code == 422
    assert "database error" not in caplog.text
    # The connection is still good.
    assert me.get("/api/applications").status_code == 200
