"""The board API: posting through the checks, review, browsing, saving, reports, admin."""

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

import httpx
import httpx2
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.config import Settings
from app.db import set_session_user
from app.main import create_app
from app.routers.board import REPORTS_PER_USER, _refuse_past_daily_posts
from app.services.checking import OUTBOUND_PER_ACTOR
from app.services.digest import today_eat
from app.services.email import EmailMessage
from app.services.lookups import Fetcher
from app.services.ratelimit import RateLimiter
from tests.helpers import PASSWORD, login, signup, token_from

PUBLIC = "93.184.215.14"
SENTINEL = "zq-sentinel-ad-text-7731"
GOOD_TEXT = f"Tausi Analytics is hiring. Apply on our careers page. {SENTINEL}"
SCAM_TEXT = f"Pay a registration fee of KSh 1,000 to M-Pesa till 889900. {SENTINEL}"


def fake_fetcher() -> Fetcher:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.headers["host"] == "rdap.org":
            return httpx.Response(
                200, json={"events": [{"eventAction": "registration", "eventDate": "2010-01-01"}]}
            )
        return httpx.Response(200)

    return Fetcher(lambda host, port: [PUBLIC], httpx.MockTransport(handler))


@pytest.fixture
def board_client(client: TestClient) -> TestClient:
    client.app.state.fetcher = fake_fetcher()  # type: ignore[attr-defined]
    return client


def _second_client(board_client: TestClient) -> TestClient:
    other = TestClient(board_client.app, base_url="http://localhost:8000")
    return other


def _join(c: TestClient, outbox: list[EmailMessage], handle: str) -> TestClient:
    login(c, signup(c, outbox, handle))
    return c


def _established(owner: Engine, handle: str, approved_posts: int = 2) -> None:
    """Older than 7 days with approved posts: skips the review queue."""
    with owner.begin() as c:
        uid = c.execute(
            text(
                "UPDATE users SET created_at = now() - interval '8 days' "
                "WHERE handle = :h RETURNING id"
            ),
            {"h": handle},
        ).scalar_one()
        for i in range(approved_posts):
            c.execute(
                text(
                    "INSERT INTO board_roles (posted_by, title, company_name, job_url, "
                    "company_domain, status, approved_at, created_at) VALUES (:u, 'Old', 'Old', "
                    ":url, 'old.co.ke', 'archived', now(), now() - interval '3 days')"
                ),
                {"u": uid, "url": f"https://old.co.ke/{handle}/{i}"},
            )


def _make_admin(owner: Engine, handle: str) -> None:
    with owner.begin() as c:
        c.execute(text("UPDATE users SET is_admin = true WHERE handle = :h"), {"h": handle})


def _post(c: TestClient, **fields: object) -> httpx2.Response:
    body = {
        "title": "Data Analyst",
        "company_name": "Tausi Analytics",
        "job_url": "https://www.tausi.co.ke/careers/data-analyst",
        "location": "Nairobi",
        "ad_text": GOOD_TEXT,
        **fields,
    }
    return c.post("/api/board", json=body)


def _public(c: TestClient, query: str = "") -> list[dict[str, object]]:
    r = c.get(f"/api/board{query}")
    assert r.status_code == 200, r.text
    return list(r.json()["items"])


def test_board_is_public_and_starts_empty(board_client: TestClient) -> None:
    assert _public(board_client) == []


def test_posting_needs_a_confirmed_account(
    board_client: TestClient, outbox: list[EmailMessage]
) -> None:
    assert _post(board_client).status_code == 401
    board_client.post(
        "/api/auth/signup",
        json={"email": "new@example.com", "password": PASSWORD, "handle": "newbie"},
    )
    login(board_client, "new@example.com")
    r = _post(board_client)
    assert r.status_code == 403
    assert "Confirm your email" in r.json()["detail"]
    # Confirmed but no handle chosen yet: nothing to show the post with.
    assert "Hi,\n" in outbox[-1].text and "new-" not in outbox[-1].text
    board_client.post("/api/auth/verify-email", json={"token": token_from(outbox[-1])})
    r = _post(board_client)
    assert r.status_code == 409
    assert "Choose your public handle" in r.json()["detail"]


def test_link_is_required_and_must_be_web(
    board_client: TestClient, outbox: list[EmailMessage]
) -> None:
    me = _join(board_client, outbox, "poster")
    assert _post(me, job_url="").status_code == 422
    assert _post(me, job_url="javascript:alert(1)").status_code == 422
    yesterday = (today_eat() - timedelta(days=1)).isoformat()
    assert _post(me, deadline=yesterday).status_code == 422


def test_new_accounts_wait_for_review_then_an_admin_approves(
    board_client: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    me = _join(board_client, outbox, "poster")
    r = _post(me)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["role"]["status"] == "verified"
    assert body["role"]["pending_review"] is True
    assert "moderator" in body["message"]
    role_id = body["role"]["id"]

    anon = _second_client(board_client)
    assert _public(anon) == []
    assert anon.get(f"/api/board/{role_id}").status_code == 404
    mine = me.get("/api/board/mine").json()["items"]
    assert [m["id"] for m in mine] == [role_id]

    admin = _join(_second_client(board_client), outbox, "kazimod")
    _make_admin(owner_engine, "kazimod")
    pending = admin.get("/api/admin/queue").json()["pending"]
    assert [p["id"] for p in pending] == [role_id]
    assert admin.post(f"/api/admin/board/{role_id}/approve").status_code == 200
    # Approved: it leaves the queue (only unapproved posts wait there).
    assert admin.get("/api/admin/queue").json()["pending"] == []

    listed = _public(anon)
    assert [x["id"] for x in listed] == [role_id]
    assert listed[0]["posted_by"] == "poster"
    assert listed[0]["pending_review"] is False


def test_established_posters_go_straight_on_the_board(
    board_client: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    me = _join(board_client, outbox, "regular")
    _established(owner_engine, "regular")
    r = _post(me)
    assert r.status_code == 201
    assert r.json()["role"]["pending_review"] is False
    assert len(_public(_second_client(board_client))) == 1


def test_one_approved_post_is_not_enough(
    board_client: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    me = _join(board_client, outbox, "almost")
    _established(owner_engine, "almost", approved_posts=1)
    assert _post(me).json()["role"]["pending_review"] is True


def test_flagged_posts_never_reach_the_board_but_the_poster_sees_why(
    board_client: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    me = _join(board_client, outbox, "regular")
    _established(owner_engine, "regular")
    r = _post(me, ad_text=SCAM_TEXT)
    assert r.status_code == 201
    role = r.json()["role"]
    assert role["status"] == "flagged"
    assert "Not posted" in r.json()["message"]
    fee = next(c for c in role["checks"] if c["id"] == "fee_language")
    assert fee["result"] == "flag"
    assert _public(_second_client(board_client)) == []
    assert me.get(f"/api/board/{role['id']}").json()["status"] == "flagged"


def test_ad_text_is_never_stored_or_logged(
    board_client: TestClient,
    outbox: list[EmailMessage],
    owner_engine: Engine,
    caplog: pytest.LogCaptureFixture,
) -> None:
    me = _join(board_client, outbox, "regular")
    _established(owner_engine, "regular")
    with caplog.at_level(logging.DEBUG):
        overseas = f"Housemaids wanted in Dubai, visa and air ticket provided. {SENTINEL}"
        assert _post(me, ad_text=SCAM_TEXT, agency_name="Sentinel Agency").status_code == 201
        r = _post(me, job_url="https://x.co.ke/2", ad_text=overseas, agency_name="Sentinel Agency")
        assert r.status_code == 201
        overseas_check = next(
            c for c in r.json()["role"]["checks"] if c["id"] == "overseas_recruiter"
        )
        assert overseas_check["result"] in ("flag", "unknown")
    with owner_engine.connect() as c:
        dump = c.execute(text("SELECT string_agg(b::text, ' ') FROM board_roles b")).scalar_one()
    assert SENTINEL not in dump and "Sentinel Agency" not in dump
    assert SENTINEL not in caplog.text


def _link(i: int) -> str:
    return f"https://www.tausi.co.ke/jobs/{i}"


def posted_today(owner: Engine, handle: str, count: int) -> None:
    """Rows only: as after a restart, when the limiter has forgotten."""
    with owner.begin() as c:
        c.execute(
            text(
                "INSERT INTO board_roles (posted_by, title, company_name, job_url, "
                "company_domain, status) SELECT u.id, 'Old', 'Old', 'https://old.co.ke/' || n, "
                "'old.co.ke', 'unverified' FROM users u, generate_series(1, :n) n "
                "WHERE u.handle = :h"
            ),
            {"h": handle, "n": count},
        )


def _refused_at(c: TestClient, limit: int) -> None:
    r = _post(c, job_url=_link(999))
    assert r.status_code == 429
    assert r.json()["detail"].startswith(f"You can share up to {limit} roles a day.")


def test_ten_posts_a_day(board_client: TestClient, outbox: list[EmailMessage]) -> None:
    me = _join(board_client, outbox, "busy")
    for i in range(10):
        assert _post(me, job_url=_link(i)).status_code == 201
    _refused_at(me, 10)


def test_fifty_posts_a_day_for_an_admin(
    board_client: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    admin = _join(board_client, outbox, "kazimod")
    _make_admin(owner_engine, "kazimod")
    for i in range(50):
        assert _post(admin, job_url=_link(i)).status_code == 201
    _refused_at(admin, 50)
    # The rows alone say the same.
    board_client.app.state.limiter.reset()  # type: ignore[attr-defined]
    _refused_at(admin, 50)


def test_an_admin_no_more_is_back_on_ten_at_once(
    board_client: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    admin = _join(board_client, outbox, "kazimod")
    _make_admin(owner_engine, "kazimod")
    for i in range(11):
        assert _post(admin, job_url=_link(i)).status_code == 201
    with owner_engine.begin() as c:
        c.execute(text("UPDATE users SET is_admin = false WHERE handle = 'kazimod'"))
    _refused_at(admin, 10)


def test_an_unconfirmed_admin_has_the_limit_of_everyone_else(
    board_client: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    # The site refuses them before this; the limit must not lean on that.
    _join(board_client, outbox, "kazimod")
    _make_admin(owner_engine, "kazimod")
    with owner_engine.begin() as c:
        uid = c.execute(
            text("UPDATE users SET email_verified_at = NULL WHERE handle = 'kazimod' RETURNING id")
        ).scalar_one()
    with board_client.app.state.sessionmaker() as db:  # type: ignore[attr-defined]
        set_session_user(db, uid)
        limit = _refuse_past_daily_posts(db, RateLimiter(), uid, datetime.now(UTC))
    assert limit.count == 10


@pytest.mark.parametrize(("admin", "limit"), [(False, 10), (True, 50)])
def test_posts_at_once_never_pass_the_limit(
    board_client: TestClient,
    outbox: list[EmailMessage],
    owner_engine: Engine,
    admin: bool,
    limit: int,
) -> None:
    me = _join(board_client, outbox, "kazimod")
    if admin:
        _make_admin(owner_engine, "kazimod")
    posted_today(owner_engine, "kazimod", limit - 1)
    # Both are past the first count before either is stored.
    both = Barrier(2, timeout=10)

    def opens(request: httpx.Request) -> httpx.Response:
        if request.method == "HEAD":
            both.wait()
        return httpx.Response(200, json={"events": []})

    board_client.app.state.fetcher = Fetcher(  # type: ignore[attr-defined]
        lambda host, port: [PUBLIC], httpx.MockTransport(opens)
    )
    with ThreadPoolExecutor(2) as pool:
        answers = list(pool.map(lambda i: _post(me, job_url=_link(i)).status_code, range(2)))
    assert sorted(answers) == [201, 429]


def test_the_same_link_is_posted_once(
    board_client: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    me = _join(board_client, outbox, "first")
    assert _post(me).status_code == 201
    other = _join(_second_client(board_client), outbox, "second")
    # The first copy is still pending (invisible to "second"): the unique index catches it.
    r = _post(other, job_url="https://www.tausi.co.ke/careers/data-analyst#apply")
    assert r.status_code == 409
    assert _post(me).status_code == 409


def test_filters(
    board_client: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    me = _join(board_client, outbox, "regular")
    _established(owner_engine, "regular")
    soon = (today_eat() + timedelta(days=3)).isoformat()
    later = (today_eat() + timedelta(days=40)).isoformat()
    _post(me, title="Remote SRE", job_url="https://www.tausi.co.ke/1", remote=True, deadline=soon)
    _post(me, title="Mombasa Clerk", job_url="https://www.tausi.co.ke/2", location="Mombasa")
    _post(me, title="Nairobi Analyst", job_url="https://www.tausi.co.ke/3", deadline=later)
    _post(me, title="Unverified", job_url="https://www.tausi.co.ke/4", ad_text="")
    with owner_engine.begin() as c:  # a past deadline the daily job hasn't archived yet
        c.execute(text("UPDATE board_roles SET deadline = current_date - 2 WHERE title = 'Old'"))
    anon = _second_client(board_client)

    def titles(q: str) -> set[object]:
        return {x["title"] for x in _public(anon, q)}

    assert titles("") == {"Remote SRE", "Mombasa Clerk", "Nairobi Analyst", "Unverified"}
    assert titles("?remote=true") == {"Remote SRE"}
    assert titles("?location=mombasa") == {"Mombasa Clerk"}
    assert titles("?q=analyst") == {"Nairobi Analyst"}
    assert titles("?q=%25") == set()  # LIKE wildcards are escaped
    assert titles("?due_within_days=7") == {"Remote SRE"}
    assert "Unverified" not in titles("?verified_only=true")


def test_notes_are_beside_the_checks_and_not_in_the_label(
    board_client: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    me = _join(board_client, outbox, "regular")
    _established(owner_engine, "regular")
    by_email = f"Send your CV to hr@tausi.co.ke. {SENTINEL}"
    url = "https://www.tausi.co.ke/careers"
    noted = _post(me, job_url=f"{url}/1", location=None, ad_text=by_email).json()["role"]
    assert noted["notes"] == ["Location not given", "Apply by email"]
    assert noted["status"] == "verified"
    assert "note" not in {c["result"] for c in noted["checks"]}
    remote = _post(me, job_url=f"{url}/2", location=None, remote=True).json()["role"]
    assert remote["notes"] == []
    assert _post(me, job_url=f"{url}/3").json()["role"]["notes"] == []
    # A role from before the notes, with nothing stored about them.
    with owner_engine.begin() as c:
        c.execute(text("UPDATE board_roles SET checks = '[]' WHERE id = :r"), {"r": noted["id"]})
    assert me.get(f"/api/board/{noted['id']}").json()["notes"] == ["Location not given"]

    checked = me.post("/api/check", json={"text": by_email, "company": "Tausi"}).json()
    assert checked["notes"] == ["Apply by email"]


def test_save_to_tracker(
    board_client: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    poster = _join(board_client, outbox, "regular")
    _established(owner_engine, "regular")
    role_id = _post(poster).json()["role"]["id"]
    seeker = _join(_second_client(board_client), outbox, "seeker")
    r = seeker.post(f"/api/board/{role_id}/save")
    assert r.status_code == 201, r.text
    app = r.json()
    assert app["source"] == "board" and app["board_role_id"] == role_id
    assert app["role_title"] == "Data Analyst" and app["stage"] == "saved"
    again = seeker.post(f"/api/board/{role_id}/save")
    assert again.status_code == 200 and again.json()["id"] == app["id"]
    assert seeker.get("/api/applications").json()["total"] == 1


def test_cannot_save_a_role_that_is_not_on_the_board(
    board_client: TestClient, outbox: list[EmailMessage]
) -> None:
    poster = _join(board_client, outbox, "poster")
    pending = _post(poster).json()["role"]["id"]
    seeker = _join(_second_client(board_client), outbox, "seeker")
    assert seeker.post(f"/api/board/{pending}/save").status_code == 404


def test_reports_hide_a_role_and_an_admin_restores_it(
    board_client: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    poster = _join(board_client, outbox, "regular")
    _established(owner_engine, "regular")
    role_id = _post(poster).json()["role"]["id"]
    assert poster.post(f"/api/board/{role_id}/report", json={"reason": "fee"}).status_code == 400

    for i in range(3):
        reporter = _join(_second_client(board_client), outbox, f"reporter{i}")
        r = reporter.post(f"/api/board/{role_id}/report", json={"reason": "fake", "note": "odd"})
        assert r.status_code == 201, r.text
        if i == 0:
            again = reporter.post(f"/api/board/{role_id}/report", json={"reason": "fee"})
            assert again.status_code == 409
    assert _public(_second_client(board_client)) == []

    admin = _join(_second_client(board_client), outbox, "kazimod")
    _make_admin(owner_engine, "kazimod")
    hidden = admin.get("/api/admin/queue").json()["hidden"]
    assert [h["id"] for h in hidden] == [role_id]
    assert hidden[0]["report_count"] == 3
    assert [r["reason"] for r in hidden[0]["reports"]] == ["fake"] * 3
    restored = admin.post(f"/api/admin/board/{role_id}/restore")
    assert restored.status_code == 200
    assert restored.json()["status"] == "verified" and restored.json()["report_count"] == 0
    assert len(_public(_second_client(board_client))) == 1


def test_reports_are_limited_per_person(
    board_client: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    poster = _join(board_client, outbox, "regular")
    _established(owner_engine, "regular")
    role_id = _post(poster).json()["role"]["id"]
    busy = _join(_second_client(board_client), outbox, "busyreporter")
    limiter = board_client.app.state.limiter  # type: ignore[attr-defined]
    for _ in range(REPORTS_PER_USER.count):
        limiter.hit(REPORTS_PER_USER, busy.get("/api/auth/me").json()["id"])
    r = busy.post(f"/api/board/{role_id}/report", json={"reason": "fake"})
    assert r.status_code == 429
    other = _join(_second_client(board_client), outbox, "otherreporter")
    assert other.post(f"/api/board/{role_id}/report", json={"reason": "fake"}).status_code == 201


def _about_company(c: TestClient, role_id: str, reason: str = "fake") -> httpx2.Response:
    body = {"about": "company", "reason": reason, "note": "odd"}
    return c.post(f"/api/board/{role_id}/report", json=body)


def test_company_reports_reach_admins_only_and_change_no_role(
    board_client: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    poster = _join(board_client, outbox, "regular")
    _established(owner_engine, "regular")
    url = "https://www.tausi.co.ke/careers"
    first = _post(poster, job_url=f"{url}/1").json()["role"]["id"]
    same = _post(poster, job_url=f"{url}/2", company_name="TAUSI ANALYTICS Ltd.").json()["role"]
    _post(poster, job_url="https://acme.co.ke/1", company_name="Acme")
    assert _about_company(poster, first).status_code == 400  # not through your own post

    people = [_join(_second_client(board_client), outbox, f"reporter{i}") for i in range(3)]
    for person in people:
        r = _about_company(person, first)
        assert r.status_code == 201 and "moderator" in r.json()["detail"], r.text
    # Once per person per company, whichever role it is reported from.
    again = _about_company(people[0], same["id"], "fee")
    assert again.status_code == 409 and "this company" in again.json()["detail"]
    # The role itself can still be reported, by the same person.
    r = people[0].post(f"/api/board/{first}/report", json={"reason": "fee"})
    assert r.status_code == 201

    # Three reports about a company hide nothing and are shown to nobody else.
    assert len(_public(_second_client(board_client))) == 3
    for viewer in (poster, people[0], _second_client(board_client)):
        shown = viewer.get(f"/api/board/{first}").json()
        assert not {k for k in shown if "report" in k} and shown["status"] == "verified"
    assert people[0].get("/api/admin/queue").status_code == 404
    done = {"company_key": "tausianalytics", "seen_until": "2100-01-01T00:00:00Z"}
    assert people[0].post("/api/admin/companies/done", json=done).status_code == 404
    assert _second_client(board_client).post(
        "/api/admin/companies/done", json=done
    ).status_code in (401, 403)

    admin = _join(_second_client(board_client), outbox, "kazimod")
    _make_admin(owner_engine, "kazimod")
    queue = admin.get("/api/admin/queue").json()
    [company] = queue["companies"]
    assert company["company_name"] == "Tausi Analytics"
    assert [r["reason"] for r in company["reports"]] == ["fake"] * 3
    assert {r["id"] for r in company["roles"]} == {first, same["id"]}
    # A role is there from its first report, and still on the board.
    assert [(r["id"], r["report_count"]) for r in queue["reported"]] == [(first, 1)]

    assert admin.post(f"/api/admin/board/{first}/hide").status_code == 200
    queue = admin.get("/api/admin/queue").json()
    assert [r["id"] for r in queue["companies"][0]["roles"]] == [same["id"]]
    assert queue["reported"] == []

    # Done clears what the admin saw, and not a report that came after it.
    done["seen_until"] = company["reports"][1]["created_at"]
    assert admin.post("/api/admin/companies/done", json=done).status_code == 204
    [left] = admin.get("/api/admin/queue").json()["companies"]
    assert [r["created_at"] for r in left["reports"]] == [company["reports"][2]["created_at"]]
    done["seen_until"] = company["reports"][2]["created_at"]
    assert admin.post("/api/admin/companies/done", json=done).status_code == 204
    assert admin.get("/api/admin/queue").json()["companies"] == []
    with owner_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM company_reports")).scalar_one() == 0


def test_company_reports_need_a_confirmed_email_and_share_the_daily_limit(
    board_client: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    poster = _join(board_client, outbox, "regular")
    _established(owner_engine, "regular")
    role_id = _post(poster).json()["role"]["id"]
    busy = _join(_second_client(board_client), outbox, "busyreporter")
    limiter = board_client.app.state.limiter  # type: ignore[attr-defined]
    me = busy.get("/api/auth/me").json()["id"]
    for _ in range(REPORTS_PER_USER.count - 1):
        limiter.hit(REPORTS_PER_USER, me)
    assert _about_company(busy, role_id).status_code == 201
    r = busy.post(f"/api/board/{role_id}/report", json={"reason": "fake"})
    assert r.status_code == 429
    other = _join(_second_client(board_client), outbox, "unconfirmed")
    with owner_engine.begin() as c:
        c.execute(text("UPDATE users SET email_verified_at = NULL WHERE handle = 'unconfirmed'"))
    assert _about_company(other, role_id).status_code == 403
    assert _about_company(_second_client(board_client), role_id).status_code in (401, 403)


def test_bad_report_reason(board_client: TestClient, outbox: list[EmailMessage]) -> None:
    me = _join(board_client, outbox, "someone")
    r = me.post("/api/board/00000000-0000-0000-0000-000000000000/report", json={"reason": "boring"})
    assert r.status_code == 422


def test_admin_hides_and_flagged_stays_flagged(
    board_client: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    poster = _join(board_client, outbox, "regular")
    _established(owner_engine, "regular")
    ok = _post(poster).json()["role"]["id"]
    scam = _post(poster, job_url="https://www.tausi.co.ke/x", ad_text=SCAM_TEXT).json()["role"]
    admin = _join(_second_client(board_client), outbox, "kazimod")
    _make_admin(owner_engine, "kazimod")
    assert admin.post(f"/api/admin/board/{ok}/hide").json()["status"] == "hidden"
    assert _public(_second_client(board_client)) == []
    assert [f["id"] for f in admin.get("/api/admin/queue").json()["flagged"]] == [scam["id"]]
    assert admin.post(f"/api/admin/board/{scam['id']}/approve").status_code == 409
    assert admin.post(f"/api/admin/board/{scam['id']}/restore").status_code == 409


def test_admin_pages_are_hidden_from_everyone_else(
    board_client: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    assert board_client.get("/api/admin/queue").status_code == 401
    me = _join(board_client, outbox, "curious")
    assert me.get("/api/admin/queue").status_code == 404
    assert me.post("/api/admin/nea", json={"csv": "Name\nX"}).status_code == 404
    assert me.get("/api/auth/me").json()["is_admin"] is False


def test_an_admin_address_counts_only_once_confirmed(
    board_client: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    # Someone who signs up first with the admin's address, without its
    # inbox, gets is_admin from ADMIN_EMAILS but never an admin page.
    admin = _join(board_client, outbox, "unconfirmed")
    _make_admin(owner_engine, "unconfirmed")
    with owner_engine.begin() as c:
        c.execute(text("UPDATE users SET email_verified_at = NULL WHERE handle = 'unconfirmed'"))
    assert admin.get("/api/auth/me").json()["is_admin"] is False
    assert admin.get("/api/admin/queue").status_code == 404
    assert admin.get("/api/admin/invites").status_code == 404


def test_poster_deletes_only_their_own(
    board_client: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    poster = _join(board_client, outbox, "regular")
    _established(owner_engine, "regular")
    role_id = _post(poster).json()["role"]["id"]
    other = _join(_second_client(board_client), outbox, "other")
    assert other.delete(f"/api/board/{role_id}").status_code == 404
    assert poster.delete(f"/api/board/{role_id}").status_code == 204
    assert _public(other) == []


def test_nea_upload_feeds_the_overseas_check(
    board_client: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    admin = _join(board_client, outbox, "kazimod")
    _make_admin(owner_engine, "kazimod")
    assert admin.get("/api/auth/me").json()["is_admin"] is True
    csv_text = "﻿Agency Name,Licence Status\nLicensed Partners Ltd,Active\nGone Ltd,Revoked\n"
    r = admin.post("/api/admin/nea", json={"csv": csv_text})
    assert r.status_code == 200 and r.json()["total"] == 2
    assert admin.post("/api/admin/nea", json={"csv": "Company\nX"}).status_code == 422

    _established(owner_engine, "kazimod")
    abroad = "Nurses wanted in Qatar. Visa sponsored. Email jobs@licensedpartners.co.ke"
    ok = _post(
        admin,
        job_url="https://licensedpartners.co.ke/1",
        company_name="Licensed Partners",
        ad_text=abroad,
    ).json()["role"]
    revoked = _post(
        admin, job_url="https://gone.co.ke/1", company_name="Gone Ltd", ad_text=abroad
    ).json()["role"]
    assert ok["status"] == "verified"
    assert revoked["status"] == "flagged"


def test_outbound_lookups_pause_past_the_cap(
    board_client: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    me = _join(board_client, outbox, "regular")
    _established(owner_engine, "regular")
    limiter = board_client.app.state.limiter  # type: ignore[attr-defined]
    actor = f"user:{me.get('/api/auth/me').json()['id']}"
    for _ in range(20):
        limiter.hit(OUTBOUND_PER_ACTOR, actor)
    r = _post(me)
    assert r.json()["lookups_paused"] is True
    assert r.json()["paused_reason"] == "limit"
    resolves = next(c for c in r.json()["role"]["checks"] if c["id"] == "link_resolves")
    assert resolves["result"] == "unknown"


def test_board_reads_are_rate_limited(settings: Settings, app_sessions: object) -> None:
    app = create_app(settings)
    app.state.sessionmaker = app_sessions
    c = TestClient(app, base_url="http://localhost:8000")
    codes = [c.get("/api/board").status_code for _ in range(121)]
    assert codes[:120] == [200] * 120 and codes[120] == 429


def test_lookups_pause_when_every_slot_is_busy(
    board_client: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    from app.services import checking

    me = _join(board_client, outbox, "regular")
    _established(owner_engine, "regular")
    taken = 0
    while checking._lookup_slots.acquire(blocking=False):
        taken += 1
    try:
        r = _post(me)
    finally:
        for _ in range(taken):
            checking._lookup_slots.release()
    assert taken == checking.MAX_CONCURRENT_LOOKUPS
    assert r.status_code == 201 and r.json()["lookups_paused"] is True
    assert r.json()["paused_reason"] == "busy"
    # Slots are given back: the next post looks things up again.
    assert _post(me, job_url="https://www.tausi.co.ke/next").json()["lookups_paused"] is False


def test_deleting_posts_does_not_make_room_for_more_that_day(
    board_client: TestClient, outbox: list[EmailMessage]
) -> None:
    me = _join(board_client, outbox, "reposter")
    codes = []
    for i in range(12):
        r = _post(me, job_url=_link(i))
        codes.append(r.status_code)
        if r.status_code == 201:
            assert me.delete(f"/api/board/{r.json()['role']['id']}").status_code == 204
    assert codes == [201] * 10 + [429] * 2
