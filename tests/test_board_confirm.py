"""A moderator confirms a role the checks didn't pass: who may, what everyone
sees, and when it ends."""

import json
import time
import uuid
from collections.abc import Callable
from typing import Any

import httpx
import httpx2
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app import relink
from app.jobs import daily
from app.models import BoardRole
from app.models.tables import BOARD_STATUSES
from app.services.email import EmailMessage
from app.services.lookups import Fetcher
from app.services.verify import label_for
from tests.factories import confirm_role, make_board_role, make_user
from tests.test_board import GOOD_TEXT, PUBLIC, SCAM_TEXT, _join, _public, _second_client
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
        "warnings": [k["id"] for k in role["checks"] if k["result"] == "warn"],
    }
    return c.post(f"/api/admin/board/{role['id']}/confirm", json={**body, **changes})


def _stored(owner: Engine, role: dict[str, Any]) -> str:
    with owner.connect() as c:
        query = text("SELECT status FROM board_roles WHERE id = :r")
        return str(c.scalar(query, {"r": role["id"]}))


def _shown(c: TestClient) -> dict[str, Any]:
    [role] = _public(c)
    return role


def test_it_is_shown_as_verified_with_the_reason_and_what_did_not_pass(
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
        assert (seen["status"], seen["checks"]) == ("verified", role["checks"])
        assert any(c["result"] != "pass" for c in seen["checks"])
        assert "confirmed" not in seen
    assert [r["id"] for r in _public(other, "?verified_only=true")] == [role["id"]]
    assert _stored(owner_engine, role) == "unverified"  # what the checks earned
    [mine] = admin.get("/api/account/export").json()["board_confirmations"]
    assert (mine["board_role_id"], mine["reason"]) == (role["id"], REASON)
    # Taken back, and the record of it stays without a name once they leave.
    back = admin.delete(f"/api/admin/board/{role['id']}/confirm").json()
    assert back["confirmed_by_moderator"] is None and back["confirmed"] is None
    assert back["status"] == _shown(other)["status"] == "unverified"
    assert _public(other, "?verified_only=true") == []
    with owner_engine.begin() as c:
        c.execute(text("DELETE FROM users WHERE handle = 'kazimod'"))
        left = "SELECT count(*) FROM board_confirmations WHERE confirmed_by IS NULL"
        assert c.scalar(text(left)) == 1


def test_the_filter_and_the_label_agree(admin: TestClient, owner_engine: Engine) -> None:
    """One rule, written for Python and for the database: both, for every state."""
    moderator = uuid.UUID(admin.get("/api/auth/me").json()["id"])
    for status in BOARD_STATUSES:
        for result in ("pass", "warn", "unknown", "flag"):
            for confirmed in (False, True):
                role = make_board_role(owner_engine, None, status=status)
                if confirmed:
                    confirm_role(owner_engine, role, moderator, REASON)
                with owner_engine.begin() as c:
                    c.execute(
                        text("UPDATE board_roles SET checks = CAST(:c AS jsonb) WHERE id = :r"),
                        {"c": f'[{{"id": "x", "result": "{result}"}}]', "r": role},
                    )
    with Session(owner_engine) as db:
        rows = db.execute(
            select(BoardRole, BoardRole.label).where(BoardRole.company_name == "Acme")
        ).all()
    assert len(rows) == 40
    for role_, label in rows:
        flag = role_.checks[0]["result"] == "flag"
        stands = role_.status == "unverified" and role_.confirmed_reason and not flag
        assert role_.label == label == ("verified" if stands else role_.status)


def test_the_filter_counts_and_pages_confirmed_roles(admin: TestClient) -> None:
    for i in range(3):
        _confirm(admin, _posted(admin, job_url=f"{DOUBTFUL}{i}"))
    _posted(admin, job_url=f"{DOUBTFUL}9")
    first = admin.get("/api/board?verified_only=true&limit=2").json()
    assert (first["total"], len(first["items"]), first["next_offset"]) == (3, 2, 2)
    rest = admin.get("/api/board?verified_only=true&limit=2&offset=2").json()
    assert (len(rest["items"]), rest["next_offset"]) == (1, None)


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
    mine = poster.get("/api/account/export").json()
    assert mine["board_confirmations"] == []
    [post] = mine["board_posts"]
    assert (post["status"], post["confirmed_reason"]) == ("verified", REASON)
    assert poster.get("/api/board/mine").json()["items"][0]["status"] == "verified"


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
    assert _public(admin, "?verified_only=true") == []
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
    assert edited["status"] == "verified"
    r = _edit(admin, edited, **change).json()
    edited = r["role"]
    assert edited["confirmed_by_moderator"] is None and edited["confirmed"] is None
    assert "confirmation ended with this. Its label is now Unverified." in r["message"]
    shown = _shown(admin)
    assert (shown["confirmed_by_moderator"], shown["status"]) == (None, "unverified")


def test_an_edit_that_changes_no_label_says_none(admin: TestClient) -> None:
    role = _posted(admin, job_url=DOUBTFUL)
    _confirm(admin, role)
    _asked(admin)
    r = _edit(admin, role, ad_text=GOOD_TEXT).json()
    assert r["role"]["status"] == "verified" and r["role"]["confirmed_by_moderator"]
    assert "label" not in r["message"] and "confirmation" not in r["message"]


@pytest.mark.parametrize("hidden", [False, True])
def test_it_ends_when_a_later_check_finds_a_new_red_flag(admin: TestClient, hidden: bool) -> None:
    role = _posted(admin, job_url=DOUBTFUL)
    _confirm(admin, role)
    if hidden:
        gone = admin.post(f"/api/admin/board/{role['id']}/hide").json()
        assert gone["status"] == "hidden"  # not verified, though confirmed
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


def _night(
    owner: Engine, sessions: sessionmaker[Session], answer: Callable[[], httpx.Response]
) -> None:
    """The daily job looks at every link again."""
    with owner.begin() as c:
        c.execute(text("UPDATE board_roles SET checked_at = now() - interval '30 days'"))
    fetcher = Fetcher(lambda host, port: [PUBLIC], httpx.MockTransport(lambda request: answer()))
    daily.recheck_board_links(sessions, fetcher, daily.Counts(), time.monotonic() + 30)


def _down() -> httpx.Response:
    raise httpx.ConnectTimeout("busy")


@pytest.mark.parametrize("scam", [False, True])
def test_a_link_that_dies_later_ends_it(
    admin: TestClient, owner_engine: Engine, app_sessions: sessionmaker[Session], scam: bool
) -> None:
    _asked(admin)
    text_ = SCAM_TEXT if scam else GOOD_TEXT
    role = _posted(admin, job_url=DOUBTFUL, ad_text=text_)
    _confirm(admin, role)
    before = "unverified" if scam else "verified"
    # Still open: it stands, for a red flag that was confirmed too.
    _night(owner_engine, app_sessions, lambda: httpx.Response(200))
    shown = _shown(admin)
    assert (shown["status"], shown["confirmed_by_moderator"]) == (before, {"reason": REASON})
    _night(owner_engine, app_sessions, lambda: httpx.Response(404))
    if scam:
        assert _public(admin) == []
    else:
        shown = _shown(admin)
        assert (shown["status"], shown["confirmed_by_moderator"]) == ("unverified", None)
    # And a link that opens again doesn't bring it back.
    _night(owner_engine, app_sessions, lambda: httpx.Response(200))
    assert [r["status"] for r in _public(admin)] == ([] if scam else ["unverified"])


def test_a_warning_since_the_page_was_opened_is_looked_at_first(
    admin: TestClient, owner_engine: Engine, app_sessions: sessionmaker[Session]
) -> None:
    _asked(admin)
    role = _posted(admin, job_url=DOUBTFUL)
    _night(owner_engine, app_sessions, lambda: httpx.Response(404))
    r = _confirm(admin, role)
    assert r.status_code == 409 and "Look at it again" in r.json()["detail"]
    now = _shown(admin)
    assert (now["status"], now["confirmed_by_moderator"]) == ("unverified", None)
    # A page from before this rule says nothing about warnings.
    assert _confirm(admin, now, warnings=[]).status_code == 409
    assert _confirm(admin, now).json()["status"] == "verified"


def test_a_dead_link_the_moderator_saw_or_a_failed_lookup_does_not_end_it(
    admin: TestClient, owner_engine: Engine, app_sessions: sessionmaker[Session]
) -> None:
    _asked(admin, status=404)
    role = _posted(admin, job_url=DOUBTFUL)
    assert {c["id"]: c["result"] for c in role["checks"]}["link_resolves"] == "warn"
    _confirm(admin, role)
    _night(owner_engine, app_sessions, lambda: httpx.Response(404))
    assert _shown(admin)["status"] == "verified"
    _night(owner_engine, app_sessions, _down)
    assert _shown(admin)["status"] == "verified"


def test_a_new_warning_in_the_ads_text_ends_it(admin: TestClient) -> None:
    role = _posted(admin, job_url=DOUBTFUL)
    _confirm(admin, role)
    _asked(admin)
    r = _edit(admin, role, ad_text="Tausi Analytics is hiring. Write to tausi.hr@gmail.com").json()
    assert r["role"]["confirmed_by_moderator"] is None
    assert "confirmation ended with this. Its label is now Unverified." in r["message"]


@pytest.mark.parametrize(("then", "stands"), [("unknown", True), ("skip", True), ("warn", False)])
def test_a_new_list_of_platforms_ends_it_only_with_a_new_warning(
    admin: TestClient,
    owner_engine: Engine,
    database_urls: tuple[str, str],
    then: str,
    stands: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    role = _posted(admin, job_url=DOUBTFUL)
    _confirm(admin, role)

    def rules(checks: list[dict[str, str]], url: str, company: str) -> list[dict[str, str]]:
        return [c | {"result": then} if c["id"] == "domain_match" else c for c in checks]

    was = {"domain_match": "pass", "link_host": "unknown"}  # as when it was confirmed
    checks = [c | {"result": was.get(c["id"], c["result"])} for c in role["checks"]]
    with owner_engine.begin() as c:
        c.execute(
            text("UPDATE board_roles SET checks = CAST(:c AS jsonb) WHERE id = :r"),
            {"c": json.dumps(checks), "r": role["id"]},
        )
    monkeypatch.setattr(relink, "relink", rules)
    assert relink.apply(database_urls[0]) == 1
    shown = _shown(admin)
    assert (shown["confirmed_by_moderator"] is not None) is stands
    assert shown["status"] == ("verified" if stands else "unverified")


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
