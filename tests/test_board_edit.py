"""A moderator corrects a role on the board: who may, and what follows from it."""

import logging
import uuid
from typing import Any

import httpx
import httpx2
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.jobs import daily
from app.services.checking import OUTBOUND_PER_ACTOR
from app.services.email import EmailMessage, Mailer
from app.services.lookups import Fetcher
from app.services.verify import NOT_READ, TEXT_LABELS
from tests.factories import make_board_role, make_user
from tests.test_board import (
    GOOD_TEXT,
    PUBLIC,
    SCAM_TEXT,
    SENTINEL,
    _established,
    _join,
    _make_admin,
    _post,
    _public,
    _second_client,
    fake_fetcher,
)
from tests.test_board_rls import _scalar
from tests.test_change_races import after

FIELDS = ("title", "company_name", "job_url", "location", "remote", "deadline")
URL = "https://www.tausi.co.ke/careers/data-analyst"
ABROAD = "We recruit drivers for work abroad in Dubai. Apply on our careers page."


@pytest.fixture
def admin(client: TestClient, outbox: list[EmailMessage], owner_engine: Engine) -> TestClient:
    client.app.state.fetcher = fake_fetcher()  # type: ignore[attr-defined]
    _join(client, outbox, "kazimod")
    _established(owner_engine, "kazimod")
    _make_admin(owner_engine, "kazimod")
    return client


def _asked(c: TestClient, status: int = 200) -> list[str]:
    """Every address looked up from now on."""
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(request.headers["host"] + request.url.path)
        if request.headers["host"] == "rdap.org":
            return httpx.Response(
                200, json={"events": [{"eventAction": "registration", "eventDate": "2010-01-01"}]}
            )
        return httpx.Response(status)

    c.app.state.fetcher = Fetcher(  # type: ignore[attr-defined]
        lambda host, port: [PUBLIC], httpx.MockTransport(handler)
    )
    return asked


def _edit(c: TestClient, role: dict[str, Any], **changes: object) -> httpx2.Response:
    before = {k: role[k] for k in FIELDS}
    return c.patch(f"/api/admin/board/{role['id']}", json={**before, **changes, "before": before})


def _posted(c: TestClient, **fields: object) -> dict[str, Any]:
    r = _post(c, **fields)
    assert r.status_code == 201, r.text
    return dict(r.json()["role"])


def _checks(role: dict[str, Any]) -> dict[str, str]:
    return {c["id"]: c["result"] for c in role["checks"]}


def test_an_admin_corrects_the_words_and_nothing_is_looked_up(admin: TestClient) -> None:
    role = _posted(admin)
    asked = _asked(admin)
    r = _edit(admin, role, title="  Senior Data Analyst ", location=" ", remote=True)
    assert r.status_code == 200, r.text
    assert r.json()["message"] == "Saved."
    [shown] = _public(admin)
    assert (shown["title"], shown["location"], shown["remote"]) == (
        "Senior Data Analyst",
        None,
        True,
    )
    for same in ("status", "checks", "checked_at", "posted_by", "created_at"):
        assert shown[same] == role[same]
    assert asked == []


def test_everyone_else_gets_404(
    admin: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    role = _posted(admin)
    other = _join(_second_client(admin), outbox, "someone")
    theirs = make_board_role(owner_engine, None)
    assert _edit(other, role, title="Mine now").status_code == 404
    assert _edit(other, {**role, "id": theirs}, title="x").status_code == 404
    # Not even the person who posted it, and not an admin whose email isn't confirmed.
    posted = _posted(other, job_url="https://www.tausi.co.ke/careers/2")
    assert _edit(other, posted, title="x").status_code == 404
    with owner_engine.begin() as c:
        c.execute(
            text(
                "UPDATE users SET is_admin = true, email_verified_at = NULL "
                "WHERE handle = 'someone'"
            )
        )
    assert _edit(other, role, title="x").status_code == 404
    assert _edit(admin, {**role, "id": uuid.uuid4()}, title="x").status_code == 404
    signed_out = _second_client(admin)
    assert _edit(signed_out, role, title="x").status_code == 401
    assert [r["title"] for r in _public(admin) if r["id"] == role["id"]] == ["Data Analyst"]


def test_a_new_link_is_checked_and_the_label_follows(admin: TestClient) -> None:
    role = _posted(admin)
    assert role["status"] == "verified"
    asked = _asked(admin, status=404)
    r = _edit(admin, role, job_url="https://jobs.example.com/77#top")
    edited = r.json()["role"]
    assert edited["job_url"] == "https://jobs.example.com/77"
    assert "jobs.example.com/77" in asked and "rdap.org/domain/example.com" in asked
    assert edited["status"] == "unverified"
    assert "Its label is now Unverified." in r.json()["message"]
    checks = _checks(edited)
    assert checks["link_resolves"] == "warn" and checks["domain_match"] != "pass"
    # Nobody has read the ad behind the new link.
    assert [checks[i] for i in TEXT_LABELS] == ["skip"] * 4
    assert {c["detail"] for c in edited["checks"] if c["result"] == "skip"} == {NOT_READ}
    assert edited["checked_at"] > role["checked_at"]
    assert _public(admin)[0]["status"] == "unverified"
    # The right link alone doesn't earn the label again: the ad has to be read.
    _asked(admin)
    again = _edit(admin, edited, job_url=URL).json()["role"]
    assert again["status"] == "unverified"
    read = _edit(admin, again, ad_text=GOOD_TEXT).json()["role"]
    assert read["status"] == "verified"


def test_a_new_company_name_is_compared_without_opening_the_link_again(admin: TestClient) -> None:
    role = _posted(admin)
    asked = _asked(admin)
    edited = _edit(admin, role, company_name="Baobab Bank").json()["role"]
    checks = _checks(edited)
    assert checks["domain_match"] != "pass" and edited["status"] == "unverified"
    assert (checks["link_resolves"], checks["domain_age"]) == ("pass", "pass")
    assert edited["checked_at"] == role["checked_at"]
    assert asked == []


def test_the_ads_text_is_checked_once_and_never_kept(
    admin: TestClient, owner_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    role = _posted(admin, ad_text="")
    assert role["status"] == "unverified"
    asked = _asked(admin)
    with caplog.at_level(logging.DEBUG):
        r = _edit(admin, role, ad_text=f"Send your CV to hr@tausi.co.ke. {SENTINEL}")
        assert r.json()["role"]["status"] == "verified"
        assert r.json()["role"]["notes"] == ["Apply by email"]
        assert asked == []  # the link is the same one
        scam = _edit(admin, role, ad_text=SCAM_TEXT)
    assert scam.json()["role"]["status"] == "flagged"
    assert "off the board" in scam.json()["message"] and _public(admin) == []
    # A flag stays with a new link, until the text is read again.
    moved = _edit(admin, role, job_url=f"{URL}-2").json()["role"]
    assert (moved["status"], _checks(moved)["fee_language"]) == ("flagged", "flag")
    clear = _edit(admin, moved, ad_text=GOOD_TEXT).json()["role"]
    assert clear["status"] == "verified" and len(_public(admin)) == 1
    with owner_engine.connect() as c:
        for table in ("board_roles", "board_edits"):
            rows = c.execute(text(f"SELECT t::text FROM {table} t")).scalars()  # noqa: S608
            assert SENTINEL not in " ".join(rows)
    assert SENTINEL not in caplog.text


def test_an_agency_named_with_the_text_is_looked_up_and_not_kept(
    admin: TestClient, owner_engine: Engine
) -> None:
    admin.post("/api/admin/nea", json={"csv": "Name,Status\nSafari Recruiters Ltd,Licensed\n"})
    role = _posted(admin)
    sent = _edit(admin, role, ad_text=ABROAD, agency_name="Safari Recruiters").json()["role"]
    assert _checks(sent)["overseas_recruiter"] == "pass"
    assert "Safari" not in str(sent)
    alone = _edit(admin, role, ad_text=ABROAD).json()["role"]
    assert _checks(alone)["overseas_recruiter"] == "flag"


def test_a_note_outlives_an_edit_and_a_given_location_ends_its_own(admin: TestClient) -> None:
    role = _posted(admin, location=None, ad_text="Send your CV to hr@tausi.co.ke.")
    assert role["notes"] == ["Location not given", "Apply by email"]
    edited = _edit(admin, role, location="Nairobi").json()["role"]
    assert (edited["notes"], edited["status"]) == (["Apply by email"], "verified")
    # It was about the ad behind the old link.
    moved = _edit(admin, edited, job_url="https://www.tausi.co.ke/careers/moved").json()["role"]
    assert moved["notes"] == []


def test_a_red_flag_about_an_agency_is_not_edited_away(admin: TestClient) -> None:
    nea = {"csv": "Name,Status\nSafari Recruiters Ltd,Licensed\n"}
    assert admin.post("/api/admin/nea", json=nea).status_code == 200
    role = _posted(admin, ad_text=ABROAD)
    assert (role["status"], _checks(role)["overseas_recruiter"]) == ("flagged", "flag")
    still = _edit(admin, role, company_name="Tausi Recruiters").json()["role"]
    assert (still["status"], _checks(still)["overseas_recruiter"]) == ("flagged", "flag")
    listed = _edit(admin, still, company_name="Safari Recruiters").json()["role"]
    assert _checks(listed)["overseas_recruiter"] == "pass"
    # It was never approved, so it waits for that.
    assert (listed["approved"], listed["status"]) == (False, "unverified")
    assert _public(admin) == []
    # The agency on the ad isn't stored: a licensed one doesn't cover another company.
    moved = _edit(admin, listed, company_name="Tausi Analytics").json()["role"]
    assert _checks(moved)["overseas_recruiter"] == "unknown"


def test_a_hidden_role_stays_hidden_and_restore_gives_the_new_label(
    admin: TestClient,
) -> None:
    role = _posted(admin)
    assert admin.post(f"/api/admin/board/{role['id']}/hide").status_code == 200
    _asked(admin, status=404)
    edited = _edit(admin, role, job_url="https://www.tausi.co.ke/careers/gone").json()["role"]
    assert edited["status"] == "hidden" and _public(admin) == []
    restored = admin.post(f"/api/admin/board/{role['id']}/restore").json()
    assert restored["status"] == "unverified"


def test_a_link_already_on_the_board_is_refused(admin: TestClient, owner_engine: Engine) -> None:
    role = _posted(admin)
    make_board_role(owner_engine, None, url="https://www.tausi.co.ke/careers/2", approved=False)
    r = _edit(admin, role, job_url="https://www.tausi.co.ke/careers/2")
    assert (r.status_code, r.json()["detail"]) == (409, "That link is already on the board.")
    assert _public(admin)[0]["job_url"] == URL


def test_a_link_shared_while_the_new_one_was_looked_up_is_refused(
    admin: TestClient, owner_engine: Engine
) -> None:
    role = _posted(admin)
    new = "https://www.tausi.co.ke/careers/2"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.headers["host"] != "rdap.org":
            make_board_role(owner_engine, None, url=new)
        return httpx.Response(200, json={})

    admin.app.state.fetcher = Fetcher(  # type: ignore[attr-defined]
        lambda host, port: [PUBLIC], httpx.MockTransport(handler)
    )
    r = _edit(admin, role, job_url=new)
    assert (r.status_code, r.json()["detail"]) == (409, "That link is already on the board.")


def test_nobody_overwrites_a_change_they_have_not_seen(
    admin: TestClient, owner_engine: Engine
) -> None:
    role = _posted(admin)
    assert _edit(admin, role, title="First").status_code == 200
    second = _edit(admin, role, location="Mombasa")
    assert second.status_code == 409 and "after you opened it" in second.json()["detail"]
    [shown] = _public(admin)
    assert (shown["title"], shown["location"]) == ("First", "Nairobi")
    # Also when both press Save at the same moment.
    r = after(
        owner_engine,
        "UPDATE board_roles SET deadline = current_date + 9 WHERE id = :id",
        role["id"],
        lambda: _edit(admin, {**role, "title": "First"}, title="Second"),
    )
    assert r.status_code == 409


def test_a_role_archived_meanwhile_is_not_edited(admin: TestClient, owner_engine: Engine) -> None:
    role = _posted(admin)
    r = after(
        owner_engine,
        "UPDATE board_roles SET status = 'archived', archived_at = now() WHERE id = :id",
        role["id"],
        lambda: _edit(admin, role, title="x"),
    )
    assert (r.status_code, r.json()["detail"]) == (409, "That role is already archived.")


def test_checks_stored_by_the_daily_job_meanwhile_are_kept(
    admin: TestClient, owner_engine: Engine
) -> None:
    role = _posted(admin)
    r = after(
        owner_engine,
        "UPDATE board_roles SET status = 'unverified', checks = jsonb_set(checks, '{4,result}', "
        "'\"warn\"') WHERE id = :id",
        role["id"],
        lambda: _edit(admin, role, company_name="Tausi Analytics Ltd"),
    )
    assert r.status_code == 200, r.text
    edited = r.json()["role"]
    assert (_checks(edited)["link_resolves"], edited["status"]) == ("warn", "unverified")


def test_the_daily_job_never_puts_an_old_links_result_beside_a_new_link(
    settings: Settings, owner_engine: Engine, app_sessions: sessionmaker[Session]
) -> None:
    role = make_board_role(owner_engine, None, url="https://old.example/1")
    with owner_engine.begin() as c:
        c.execute(text("UPDATE board_roles SET checked_at = now() - interval '3 days'"))

    def handler(request: httpx.Request) -> httpx.Response:
        with owner_engine.begin() as c:
            c.execute(text("UPDATE board_roles SET job_url = 'https://new.example/1'"))
        return httpx.Response(404)

    fetcher = Fetcher(lambda host, port: [PUBLIC], httpx.MockTransport(handler))
    mailer = Mailer(app_sessions, settings, lambda m: None)
    counts = daily.run(app_sessions, mailer, settings, fetcher)
    assert counts.links_rechecked == 0
    with owner_engine.connect() as c:
        row = c.execute(
            text("SELECT status, checked_at < now() - interval '1 day' FROM board_roles")
        )
        assert tuple(row.one()) == ("verified", True), role


def test_when_lookups_are_paused_the_old_result_does_not_stay(admin: TestClient) -> None:
    role = _posted(admin)
    limiter = admin.app.state.limiter  # type: ignore[attr-defined]
    uid = admin.get("/api/auth/me").json()["id"]
    for _ in range(OUTBOUND_PER_ACTOR.count):
        limiter.hit(OUTBOUND_PER_ACTOR, f"user:{uid}")
    r = _edit(admin, role, job_url="https://www.tausi.co.ke/careers/3")
    assert _checks(r.json()["role"])["link_resolves"] == "unknown"
    assert r.json()["role"]["status"] == "unverified"
    assert "couldn't be looked up just now" in r.json()["message"]


@pytest.mark.parametrize(
    "bad",
    [
        {"title": " "},
        {"company_name": ""},
        {"job_url": "javascript:alert(1)"},
        {"deadline": "2020-01-01"},
        {"location": "x" * 101},
        {"status": "verified"},
        {"checks": []},
    ],
)
def test_the_fields_have_the_rules_of_a_new_post(admin: TestClient, bad: dict[str, object]) -> None:
    role = _posted(admin)
    assert _edit(admin, role, **bad).status_code == 422
    assert _public(admin)[0]["title"] == role["title"]


def test_who_edited_and_when_is_for_moderators_only(
    admin: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    role = _posted(admin)
    assert _edit(admin, role, title="Data Analyst").json()["message"] == "Nothing was changed."
    edited = _edit(admin, role, title="Analyst").json()["role"]
    assert edited["edited"]["by"] == "kazimod"
    again = _edit(admin, edited, title="Data Scientist").json()["role"]
    assert again["edited"]["at"] > edited["edited"]["at"]
    admin.post(f"/api/admin/board/{role['id']}/hide")
    [hidden] = admin.get("/api/admin/queue").json()["withdrawn"]
    assert hidden["edited"] == again["edited"]
    admin.post(f"/api/admin/board/{role['id']}/restore")
    other = _second_client(admin)
    for seen in (_public(other)[0], other.get(f"/api/board/{role['id']}").json()):
        assert "edited" not in seen
    # It's theirs too: in their own export, and without a name once they leave.
    assert len(admin.get("/api/account/export").json()["board_edits"]) == 2
    with owner_engine.begin() as c:
        c.execute(text("DELETE FROM users WHERE handle = 'kazimod'"))
        assert c.scalar(text("SELECT count(*) FROM board_edits WHERE edited_by IS NULL")) == 2


def test_a_copy_in_someones_tracker_stays_as_it_was(admin: TestClient) -> None:
    role = _posted(admin)
    saved = admin.post(f"/api/board/{role['id']}/save").json()
    _edit(admin, role, title="Changed", company_name="Other")
    kept = admin.get(f"/api/applications/{saved['id']}").json()
    assert (kept["role_title"], kept["company_name"]) == ("Data Analyst", "Tausi Analytics")


def test_the_database_itself_keeps_edits_to_moderators(
    owner_engine: Engine, app_sessions: sessionmaker[Session]
) -> None:
    poster, other = make_user(owner_engine), make_user(owner_engine)
    admin = make_user(owner_engine, admin=True, verified=True)
    role = make_board_role(owner_engine, poster)
    note = "INSERT INTO board_edits (board_role_id, edited_by) VALUES (:r, :u) RETURNING 1"
    for who, name in ((poster, poster), (other, other), (admin, other)):
        with pytest.raises(DBAPIError, match="row-level security"):
            _scalar(app_sessions, who, note, {"r": role, "u": name}, commit=True)
    assert _scalar(app_sessions, admin, note, {"r": role, "u": admin}, commit=True) == 1
    count = "SELECT count(*) FROM board_edits"
    assert _scalar(app_sessions, admin, count) == 1
    assert [_scalar(app_sessions, who, count) for who in (poster, other, None)] == [0, 0, 0]
    change = "UPDATE board_roles SET title = 'x' WHERE id = :r RETURNING 1"
    assert _scalar(app_sessions, poster, change, {"r": role}, commit=True) is None
    for sql in ("UPDATE board_edits SET edited_by = NULL", "DELETE FROM board_edits"):
        with pytest.raises(DBAPIError, match="permission denied"):
            _scalar(app_sessions, admin, sql, commit=True)
