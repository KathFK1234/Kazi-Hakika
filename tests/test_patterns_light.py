"""Patterns read what they count by, never notes."""

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.main import create_app
from app.services.email import EmailMessage, Mailer
from tests.conftest import make_settings
from tests.helpers import signed_in


@pytest.fixture
def me(
    settings: Settings, app_sessions: sessionmaker[Session], outbox: list[EmailMessage]
) -> TestClient:
    on = make_settings(database_url=settings.database_url, dira_enabled=True)
    app = create_app(on)
    app.state.sessionmaker = app_sessions
    app.state.mailer = Mailer(app_sessions, on, outbox.append)
    return signed_in(TestClient(app, base_url="http://localhost:8000"), outbox, "njeri")


def _add(me: TestClient, *stages: str) -> None:
    body = {"role_title": "R", "company_name": "C", "stage": stages[0], "notes": "n" * 100}
    app_id = me.post("/api/applications", json=body).json()["id"]
    for stage in stages[1:]:
        assert me.patch(f"/api/applications/{app_id}", json={"stage": stage}).status_code == 200


def test_no_notes_and_three_queries(me: TestClient, app_engine: Engine) -> None:
    _add(me, "saved", "applied")
    asked: list[str] = []

    def seen(conn: Any, cursor: Any, statement: str, *rest: Any) -> None:
        asked.append(statement)

    event.listen(app_engine, "before_cursor_execute", seen)
    try:
        assert me.get("/api/dira/patterns").json()["applications"] == 1
    finally:
        event.remove(app_engine, "before_cursor_execute", seen)
    assert not [q for q in asked if "notes" in q]
    about = [q for q in asked if "FROM applications" in q or "FROM stage_events" in q]
    assert len(about) == 2


@pytest.mark.parametrize(
    ("stages", "stopped"),
    [
        (("saved", "applied", "rejected"), "applied"),
        (("rejected",), "saved"),
        (("applied", "rejected", "screening", "withdrawn"), "screening"),
        (("applied", "rejected", "withdrawn"), "rejected"),
    ],
)
def test_where_each_history_stopped(me: TestClient, stages: tuple[str, ...], stopped: str) -> None:
    for _ in range(5):
        _add(me, *stages)
    found = me.get("/api/dira/patterns").json()["stops"]
    assert (found["stage"], found["count"]) == (stopped, 5)


def test_a_role_back_in_play_has_not_ended(me: TestClient) -> None:
    for _ in range(5):
        _add(me, "applied", "rejected", "screening")
    got = me.get("/api/dira/patterns").json()
    assert got["stops"] is None
    assert got["by_source"] == [{"name": "own", "total": 5, "reached_screening": 5}]
