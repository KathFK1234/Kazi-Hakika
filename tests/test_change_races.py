"""Changes to a row that something else is changing at that moment."""

import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.main import create_app
from app.services.digest import today_eat
from app.services.email import EmailMessage, Mailer
from tests.conftest import make_settings
from tests.factories import make_board_role
from tests.helpers import signed_in

WAITING = text(
    "SELECT count(*) FROM pg_stat_activity "
    "WHERE datname = current_database() AND wait_event_type = 'Lock'"
)


@pytest.fixture
def dira_client(
    settings: Settings, app_sessions: sessionmaker[Session], outbox: list[EmailMessage]
) -> TestClient:
    on = make_settings(database_url=settings.database_url, dira_enabled=True)
    app = create_app(on)
    app.state.sessionmaker = app_sessions
    app.state.mailer = Mailer(app_sessions, on, outbox.append)
    return TestClient(app, base_url="http://localhost:8000")


def after(owner: Engine, change: str, row: object, request: Callable[[], Response]) -> Response:
    """What `request` answers when `change` got to the row first."""
    with ThreadPoolExecutor(1) as pool:
        with owner.connect() as first:
            first.execute(text(change), {"id": row})
            answer = pool.submit(request)
            deadline = time.monotonic() + 10
            with owner.connect() as watch:
                while not watch.scalar(WAITING):
                    assert time.monotonic() < deadline, "the request never waited for the row"
                    watch.rollback()
                    time.sleep(0.02)
            first.commit()
        return answer.result(timeout=20)


def test_a_stage_change_follows_the_one_before_it(
    client: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    me = signed_in(client, outbox, "mover")
    made = me.post("/api/applications", json={"role_title": "R", "company_name": "C"}).json()
    r = after(
        owner_engine,
        "UPDATE applications SET stage = 'interview' WHERE id = :id",
        made["id"],
        lambda: me.patch(f"/api/applications/{made['id']}", json={"stage": "offer"}),
    )
    assert r.status_code == 200
    assert (r.json()["events"][-1]["from_stage"], r.json()["stage"]) == ("interview", "offer")


@pytest.mark.parametrize("method", ["PATCH", "DELETE"])
def test_changing_a_role_that_was_just_deleted(
    client: TestClient, outbox: list[EmailMessage], owner_engine: Engine, method: str
) -> None:
    me = signed_in(client, outbox, "late")
    made = me.post("/api/applications", json={"role_title": "R", "company_name": "C"}).json()
    r = after(
        owner_engine,
        "DELETE FROM applications WHERE id = :id",
        made["id"],
        lambda: me.request(
            method,
            f"/api/applications/{made['id']}",
            json={"stage": "offer"} if method == "PATCH" else None,
        ),
    )
    assert r.status_code == 404


def test_restoring_a_role_uses_the_checks_just_stored(
    client: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    me = signed_in(client, outbox, "kazimod")
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE users SET is_admin = true WHERE handle = 'kazimod'"))
    role = make_board_role(owner_engine, None, status="hidden")
    r = after(
        owner_engine,
        "UPDATE board_roles SET checks = jsonb_build_array(jsonb_build_object('id', 'fees', "
        "'label', 'Fees', 'result', 'flag', 'detail', 'Asks for money')) WHERE id = :id",
        role,
        lambda: me.post(f"/api/admin/board/{role}/restore"),
    )
    assert (r.status_code, r.json()["status"]) == (200, "flagged")


def test_changing_an_entry_that_was_just_deleted(
    dira_client: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    me = signed_in(dira_client, outbox, "writer")
    today = today_eat().isoformat()
    made = me.post("/api/dira/entries", json={"kind": "win", "text": "x", "happened_on": today})
    entry = made.json()["id"]
    r = after(
        owner_engine,
        "DELETE FROM entries WHERE id = :id",
        entry,
        lambda: me.patch(f"/api/dira/entries/{entry}", json={"text": "y"}),
    )
    assert r.status_code == 404
