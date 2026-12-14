"""No connection may sit in an open transaction while the server waits on
another site: it would hold row locks and a pooled connection for as long as
that site takes (the request and job time limits don't count idle time)."""

import time

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db import make_engine
from app.jobs import daily
from app.services.email import EmailMessage, Mailer
from app.services.lookups import Fetcher
from tests.conftest import make_settings
from tests.factories import make_board_role, make_user
from tests.helpers import login, signup

PUBLIC = "93.184.215.14"


def watching_fetcher(owner: Engine, open_while_waiting: list[str]) -> Fetcher:
    """Answers every request after noting any app connection left open
    (its own, the owner's, are not the app's)."""

    def handler(request: httpx.Request) -> httpx.Response:
        with owner.connect() as c:
            open_while_waiting.extend(
                c.execute(
                    text(
                        "SELECT left(query, 80) FROM pg_stat_activity "
                        "WHERE datname = current_database() AND usename <> current_user "
                        "AND state LIKE 'idle in transaction%'"
                    )
                ).scalars()
            )
        if request.headers["host"] == "rdap.org":
            return httpx.Response(
                200, json={"events": [{"eventAction": "registration", "eventDate": "2010-01-01"}]}
            )
        return httpx.Response(200)

    return Fetcher(lambda host, port: [PUBLIC], httpx.MockTransport(handler))


def test_posting_a_role_holds_no_transaction_during_its_checks(
    client: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    seen: list[str] = []
    client.app.state.fetcher = watching_fetcher(owner_engine, seen)  # type: ignore[attr-defined]
    login(client, signup(client, outbox, "waiter"))
    response = client.post(
        "/api/board",
        json={
            "title": "Data Analyst",
            "company_name": "Tausi Analytics",
            "job_url": "https://www.tausi.co.ke/careers/data-analyst",
            "location": "Nairobi",
            "ad_text": "Tausi Analytics is hiring. Apply on our careers page.",
        },
    )
    assert response.status_code == 201, response.text
    assert seen == []


def test_the_daily_recheck_holds_no_transaction_while_links_load(
    owner_engine: Engine, app_sessions: sessionmaker[Session], settings: Settings
) -> None:
    poster = make_user(owner_engine)
    for _ in range(3):
        role = make_board_role(owner_engine, poster)
        with owner_engine.begin() as c:
            c.execute(
                text("UPDATE board_roles SET checked_at = '2026-01-01T00:00:00Z' WHERE id = :r"),
                {"r": role},
            )
    seen: list[str] = []
    counts = daily.run(
        app_sessions,
        Mailer(app_sessions, settings, lambda m: None),
        settings,
        watching_fetcher(owner_engine, seen),
    )
    assert counts.links_rechecked == 3
    assert seen == []


def test_postgres_ends_a_transaction_left_idle(database_urls: tuple[str, str]) -> None:
    engine = make_engine(
        make_settings(database_url=database_urls[1], db_idle_in_transaction_timeout_ms=1000)
    )
    try:
        with engine.connect() as c:
            assert c.execute(text("SHOW idle_in_transaction_session_timeout")).scalar() == "1s"
            time.sleep(1.5)
            with pytest.raises(DBAPIError, match="idle-in-transaction timeout"):
                c.execute(text("SELECT 1"))
    finally:
        engine.dispose()
