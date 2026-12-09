"""Phase 4: invite codes, daily counts and the owner's links."""

import logging
import threading
from datetime import UTC, datetime, time, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db import set_session_token, set_session_user
from app.main import create_app
from app.mcp.tools import TOOLS
from app.services import invites, metrics
from app.services.digest import today_eat
from app.services.email import EmailMessage, Mailer
from tests.conftest import make_settings
from tests.factories import make_board_role, make_user
from tests.helpers import PASSWORD, login, signed_in
from tests.oauth_helpers import Flow
from tests.test_board import _established, _make_admin, fake_fetcher
from tests.test_mcp import ROLE, Caller


@pytest.fixture
def admin(client: TestClient, outbox: list[EmailMessage], owner_engine: Engine) -> TestClient:
    me = signed_in(client, outbox, "kazimod")
    _make_admin(owner_engine, "kazimod")
    return me


@pytest.fixture
def gated(
    settings: Settings, app_sessions: sessionmaker[Session], outbox: list[EmailMessage]
) -> TestClient:
    on = make_settings(database_url=settings.database_url, invite_only=True)
    app = create_app(on)
    app.state.sessionmaker = app_sessions
    app.state.mailer = Mailer(app_sessions, on, outbox.append)
    return TestClient(app, base_url="http://localhost:8000")


@pytest.fixture
def counting(
    settings: Settings, app_sessions: sessionmaker[Session], outbox: list[EmailMessage]
) -> TestClient:
    """The site with DAILY_COUNTS_ENABLED on."""
    on = make_settings(database_url=settings.database_url, daily_counts_enabled=True)
    app = create_app(on)
    app.state.sessionmaker = app_sessions
    app.state.mailer = Mailer(app_sessions, on, outbox.append)
    return TestClient(app, base_url="http://localhost:8000")


def _join(client: TestClient, handle: str, code: str | None = None, email: str = "") -> Any:
    client.app.state.limiter.reset()  # type: ignore[attr-defined]
    body = {"email": email or f"{handle}@example.com", "password": PASSWORD}
    if code is not None:
        body["invite_code"] = code
    return client.post("/api/auth/signup", json=body)


def _code(admin: TestClient, uses: int = 1, days: int = 30) -> str:
    r = admin.post("/api/admin/invites", json={"uses": uses, "days": days})
    assert r.status_code == 201, r.text
    return str(r.json()["code"])


def _counts(owner: Engine) -> dict[str, int]:
    with owner.connect() as c:
        return {n: k for n, k in c.execute(text("SELECT name, count FROM daily_counts"))}


# --- invites -------------------------------------------------------------------


def test_off_by_default_no_code_is_asked_for(client: TestClient) -> None:
    assert client.get("/api/meta").json()["features"]["invite_only"] is False
    assert _join(client, "anyone").status_code == 202
    assert _join(client, "someone", "whatever").status_code == 202


def test_on_only_a_good_code_gets_in(
    admin: TestClient, gated: TestClient, owner_engine: Engine
) -> None:
    assert gated.get("/api/meta").json()["features"]["invite_only"] is True
    code = _code(admin)
    for bad in (None, "", "ABCDE-FGHJK", code[:-1], code + "X", "\x00" * 10, "é" * 10):
        r = _join(gated, "wanjiru", bad)
        assert r.status_code == 403 and "invite code" in r.json()["detail"], bad
    assert _join(gated, "wanjiru", code).status_code == 202
    assert _join(gated, "otieno", code).status_code == 403  # used up
    with owner_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM users")).scalar_one() == 2


@pytest.mark.parametrize("how", [str.lower, lambda c: c.replace("-", ""), lambda c: f" {c} "])
def test_codes_are_read_as_people_type_them(admin: TestClient, gated: TestClient, how: Any) -> None:
    assert _join(gated, "wanjiru", how(_code(admin))).status_code == 202


def test_a_code_lets_in_as_many_as_it_says_even_at_once(
    admin: TestClient, gated: TestClient, owner_engine: Engine
) -> None:
    code = _code(admin, uses=3)
    sessions = gated.app.state.sessionmaker  # type: ignore[attr-defined]
    ready, got = threading.Barrier(8), []

    def go() -> None:
        ready.wait()
        got.append(invites.use(sessions, code))

    threads = [threading.Thread(target=go) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(got) == [False] * 5 + [True] * 3


def test_neither_the_answer_nor_the_code_says_whether_an_email_is_known(
    admin: TestClient, gated: TestClient, owner_engine: Engine
) -> None:
    for email in ("kazimod@example.com", "fresh@example.com"):
        code = _code(admin)
        r = _join(gated, f"h{email[:4]}", code, email)
        assert (r.status_code, r.json()["detail"]) == (
            202,
            "Check your email to finish signing up.",
        )
        # Used up either way: what is left of it would have told.
        assert invites.use(gated.app.state.sessionmaker, code) is False  # type: ignore[attr-defined]


def test_expired_and_revoked_codes_stop_working(
    admin: TestClient, gated: TestClient, owner_engine: Engine
) -> None:
    old = _code(admin, uses=5)
    with owner_engine.begin() as c:
        c.execute(text("UPDATE invites SET expires_at = now() - interval '1 second'"))
    assert _join(gated, "wanjiru", old).status_code == 403
    code = _code(admin, uses=5)
    assert _join(gated, "wanjiru", code).status_code == 202
    listed = admin.get("/api/admin/invites").json()
    newest = listed["items"][0]
    assert (newest["used_count"], newest["max_uses"]) == (1, 5)
    r = admin.post(f"/api/admin/invites/{newest['id']}/revoke")
    assert r.status_code == 200
    assert _join(gated, "otieno", code).status_code == 403
    # Its unused places are free again; the used one isn't.
    assert admin.get("/api/admin/invites").json()["places_left"] == 49
    # Revoking again doesn't bring it back.
    again = admin.post(f"/api/admin/invites/{newest['id']}/revoke").json()
    first, second = (datetime.fromisoformat(x["expires_at"]) for x in (r.json(), again))
    assert first == second


def test_fifty_accounts_at_most_by_invitation(admin: TestClient) -> None:
    assert admin.get("/api/admin/invites").json()["places_left"] == 50
    _code(admin, uses=45)
    r = admin.post("/api/admin/invites", json={"uses": 6})
    assert r.status_code == 409 and "Only 5 of 50" in r.json()["detail"]
    _code(admin, uses=5)
    assert admin.post("/api/admin/invites", json={"uses": 1}).status_code == 409


@pytest.mark.parametrize("body", [{"uses": 0}, {"uses": 51}, {"days": 0}, {"days": 91}, {"x": 1}])
def test_codes_with_odd_limits_are_refused(admin: TestClient, body: dict[str, int]) -> None:
    assert admin.post("/api/admin/invites", json=body).status_code == 422


def test_only_admins_make_or_see_codes(client: TestClient, outbox: list[EmailMessage]) -> None:
    for path in ("invites", "counts"):
        assert client.get(f"/api/admin/{path}").status_code == 401
    me = signed_in(client, outbox, "curious")
    for path in ("invites", "counts"):
        assert me.get(f"/api/admin/{path}").status_code == 404
    assert me.post("/api/admin/invites", json={"uses": 1}).status_code == 404


def test_a_code_is_kept_only_as_a_hash_and_never_logged(
    admin: TestClient, gated: TestClient, owner_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        code = _code(admin)
        _join(gated, "wanjiru", "WRONG-" + code[-5:])
        _join(gated, "wanjiru", code)
    plain = invites.tidy(code)
    with owner_engine.connect() as c:
        rows = str(c.execute(text("SELECT i::text FROM invites i")).scalars().all())
        users = str(c.execute(text("SELECT u::text FROM users u")).scalars().all())
    assert plain not in rows + users and code not in rows + users
    ours = "\n".join(r.getMessage() for r in caplog.records if not r.name.startswith("http"))
    assert plain not in ours and code not in ours
    assert code not in str(admin.get("/api/admin/invites").json())


def test_nothing_on_a_code_says_when_it_was_used(
    admin: TestClient, gated: TestClient, owner_engine: Engine
) -> None:
    """Otherwise its time would match the new account's created_at."""
    code = _code(admin)
    stamps = text("SELECT created_at, updated_at FROM invites")
    with owner_engine.connect() as c:
        before = c.execute(stamps).one()
    assert _join(gated, "wanjiru", code).status_code == 202
    with owner_engine.connect() as c:
        assert c.execute(text("SELECT used_count FROM invites")).scalar() == 1
        assert c.execute(stamps).one() == before


def test_row_level_security_on_invites(
    owner_engine: Engine, app_sessions: sessionmaker[Session]
) -> None:
    plain, boss = make_user(owner_engine), make_user(owner_engine, admin=True, verified=True)
    with owner_engine.begin() as c:
        for h in ("a", "b"):
            c.execute(
                text(
                    "INSERT INTO invites (code_hash, max_uses, expires_at) "
                    "VALUES (:h, 5, now() + interval '1 day')"
                ),
                {"h": h},
            )
    count = text("SELECT count(*) FROM invites")
    for user, sees in ((None, 0), (plain, 0), (boss, 2)):
        with app_sessions() as s:
            set_session_user(s, user)
            assert s.execute(count).scalar_one() == sees
            changed = s.execute(text("UPDATE invites SET used_count = 1 RETURNING id")).all()
            assert len(changed) == sees
            s.rollback()
    with app_sessions() as s:
        set_session_token(s, "a")
        assert s.execute(count).scalar_one() == 1
    for sql, who in (
        ("INSERT INTO invites (code_hash, max_uses, expires_at) VALUES ('c', 1, now())", plain),
        ("UPDATE invites SET max_uses = 50", boss),
        ("UPDATE invites SET code_hash = 'z'", boss),
        ("DELETE FROM invites", boss),
    ):
        with app_sessions() as s:
            set_session_user(s, who)
            with pytest.raises(DBAPIError, match=r"row-level security|permission denied"):
                s.execute(text(sql))


@pytest.mark.parametrize("sql", ["used_count = 6", "used_count = -1", "max_uses = 0"])
def test_the_database_holds_the_limits(
    sql: str, owner_engine: Engine, app_sessions: sessionmaker[Session]
) -> None:
    with owner_engine.begin() as c:
        c.execute(
            text("INSERT INTO invites (code_hash, max_uses, expires_at) VALUES ('a', 5, now())")
        )
    with pytest.raises(DBAPIError, match="range"), owner_engine.begin() as c:
        c.execute(text(f"UPDATE invites SET {sql}"))  # noqa: S608


# --- daily counts -----------------------------------------------------------------


def test_what_is_counted_on_the_site(
    counting: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    client = counting
    client.app.state.fetcher = fake_fetcher()  # type: ignore[attr-defined]
    me = signed_in(client, outbox, "wanjiru")
    _established(owner_engine, "wanjiru")
    before = _counts(owner_engine)
    assert before == {"sign_up": 1}
    _join(bare_client(client), "other", email="wanjiru@example.com")  # an account already
    assert me.post("/api/applications", json={"role_title": "R"}).status_code == 422
    me.post("/api/applications", json={"role_title": "R", "company_name": "C"})
    role = make_board_role(owner_engine, None)
    assert me.post(f"/api/board/{role}/save").status_code == 201
    assert me.post(f"/api/board/{role}/save").status_code == 200  # the same one again
    me.post("/api/check", json={"text": "hello"})
    me.post("/api/check", json={})
    assert me.post("/api/board", json=ROLE).status_code == 201
    assert me.post("/api/board", json=ROLE).status_code == 409
    assert _counts(owner_engine) == {
        "sign_up": 1,
        "application_added": 2,
        "check": 1,
        "board_post": 1,
    }


def test_counting_needs_no_second_connection(
    settings: Settings, app_sessions: sessionmaker[Session], owner_engine: Engine
) -> None:
    """A request that still holds its connection while counting needs two:
    at pool size (5 + 5) requests at once, each waits for a second that never
    comes. So every caller ends its transaction first; with one connection in
    the pool, a count that wanted a second would time out and be lost."""
    from sqlalchemy import create_engine

    on = make_settings(database_url=settings.database_url, daily_counts_enabled=True)
    engine = create_engine(on.database_url, pool_size=1, max_overflow=0, pool_timeout=2)
    try:
        one = sessionmaker(bind=engine, expire_on_commit=False)
        app = create_app(on)
        app.state.sessionmaker = one
        outbox: list[EmailMessage] = []
        app.state.mailer = Mailer(one, on, outbox.append)
        app.state.fetcher = fake_fetcher()
        client = TestClient(app, base_url="http://localhost:8000")
        me = signed_in(client, outbox, "wanjiru")
        _established(owner_engine, "wanjiru")
        assert (
            me.post("/api/applications", json={"role_title": "R", "company_name": "C"}).status_code
            == 201
        )
        role = make_board_role(owner_engine, None)
        assert me.post(f"/api/board/{role}/save").status_code == 201
        assert me.post("/api/check", json={"text": "hello"}).status_code == 200
        assert me.post("/api/board", json=ROLE).status_code == 201
        assert _counts(owner_engine) == {
            "sign_up": 1,
            "application_added": 2,
            "check": 1,
            "board_post": 1,
        }
    finally:
        engine.dispose()


def bare_client(client: TestClient) -> TestClient:
    return TestClient(client.app, base_url="http://localhost:8000")


def test_tools_are_counted_by_name_but_dira_never(
    settings: Settings,
    app_sessions: sessionmaker[Session],
    outbox: list[EmailMessage],
    owner_engine: Engine,
) -> None:
    from tests.test_mcp_dira import EVERY, _start

    with _start(settings, app_sessions, outbox, dira_on=True, counts_on=True) as client:
        me = signed_in(client, outbox, "wanjiru")
        ai = Caller(me, Flow(me, scope=EVERY).connect()["access_token"])
        ai.call("list_applications")
        ai.call("list_applications")
        ai.call("add_application", role_title="R", company_name="C")
        ai.call("check_job", text="hello")
        ai.call("share_role_to_board", **ROLE)
        ai.fails("get_application", application_id="x")
        for name, args in (
            ("get_direction", {}),
            ("list_entries", {}),
            ("add_entry", {"kind": "win", "text": "x"}),
            ("suggest_map_nodes", {"nodes": [{"label": "L", "kind": "skill", "reason": "r"}]}),
        ):
            ai.call(name, **args)
        me.post("/api/dira/checkins", json={"ideal_role": "X"})
        me.post("/api/dira/entries", json={"kind": "win", "text": "x"})
        me.put("/api/dira/map", json={"nodes": [], "edges": [], "version": 0})
    assert _counts(owner_engine) == {
        "sign_up": 1,
        "tool:list_applications": 2,
        "tool:add_application": 1,
        "application_added": 1,
        "tool:check_job": 1,
        "check": 1,
        "tool:share_role_to_board": 1,
        "board_post": 1,
    }


def test_every_tools_name_can_be_counted() -> None:
    import re

    for name in TOOLS:
        full = metrics.tool(name)
        assert re.fullmatch("[a-z_:]+", full) and len(full) <= 40


def test_a_count_holds_nothing_but_a_day_a_name_and_a_number(owner_engine: Engine) -> None:
    with owner_engine.connect() as c:
        columns = c.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name = 'daily_counts'"
            )
        ).scalars()
        assert set(columns) == {"day", "name", "count", "created_at", "updated_at"}


def test_the_time_of_the_last_one_is_not_kept(
    app_sessions: sessionmaker[Session], owner_engine: Engine
) -> None:
    """updated_at would say when, to the second, somebody last did something."""
    metrics.count(True, app_sessions, metrics.CHECK)
    metrics.count(True, app_sessions, metrics.CHECK)
    with owner_engine.connect() as c:
        row = c.execute(text("SELECT created_at, updated_at, day FROM daily_counts")).one()
    for at in (row.created_at, row.updated_at):
        assert at.astimezone(UTC).time() == time.min


def test_counts_at_once_all_count(
    app_sessions: sessionmaker[Session], owner_engine: Engine
) -> None:
    threads = [
        threading.Thread(target=metrics.count, args=(True, app_sessions, metrics.CHECK))
        for _ in range(20)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert _counts(owner_engine) == {"check": 20}


def test_failing_to_count_fails_nothing(
    counting: TestClient,
    outbox: list[EmailMessage],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    me = signed_in(counting, outbox, "wanjiru")

    def broken(*_: Any) -> None:
        raise OperationalError("SELECT secret-words", {}, Exception("secret-words"))

    monkeypatch.setattr(metrics, "insert", broken)
    r = me.post("/api/applications", json={"role_title": "R", "company_name": "C"})
    assert r.status_code == 201
    assert "daily count failed" in caplog.text and "secret-words" not in caplog.text


def test_nothing_is_counted_while_it_is_off(
    settings: Settings,
    app_sessions: sessionmaker[Session],
    client: TestClient,
    outbox: list[EmailMessage],
    owner_engine: Engine,
) -> None:
    """DAILY_COUNTS_ENABLED is off by default: every caller writes nothing."""
    from tests.test_mcp_dira import EVERY, _start

    assert settings.daily_counts_enabled is False
    assert client.get("/api/meta").json()["features"]["counts"] is False
    client.app.state.fetcher = fake_fetcher()  # type: ignore[attr-defined]
    me = signed_in(client, outbox, "wanjiru")
    _established(owner_engine, "wanjiru")
    me.post("/api/applications", json={"role_title": "R", "company_name": "C"})
    role = make_board_role(owner_engine, None)
    assert me.post(f"/api/board/{role}/save").status_code == 201
    me.post("/api/check", json={"text": "hello"})
    assert me.post("/api/board", json=ROLE).status_code == 201
    with _start(settings, app_sessions, outbox, dira_on=True) as other:
        you = signed_in(other, outbox, "amani")
        _established(owner_engine, "amani")
        ai = Caller(you, Flow(you, scope=EVERY).connect()["access_token"])
        ai.call("list_applications")
        ai.call("add_application", role_title="R", company_name="C")
        ai.call("check_job", text="hello")
    metrics.count(False, app_sessions, metrics.CHECK)
    assert _counts(owner_engine) == {}


def test_counting_can_be_switched_on(settings: Settings) -> None:
    for value, on in (("true", True), ("", False), ("false", False)):
        made = make_settings(database_url=settings.database_url, daily_counts_enabled=value)
        assert made.daily_counts_enabled is on
        app = create_app(made)
        assert TestClient(app).get("/api/meta").json()["features"]["counts"] is on


def test_admins_see_thirty_days_and_old_ones_go(
    admin: TestClient, owner_engine: Engine, app_sessions: sessionmaker[Session]
) -> None:
    from app.jobs.daily import Counts, purge_expired

    today = today_eat()
    with owner_engine.begin() as c:
        for days in (0, 29, 30, 400, 401):
            c.execute(
                text("INSERT INTO daily_counts (day, name, count) VALUES (:d, 'check', :n)"),
                {"d": today - timedelta(days=days), "n": days + 1},
            )
    shown = [r for r in admin.get("/api/admin/counts").json() if r["name"] == "check"]
    assert [r["count"] for r in shown] == [1, 30]
    counts = Counts()
    purge_expired(app_sessions, counts)
    assert counts.daily_counts_purged == 1


# --- the owner's links -------------------------------------------------------------


def test_no_links_until_they_are_set(client: TestClient) -> None:
    meta = client.get("/api/meta").json()
    assert meta["links"] == {"feedback": None, "tip_kenya": None, "tip_international": None}
    assert meta["features"]["terms"] is False


def test_links_that_are_set_are_given_out(settings: Settings) -> None:
    on = make_settings(
        database_url=settings.database_url,
        feedback_url="mailto:hello@example.com",
        tip_url_kenya=" https://example.com/ke ",
        tip_url_international="",
        terms_published=" ",
    )
    meta = TestClient(create_app(on)).get("/api/meta").json()
    assert meta["links"] == {
        "feedback": "mailto:hello@example.com",
        "tip_kenya": "https://example.com/ke",
        "tip_international": None,
    }
    assert meta["features"]["terms"] is False


@pytest.mark.parametrize("name", ["feedback_url", "tip_url_kenya", "tip_url_international"])
@pytest.mark.parametrize(
    "value",
    ["javascript:alert(1)", "http://example.com", "https://", "data:text/html,x", "example.com",
     "https://exa mple.com", "https://example.com/‮", "mailto:"],
)  # fmt: skip
def test_links_that_could_do_harm_stop_the_start(name: str, value: str) -> None:
    with pytest.raises(ValidationError):
        make_settings(**{name: value})


def test_only_feedback_may_be_an_address() -> None:
    with pytest.raises(ValidationError):
        make_settings(tip_url_kenya="mailto:a@example.com")


def test_a_gated_sign_up_still_signs_in(admin: TestClient, gated: TestClient) -> None:
    assert _join(gated, "wanjiru", _code(admin)).status_code == 202
    assert login(gated, "wanjiru@example.com")
