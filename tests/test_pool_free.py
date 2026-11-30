"""Waiting for a website must not hold a database connection: there are 10
for everyone, and up to 8 lookups at once."""

import threading
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from app.services.email import EmailMessage
from app.services.lookups import Fetcher
from tests.helpers import signed_in


class Waiting(Fetcher):
    def __init__(self, engine: Engine) -> None:
        super().__init__(lambda host, port: ["93.184.215.14"])
        self.engine = engine
        self.held: list[int] = []

    def rdap_registered_on(self, domain: str) -> tuple[bool, date | None]:
        self.held.append(self.engine.pool.checkedout())  # type: ignore[attr-defined]
        return True, None

    def link_opens(self, url: str) -> bool | None:
        threading.Event().wait(0.4)
        self.held.append(self.engine.pool.checkedout())  # type: ignore[attr-defined]
        return True


@pytest.mark.parametrize("route", ["check", "board"])
def test_no_connection_is_held_during_lookups(
    client: TestClient, outbox: list[EmailMessage], app_engine: Engine, route: str
) -> None:
    me = signed_in(client, outbox, "waiter")
    waiting = Waiting(app_engine)
    me.app.state.fetcher = waiting  # type: ignore[attr-defined]
    body = (
        {"url": "https://tausi.co.ke/a"}
        if route == "check"
        else {"title": "T", "company_name": "Tausi", "job_url": "https://tausi.co.ke/a"}
    )
    assert me.post(f"/api/{route}", json=body).status_code in (200, 201)
    assert waiting.held == [0, 0]
