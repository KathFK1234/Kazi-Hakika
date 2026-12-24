"""Deleted while someone else was changing it: an answer, not a traceback."""

import base64
import hashlib
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import Engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from app.services import oauth
from app.services.email import EmailMessage
from tests.factories import make_user
from tests.helpers import signed_in

ISSUER = "http://localhost:8000"
RESOURCE = f"{ISSUER}/mcp"
CALLBACK = "https://app.example/cb"


def test_changing_a_setting_of_an_account_just_deleted(
    client: TestClient,
    outbox: list[EmailMessage],
    app_sessions: sessionmaker[Session],
    owner_engine: Engine,
) -> None:
    """Rows that aren't locked while they change (those that are: test_change_races)."""
    me = signed_in(client, outbox, "gone")

    def delete_first(conn: Any, cursor: Any, statement: str, *rest: Any) -> None:
        if statement.startswith("UPDATE users"):
            with owner_engine.begin() as other:
                other.execute(text("DELETE FROM users"))

    engine = app_sessions.kw["bind"]
    event.listen(engine, "before_cursor_execute", delete_first)
    try:
        r = me.patch("/api/account/settings", json={"reminder_opt_in": False})
    finally:
        event.remove(engine, "before_cursor_execute", delete_first)
    assert r.status_code == 404
    assert r.json() == {"detail": "That has just been deleted."}


def test_token_used_while_its_app_is_disconnected(
    app_sessions: sessionmaker[Session], owner_engine: Engine
) -> None:
    user = make_user(owner_engine, verified=True)
    client = oauth.register(app_sessions, "App", [CALLBACK])
    verifier = "v" * 50
    digest = hashlib.sha256(verifier.encode()).digest()
    params = {
        "client_id": client.client_id,
        "redirect_uri": CALLBACK,
        "response_type": "code",
        "code_challenge": base64.urlsafe_b64encode(digest).rstrip(b"=").decode(),
        "code_challenge_method": "S256",
        "resource": RESOURCE,
    }
    with app_sessions() as db:
        req = oauth.parse_authorize(db, ISSUER, RESOURCE, params, dira=False)
    code = oauth.issue_code(app_sessions, user, req, req.scopes)
    form = {"client_id": client.client_id, "code": code, "code_verifier": verifier}
    pair = oauth.exchange_code(app_sessions, RESOURCE, form)

    def disconnect_first(conn: Any, cursor: Any, statement: str, *rest: Any) -> None:
        if statement.startswith("UPDATE oauth_grants"):
            with owner_engine.begin() as other:
                other.execute(text("DELETE FROM oauth_grants"))

    engine = app_sessions.kw["bind"]
    event.listen(engine, "before_cursor_execute", disconnect_first)
    try:
        assert oauth.check_access(app_sessions, RESOURCE, pair.access_token) is None
    finally:
        event.remove(engine, "before_cursor_execute", disconnect_first)
