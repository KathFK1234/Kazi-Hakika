"""Requests take one pool connection at a time.

A request that holds a connection through one session while another session
takes a second needs two; enough of them at once use up the pool (5 + 5) and
wait on each other until it times out. With one connection in the pool, such a
request fails here in seconds instead.
"""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db import let_go
from app.main import create_app
from app.models import User
from app.services.email import EmailMessage, Mailer
from tests.conftest import make_settings
from tests.helpers import signed_in


@pytest.fixture
def one(settings: Settings, app_sessions: sessionmaker[Session]) -> Iterator[TestClient]:
    """The site (Dira on) with a single pool connection. `app_sessions` is
    only asked for its clean-up of the tables afterwards."""
    on = make_settings(database_url=settings.database_url, dira_enabled=True)
    engine = create_engine(on.database_url, pool_size=1, max_overflow=0, pool_timeout=2)
    try:
        sessions = sessionmaker(bind=engine, expire_on_commit=False)
        app = create_app(on)
        app.state.sessionmaker = sessions
        outbox: list[EmailMessage] = []
        app.state.mailer = Mailer(sessions, on, outbox.append)
        client = TestClient(app, base_url="http://localhost:8000")
        yield signed_in(client, outbox, "wanjiru")
    finally:
        engine.dispose()


def test_reading_the_account_and_its_data_takes_one_connection(one: TestClient) -> None:
    assert (
        one.post("/api/applications", json={"role_title": "R", "company_name": "C"}).status_code
        == 201
    )
    export = one.get("/api/account/export")
    assert export.status_code == 200 and export.json()["account"]["handle"] == "wanjiru"
    assert len(export.json()["sign_ins"]) == 1
    preview = one.get("/api/account/digest-preview")
    assert preview.status_code == 200
    overview = one.get("/api/dira")
    assert (
        overview.status_code == 200
        and overview.json()["settings"]["checkin_interval_weeks"] is None
    )


def test_deleting_an_account_and_its_posts_takes_one_connection(one: TestClient) -> None:
    r = one.request(
        "DELETE", "/api/account", json={"confirm_handle": "wanjiru", "remove_posts": True}
    )
    assert r.status_code == 204
    assert one.get("/api/auth/me").status_code == 401


def test_let_go_keeps_what_was_read(app_sessions: sessionmaker[Session]) -> None:
    with app_sessions() as s:
        s.add(User(email="kept@example.com", handle="kept", password_hash="x"))
        s.commit()
    with app_sessions() as s:
        user = s.scalar(select(User).where(User.email == "kept@example.com"))
        assert user is not None
        let_go(s, user)
        assert not s.in_transaction()
        assert user.handle == "kept"  # loaded before, still readable, no new query
