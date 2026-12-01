"""Entries added at the same moment can't pass the cap (#159 did this for roles)."""

import threading

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.main import create_app
from app.routers import dira
from app.services.email import EmailMessage, Mailer
from tests.conftest import make_settings
from tests.helpers import signed_in


def test_entries_sent_at_once_stop_at_the_cap(
    settings: Settings,
    app_sessions: sessionmaker[Session],
    outbox: list[EmailMessage],
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(dira, "MAX_ENTRIES", 3)
    on = make_settings(database_url=settings.database_url, dira_enabled=True)
    app = create_app(on)
    app.state.sessionmaker = app_sessions
    app.state.mailer = Mailer(app_sessions, on, outbox.append)
    me = signed_in(TestClient(app, base_url="http://localhost:8000"), outbox, "wanjiru")
    codes: list[int] = []
    ready = threading.Barrier(8)

    def add() -> None:
        ready.wait()
        r = me.post("/api/dira/entries", json={"kind": "win", "text": "Shipped it"})
        codes.append(r.status_code)

    threads = [threading.Thread(target=add) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    with owner_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM entries")).scalar_one() == 3
    assert sorted(codes) == [201] * 3 + [409] * 5
