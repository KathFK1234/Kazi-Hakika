"""A moderator takes a role off the board, and puts it back."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.services.email import EmailMessage
from tests.factories import make_board_role
from tests.test_board import (
    _established,
    _join,
    _make_admin,
    _post,
    _public,
    _second_client,
    fake_fetcher,
)


@pytest.fixture
def admin(client: TestClient, outbox: list[EmailMessage], owner_engine: Engine) -> TestClient:
    client.app.state.fetcher = fake_fetcher()  # type: ignore[attr-defined]
    _join(client, outbox, "kazimod")
    _make_admin(owner_engine, "kazimod")
    return client


def test_a_live_role_is_withdrawn_and_its_poster_told(
    admin: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    poster = _join(_second_client(admin), outbox, "poster")
    _established(owner_engine, "poster")
    role = _post(poster).json()["role"]
    assert (role["withdrawn"], len(_public(admin))) == (False, 1)
    assert poster.post(f"/api/admin/board/{role['id']}/hide").status_code == 404
    assert len(_public(admin)) == 1

    assert admin.post(f"/api/admin/board/{role['id']}/hide").json()["withdrawn"] is True
    assert _public(admin) == []
    stranger = _second_client(admin)
    assert stranger.get(f"/api/board/{role['id']}").status_code == 404
    mine = [p for p in poster.get("/api/board/mine").json()["items"] if p["id"] == role["id"]]
    assert (mine[0]["status"], mine[0]["withdrawn"]) == ("hidden", True)
    [post] = [
        p for p in poster.get("/api/account/export").json()["board_posts"] if p["id"] == role["id"]
    ]
    assert post["withdrawn_at"]
    queue = admin.get("/api/admin/queue").json()
    assert ([r["id"] for r in queue["withdrawn"]], queue["hidden"]) == ([role["id"]], [])

    back = admin.post(f"/api/admin/board/{role['id']}/restore").json()
    assert (back["status"], back["withdrawn"]) == ("verified", False)
    assert [r["id"] for r in _public(admin)] == [role["id"]]


def test_reports_hide_without_saying_a_moderator_did_until_one_does(
    admin: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    role = make_board_role(owner_engine, None)
    for handle in ("one", "two", "three"):
        reporter = _join(_second_client(admin), outbox, f"reporter-{handle}")
        assert reporter.post(f"/api/board/{role}/report", json={"reason": "fee"}).status_code == 201
    queue = admin.get("/api/admin/queue").json()
    assert ([r["withdrawn"] for r in queue["hidden"]], queue["withdrawn"]) == ([False], [])
    # A moderator who agrees with the reports withdraws it.
    admin.post(f"/api/admin/board/{role}/hide")
    queue = admin.get("/api/admin/queue").json()
    assert (queue["hidden"], [r["withdrawn"] for r in queue["withdrawn"]]) == ([], [True])
    # Put back, its reports are gone, and new ones count from nothing.
    admin.post(f"/api/admin/board/{role}/restore")
    with owner_engine.connect() as c:
        row = c.execute(text("SELECT status, report_count, withdrawn_at FROM board_roles")).one()
    assert tuple(row) == ("unverified", 0, None)  # no checks stored: nothing earned
