"""Adds that arrive together (a double tap, an AI app sending several)."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from threading import Barrier, BrokenBarrierError
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from app.routers import applications, board
from app.services.email import EmailMessage
from tests.factories import make_board_role
from tests.helpers import signed_in


def test_saving_a_role_twice_at_once_adds_it_once(
    client: TestClient,
    outbox: list[EmailMessage],
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    me = signed_in(client, outbox, "saver")
    role = make_board_role(owner_engine, None)
    add, both = vars(board)["add_application"], Barrier(2, timeout=1)

    def together(*args: Any, **kwargs: Any) -> Any:
        with suppress(BrokenBarrierError):  # the lock lets only one in
            both.wait()
        return add(*args, **kwargs)

    monkeypatch.setattr(board, "add_application", together)
    with ThreadPoolExecutor(2) as pool:
        answers = list(pool.map(lambda _: me.post(f"/api/board/{role}/save"), range(2)))
    assert sorted(r.status_code for r in answers) == [200, 201]
    assert me.get("/api/applications").json()["total"] == 1


def test_the_cap_holds_when_adds_arrive_together(
    client: TestClient, outbox: list[EmailMessage], monkeypatch: pytest.MonkeyPatch
) -> None:
    me = signed_in(client, outbox, "adder")
    monkeypatch.setattr(applications, "MAX_APPLICATIONS_PER_USER", 2)
    record, all_in = applications._record_stage, Barrier(4, timeout=1)

    def together(*args: Any, **kwargs: Any) -> Any:
        with suppress(BrokenBarrierError):
            all_in.wait()
        return record(*args, **kwargs)

    monkeypatch.setattr(applications, "_record_stage", together)
    body = {"role_title": "R", "company_name": "C"}
    with ThreadPoolExecutor(4) as pool:
        answers = list(pool.map(lambda _: me.post("/api/applications", json=body), range(4)))
    assert sorted(r.status_code for r in answers) == [201, 201, 409, 409]
