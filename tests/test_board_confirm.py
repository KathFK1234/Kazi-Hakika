"""A moderator confirms a role the checks didn't pass: who may, what everyone
sees, and when it ends."""

import time
import uuid
from typing import Any

import httpx
import httpx2
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app import relink
from app.jobs import daily
from app.services.email import EmailMessage
from app.services.lookups import Fetcher
from app.services.verify import label_for
from tests.factories import make_board_role, make_user
from tests.test_board import PUBLIC, SCAM_TEXT, _join, _public, _second_client
from tests.test_board_edit import _asked, _edit, _posted
from tests.test_board_edit import admin as admin
from tests.test_board_rls import _scalar

REASON = "I called their HR office and they know the ad."
DOUBTFUL = "https://jobs.deel.com/4a9f4504-6058-403a-9cb7-5dc27b7fe85b-1/job-details/1"


def _confirm(c: TestClient, role: dict[str, Any], **changes: object) -> httpx2.Response:
    body = {
        "reason": REASON,
        "job_url": role["job_url"],
        "company_name": role["company_name"],
        "flags": [k["id"] for k in role["checks"] if k["result"] == "flag"],
    }
    return c.post(f"/api/admin/board/{role['id']}/confirm", json={**body, **changes})


def _shown(c: TestClient) -> dict[str, Any]:
    [role] = _public(c)
    return role


def test_the_reason_is_public_and_the_label_and_checks_stay(
    admin: TestClient, owner_engine: Engine
) -> None:
    role = _posted(admin, job_url=DOUBTFUL)
    assert role["status"] == "unverified" and role["confirmed_by_moderator"] is None
    r = _confirm(admin, role, reason=f"  {REASON}\n ")
    assert r.status_code == 200, r.text
    assert r.json()["confirmed"]["by"] == "kazimod"
    other = _second_client(admin)
    for seen in (_shown(other), other.get(f"/api/board/{role['id']}").json()):
        assert seen["confirmed_by_moderator"] == {"reason": REASON}
        assert (seen["status"], seen["checks"]) == ("unverified", role["checks"])
        assert "confirmed" not in seen
    assert _public(other, "?verified_only=true") == []
    [mine] = admin.get("/api/account/export").json()["board_confirmations"]
    assert (mine["board_role_id"], mine["reason"]) == (role["id"], REASON)
    # Taken back, and the record of it stays without a name once they leave.
    back = admin.delete(f"/api/admin/board/{role['id']}/confirm").json()
    assert back["confirmed_by_moderator"] is None and back["confirmed"] is None
    assert _shown(other)["status"] == "unverified"
    with owner_engine.begin() as c:
        c.execute(text("DELETE FROM users WHERE handle = 'kazimod'"))
        left = "SELECT count(*) FROM board_confirmations WHERE confirmed_by IS NULL"
        assert c.scalar(text(left)) == 1


def test_nobody_else_is_told_who_confirmed_it(
    admin: TestClient, outbox: list[EmailMessage]
) -> None:
    poster = _join(_second_client(admin), outbox, "someone")
    role = _posted(poster, job_url=DOUBTFUL)
    # Confirmed while it waited for review: that puts it on the board.
    assert _confirm(admin, role).json()["approved"] is True
    uid = admin.get("/api/auth/me").json()["id"]
    for path in (
        "/api/board",
        f"/api/board/{role['id']}",
        "/api/board/mine",
        "/api/account/export",
    ):
        seen = poster.get(path)
        assert seen.status_code == 200, path
        assert "kazimod" not in seen.text and uid not in seen.text, path
    assert poster.get("/api/account/export").json()["board_confirmations"] == []


def test_a_flagged_role_goes_on_the_board_unverified_with_what_was_found(
    admin: TestClient,
) -> None:
    role = _posted(admin, ad_text=SCAM_TEXT)
    assert role["status"] == "flagged" and _public(admin) == []
    # What was found has to be named.
    assert _confirm(admin, role, flags=[]).status_code == 409
    assert _confirm(admin, role).status_code == 200
    shown = _shown(admin)
    assert shown["status"] == "unverified" and shown["checks"] == role["checks"]
    assert any(c["result"] == "flag" for c in shown["checks"])
    # Withdrawn and put back, it is still confirmed.
    admin.post(f"/api/admin/board/{role['id']}/hide")
    assert _confirm(admin, role).status_code == 409
    admin.post(f"/api/admin/board/{role['id']}/restore")
    assert _shown(admin)["confirmed_by_moderator"] == {"reason": REASON}
    back = admin.delete(f"/api/admin/board/{role['id']}/confirm").json()
    assert (back["status"], back["approved"]) == ("flagged", False)
    assert _public(admin) == []


@pytest.mark.parametrize(
    "change", [{"job_url": DOUBTFUL + "2"}, {"company_name": "Another Company"}]
)
def test_it_ends_when_the_link_or_the_company_changes(
    admin: TestClient, change: dict[str, str]
) -> None:
    role = _posted(admin, job_url=DOUBTFUL)
    _confirm(admin, role)
    _asked(admin)
    # Other words change nothing.
    edited = _edit(admin, role, title="Analyst").json()["role"]
    assert edited["confirmed_by_moderator"] == {"reason": REASON}
    edited = _edit(admin, edited, **change).json()["role"]
    assert edited["confirmed_by_moderator"] is None and edited["confirmed"] is None
    assert _shown(admin)["confirmed_by_moderator"] is None


@pytest.mark.parametrize("hidden", [False, True])
def test_it_ends_when_a_later_check_finds_a_new_red_flag(admin: TestClient, hidden: bool) -> None:
    role = _posted(admin, job_url=DOUBTFUL)
    _confirm(admin, role)
    if hidden:
        admin.post(f"/api/admin/board/{role['id']}/hide")
    _asked(admin)
    edited = _edit(admin, role, ad_text=SCAM_TEXT).json()["role"]
    assert edited["confirmed_by_moderator"] is None
    if hidden:
        edited = admin.post(f"/api/admin/board/{role['id']}/restore").json()
    assert edited["status"] == "flagged" and _public(admin) == []


def test_what_was_confirmed_does_not_flag_it_again(
    admin: TestClient, database_urls: tuple[str, str]
) -> None:
    role = _posted(admin, ad_text=SCAM_TEXT)
    _confirm(admin, role)
    _asked(admin)
    same = _edit(admin, role, title="Analyst", ad_text=SCAM_TEXT).json()["role"]
    assert same["status"] == "unverified" and same["confirmed_by_moderator"]
    relink.apply(database_urls[0])
    assert _shown(admin)["status"] == "unverified"
    old = [{"id": "no_fees", "result": "flag", "detail": "a"}]
    new = [*old, {"id": "contact", "result": "flag", "detail": "b"}]
    assert label_for(old, old, confirmed=True) == "unverified"
    assert label_for(old, new, confirmed=True) == label_for(old, old, confirmed=False) == "flagged"


@pytest.mark.parametrize(("code", "link"), [(200, "pass"), (404, "warn")])
def test_the_daily_job_leaves_a_confirmed_scam_flag_on_the_board(
    admin: TestClient,
    owner_engine: Engine,
    app_sessions: sessionmaker[Session],
    code: int,
    link: str,
) -> None:
    role = _posted(admin, ad_text=SCAM_TEXT)
    _confirm(admin, role)
    with owner_engine.begin() as c:
        c.execute(text("UPDATE board_roles SET checked_at = now() - interval '30 days'"))
    fetcher = Fetcher(
        lambda host, port: [PUBLIC], httpx.MockTransport(lambda request: httpx.Response(code))
    )
    daily.recheck_board_links(app_sessions, fetcher, daily.Counts(), time.monotonic() + 30)
    shown = _shown(admin)
    assert shown["status"] == "unverified"
    assert shown["confirmed_by_moderator"] == {"reason": REASON}
    assert {c["id"]: c["result"] for c in shown["checks"]}["link_resolves"] == link


def test_three_reports_still_hide_it(
    admin: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    role = _posted(admin, job_url=DOUBTFUL)
    _confirm(admin, role)
    with owner_engine.begin() as c:
        c.execute(text("UPDATE board_roles SET posted_by = NULL"))
    for i in range(3):
        person = _join(_second_client(admin), outbox, f"reporter{i}")
        r = person.post(f"/api/board/{role['id']}/report", json={"reason": "fake"})
        assert r.status_code < 300, r.text
    assert _public(admin) == []


def test_what_is_refused(admin: TestClient) -> None:
    passed = _posted(admin)
    assert _confirm(admin, passed).status_code == 409
    role = _posted(admin, job_url=DOUBTFUL)
    for bad in ("too short", "         x        ", "x" * 301, None):
        assert _confirm(admin, role, reason=bad).status_code == 422
    assert _confirm(admin, role, job_url="https://other.example/").status_code == 409
    assert _confirm(admin, role, company_name="Other").status_code == 409


def test_everyone_else_gets_404(
    admin: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    other = _join(_second_client(admin), outbox, "someone")
    theirs = _posted(other, job_url=DOUBTFUL)
    path = f"/api/admin/board/{theirs['id']}/confirm"
    assert _confirm(other, theirs).status_code == other.delete(path).status_code == 404
    assert _confirm(_second_client(admin), theirs).status_code == 401
    assert _confirm(admin, {**theirs, "id": uuid.uuid4()}).status_code == 404
    with owner_engine.begin() as c:
        c.execute(
            text(
                "UPDATE users SET is_admin = true, email_verified_at = NULL "
                "WHERE handle = 'someone'"
            )
        )
    assert _confirm(other, theirs).status_code == 404


def test_the_database_itself_keeps_it_to_moderators(
    owner_engine: Engine, app_sessions: sessionmaker[Session]
) -> None:
    poster, other = make_user(owner_engine), make_user(owner_engine)
    admin = make_user(owner_engine, admin=True, verified=True)
    role = make_board_role(owner_engine, poster, status="unverified")
    note = (
        "WITH x AS (SELECT 1) INSERT INTO board_confirmations (board_role_id, confirmed_by, reason)"
        " VALUES (:r, :u, 'long enough')"
    )
    for who, name in ((poster, poster), (other, other), (admin, other)):
        with app_sessions() as db, pytest.raises(DBAPIError, match="row-level security"):
            db.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": str(who)})
            db.execute(text(note), {"r": role, "u": name})
    with app_sessions() as db:
        db.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": str(admin)})
        db.execute(text(note), {"r": role, "u": admin})
        db.commit()
    count = "SELECT count(*) FROM board_confirmations"
    assert [_scalar(app_sessions, w, count) for w in (admin, poster, other, None)] == [1, 0, 0, 0]
    for sql in ("UPDATE board_confirmations SET reason = 'x'", "DELETE FROM board_confirmations"):
        with pytest.raises(DBAPIError, match="permission denied"):
            _scalar(app_sessions, admin, sql, commit=True)

    # The public reason: neither a poster with their own row nor the daily job.
    mine = (
        "INSERT INTO board_roles (posted_by, title, company_name, job_url, company_domain, status, "
        "confirmed_reason) VALUES (:u, 'T', 'C', 'https://x.co/1', 'x.co', 'unverified', "
        "'long enough') RETURNING 1"
    )
    with pytest.raises(DBAPIError, match="only a moderator"):
        _scalar(app_sessions, poster, mine, {"u": poster}, commit=True)
    say = "UPDATE board_roles SET confirmed_reason = 'long enough' WHERE id = :r RETURNING 1"
    with pytest.raises(DBAPIError, match="only a moderator"):
        _scalar(app_sessions, None, say, {"r": role}, job=True, commit=True)
    assert _scalar(app_sessions, admin, say, {"r": role}, commit=True) == 1
    # Whatever flags it, the confirmation ends with it.
    flag = "UPDATE board_roles SET status = 'flagged' WHERE id = :r RETURNING confirmed_reason"
    assert _scalar(app_sessions, None, flag, {"r": role}, job=True, commit=True) is None
