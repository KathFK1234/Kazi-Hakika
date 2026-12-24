from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from app.main import create_app
from app.services.email import EmailMessage, Mailer
from app.services.handles import is_placeholder
from app.services.ratelimit import LOGIN_FAILS_PER_EMAIL, LOGIN_FAILS_PER_EMAIL_IP, RateLimiter
from tests.conftest import make_settings
from tests.helpers import PASSWORD, login, signup, token_from


def test_signup_verify_login_me_logout(client: TestClient, outbox: list[EmailMessage]) -> None:
    r = client.post(
        "/api/auth/signup",
        json={"email": "Wanjiru@Example.com", "password": PASSWORD, "handle": "Wanjiru"},
    )
    assert r.status_code == 202
    assert outbox[-1].kind == "verify_email"
    assert outbox[-1].to == "wanjiru@example.com"

    # Unverified users can sign in; the flag says they're unverified.
    login(client, "wanjiru@example.com")
    me = client.get("/api/auth/me").json()
    assert is_placeholder(me["handle"]) and me["handle_chosen"] is False
    assert me["email_verified"] is False

    r = client.post("/api/auth/verify-email", json={"token": token_from(outbox[-1])})
    assert r.status_code == 200
    assert client.get("/api/auth/me").json()["email_verified"] is True

    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/auth/me").status_code == 401


def test_session_cookie_flags(client: TestClient, outbox: list[EmailMessage]) -> None:
    email = signup(client, outbox, "amina")
    r = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=lax" in cookie
    assert "path=/" in cookie


def test_only_token_hash_is_stored(
    client: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    email = signup(client, outbox, "otieno")
    client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    raw = client.cookies.get("kh_session")
    assert raw
    with owner_engine.connect() as c:
        hashes = c.execute(text("SELECT token_hash FROM sessions")).scalars().all()
        pw = c.execute(text("SELECT password_hash FROM users")).scalar_one()
    assert raw not in hashes
    assert pw.startswith("$argon2id$")


def test_signup_existing_email_does_not_reveal_it(
    client: TestClient, outbox: list[EmailMessage]
) -> None:
    signup(client, outbox, "kamau")
    # A new day for the per-address email limit.
    client.app.state.limiter.reset()  # type: ignore[attr-defined]
    r = client.post(
        "/api/auth/signup",
        json={"email": "kamau@example.com", "password": PASSWORD, "handle": "kamau2"},
    )
    assert r.status_code == 202
    assert r.json() == {"detail": "Check your email to finish signing up."}
    assert outbox[-1].kind == "already_registered"


@pytest.mark.parametrize(
    ("payload", "status"),
    [
        ({"email": "a@example.com", "password": "short"}, 422),
        ({"email": "not-an-email", "password": PASSWORD}, 422),
        ({"email": "a@example.com", "password": "x" * 129}, 422),
        ({"email": "a@example.com", "password": PASSWORD, "is_admin": 1}, 422),
        ({"email": "a@example.com", "password": PASSWORD, "handle": "x" * 65}, 422),
    ],
)
def test_signup_validation(client: TestClient, payload: dict[str, object], status: int) -> None:
    assert client.post("/api/auth/signup", json=payload).status_code == status


def test_signup_says_nothing_about_handles(
    client: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    """Sign-up once answered 409 for a taken handle: signing up with
    someone's email and a new handle, then trying that handle again, told
    whether the email had an account. Now a handle sent to sign-up is ignored."""
    signup(client, outbox, "known")
    signup(client, outbox, "takenhandle")
    client.app.state.limiter.reset()  # type: ignore[attr-defined]
    answers = [
        client.post(
            "/api/auth/signup",
            json={"email": email, "password": PASSWORD, "handle": handle},
        )
        for email, handle in (
            ("known@example.com", "probe1"),
            ("fresh@example.com", "probe2"),
            ("other@example.com", "takenhandle"),
            ("fresh2@example.com", "probe1"),
        )
    ]
    assert {(r.status_code, r.text) for r in answers} == {
        (202, '{"detail":"Check your email to finish signing up."}')
    }
    with owner_engine.connect() as c:
        made = (
            c.execute(
                text("SELECT handle FROM users WHERE email LIKE 'fresh%' OR email LIKE 'other%'")
            )
            .scalars()
            .all()
        )
    assert len(made) == 3 and all(is_placeholder(h) for h in made)


def _choose(client: TestClient, handle: str) -> Any:
    return client.put("/api/account/handle", json={"handle": handle})


def test_handle_is_chosen_once_after_confirming(
    client: TestClient, outbox: list[EmailMessage]
) -> None:
    signup(client, outbox, "njeri")
    r = client.post("/api/auth/signup", json={"email": "wambui@example.com", "password": PASSWORD})
    assert r.status_code == 202
    login(client, "wambui@example.com")
    assert _choose(client, "wambui").status_code == 403  # email not confirmed yet
    client.post("/api/auth/verify-email", json={"token": token_from(outbox[-1])})
    assert _choose(client, "Njeri").status_code == 409  # taken: case doesn't matter
    for bad in ("admin", "no spaces", "ab", "new-0123456789", "x" * 31):
        assert _choose(client, bad).status_code == 422, bad
    r = _choose(client, " Wambui ")
    assert (r.status_code, r.json()) == (200, {"handle": "wambui"})
    me = client.get("/api/auth/me").json()
    assert (me["handle"], me["handle_chosen"]) == ("wambui", True)
    assert _choose(client, "wambui2").status_code == 409  # only once
    assert client.get("/api/auth/me").json()["handle"] == "wambui"


def test_choosing_a_handle_needs_sign_in_and_csrf(
    client: TestClient, outbox: list[EmailMessage]
) -> None:
    assert _choose(client, "nobody").status_code == 401
    email = signup(client, outbox, "careful")
    login(client, email)
    client.headers.pop("X-CSRF-Token")
    assert _choose(client, "careful2").status_code == 403


def test_wrong_password_and_unknown_email_look_the_same(
    client: TestClient, outbox: list[EmailMessage]
) -> None:
    email = signup(client, outbox, "chebet")
    wrong = client.post("/api/auth/login", json={"email": email, "password": "wrong password!"})
    unknown = client.post(
        "/api/auth/login", json={"email": "nobody@example.com", "password": "wrong password!"}
    )
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_login_rate_limited_5_per_minute_per_ip(client: TestClient) -> None:
    for _ in range(5):
        r = client.post("/api/auth/login", json={"email": "x@example.com", "password": "nope"})
        assert r.status_code == 401
    r = client.post("/api/auth/login", json={"email": "x@example.com", "password": "nope"})
    assert r.status_code == 429
    assert int(r.headers["retry-after"]) >= 1


def test_successful_logins_from_a_shared_address_do_not_use_up_the_limit(
    client: TestClient, outbox: list[EmailMessage]
) -> None:
    email = signup(client, outbox, "sharedip")
    for _ in range(8):
        r = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
        assert r.status_code == 200


def test_state_change_without_csrf_is_refused(
    client: TestClient, outbox: list[EmailMessage]
) -> None:
    login(client, signup(client, outbox, "mutua"))
    del client.headers["X-CSRF-Token"]
    assert client.post("/api/auth/logout").status_code == 403
    client.headers["X-CSRF-Token"] = "wrong"
    assert client.post("/api/auth/logout").status_code == 403


def test_cross_origin_and_form_posts_refused(client: TestClient) -> None:
    r = client.post(
        "/api/auth/login",
        json={"email": "a@example.com", "password": PASSWORD},
        headers={"Origin": "https://evil.example"},
    )
    assert r.status_code == 403
    r = client.post(
        "/api/auth/login",
        content=b"email=a&password=b",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert r.status_code == 415


def test_verification_token_is_single_use(client: TestClient, outbox: list[EmailMessage]) -> None:
    client.post(
        "/api/auth/signup",
        json={"email": "once@example.com", "password": PASSWORD},
    )
    token = token_from(outbox[-1])
    assert client.post("/api/auth/verify-email", json={"token": token}).status_code == 200
    assert client.post("/api/auth/verify-email", json={"token": token}).status_code == 400


def test_password_reset_flow_signs_out_everywhere(
    client: TestClient, outbox: list[EmailMessage], settings: object
) -> None:
    email = signup(client, outbox, "akinyi")
    login(client, email)
    old_cookie = client.cookies.get("kh_session")

    r = client.post("/api/auth/password-reset/request", json={"email": email})
    assert r.status_code == 202
    token = token_from(outbox[-1])
    assert outbox[-1].kind == "password_reset"

    new_password = "a brand new passphrase"
    r = client.post(
        "/api/auth/password-reset/confirm", json={"token": token, "password": new_password}
    )
    assert r.status_code == 200
    assert client.cookies.get("kh_session") != old_cookie

    # The old session is gone. Clear first: httpx2 keeps the new cookie
    # next to one set without a domain, and would send both.
    client.cookies.clear()
    client.cookies.set("kh_session", old_cookie or "")
    assert client.get("/api/auth/me").status_code == 401

    # The old password no longer works; the new one does.
    client.cookies.clear()
    bad = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert bad.status_code == 401
    good = client.post("/api/auth/login", json={"email": email, "password": new_password})
    assert good.status_code == 200
    # The token can't be reused.
    r = client.post(
        "/api/auth/password-reset/confirm", json={"token": token, "password": "another one here"}
    )
    assert r.status_code == 400


def test_an_expired_link_is_refused(
    client: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    email = signup(client, outbox, "nyokabi")
    client.post("/api/auth/password-reset/request", json={"email": email})
    reset = token_from(outbox[-1])
    client.post("/api/auth/signup", json={"email": "late@example.com", "password": PASSWORD})
    verify = token_from(outbox[-1])
    with owner_engine.begin() as c:
        c.execute(text("UPDATE auth_tokens SET expires_at = now() - interval '1 second'"))
    late = {"token": reset, "password": PASSWORD + " but later"}
    r = client.post("/api/auth/password-reset/confirm", json=late)
    assert r.status_code == 400
    assert client.post("/api/auth/verify-email", json={"token": verify}).status_code == 400
    # Nothing changed: the old password still works.
    assert (
        client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).status_code
        == 200
    )


def test_a_link_works_only_for_what_it_was_sent_for(
    client: TestClient, outbox: list[EmailMessage]
) -> None:
    client.post("/api/auth/signup", json={"email": "mutua@example.com", "password": PASSWORD})
    verify = token_from(outbox[-1])
    # A confirmation link can't set a password.
    takeover = {"token": verify, "password": PASSWORD + " taken over"}
    r = client.post("/api/auth/password-reset/confirm", json=takeover)
    assert r.status_code == 400
    ok = {"email": "mutua@example.com", "password": PASSWORD}
    assert client.post("/api/auth/login", json=ok).status_code == 200
    # Nor, the other way round, confirm an address.
    client.post("/api/auth/password-reset/request", json={"email": "mutua@example.com"})
    reset = token_from(outbox[-1])
    assert client.post("/api/auth/verify-email", json={"token": reset}).status_code == 400
    assert client.get("/api/auth/me").json()["email_verified"] is False


def test_reset_request_for_unknown_email_looks_the_same(
    client: TestClient, outbox: list[EmailMessage]
) -> None:
    signup(client, outbox, "wekesa")
    sent_before = len(outbox)
    known = client.post("/api/auth/password-reset/request", json={"email": "wekesa@example.com"})
    unknown = client.post("/api/auth/password-reset/request", json={"email": "no@example.com"})
    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()
    assert len(outbox) == sent_before + 1


def test_expired_session_is_rejected(
    client: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    login(client, signup(client, outbox, "kiprop"))
    with owner_engine.begin() as c:
        c.execute(text("UPDATE sessions SET expires_at = now() - interval '1 second'"))
    assert client.get("/api/auth/me").status_code == 401


def test_me_is_not_cached(client: TestClient, outbox: list[EmailMessage]) -> None:
    login(client, signup(client, outbox, "halima"))
    assert client.get("/api/auth/me").headers["cache-control"] == "no-store"


def test_signup_emails_one_per_address_per_day(
    client: TestClient, outbox: list[EmailMessage]
) -> None:
    signup(client, outbox, "repeat")
    before = len(outbox)
    for _ in range(2):
        r = client.post(
            "/api/auth/signup", json={"email": "repeat@example.com", "password": PASSWORD}
        )
        assert r.status_code == 202
    # The address already got today's sign-up email, so no more are sent.
    assert len(outbox) == before


def _login_from(client: TestClient, ip: str, email: str, password: str) -> int:
    r = client.post(
        "/api/auth/login",
        json={"email": email, "password": password},
        headers={"X-Forwarded-For": ip},
    )
    return int(r.status_code)


@pytest.fixture
def proxied(
    database_urls: tuple[str, str],
    app_sessions: sessionmaker[Session],
    outbox: list[EmailMessage],
) -> TestClient:
    """A client behind one trusted proxy, so X-Forwarded-For picks the IP."""
    settings = make_settings(database_url=database_urls[1], trusted_proxy_hops=1)
    app = create_app(settings)
    app.state.sessionmaker = app_sessions
    app.state.mailer = Mailer(app_sessions, settings, outbox.append)
    return TestClient(app, base_url="http://localhost:8000")


def test_failed_logins_elsewhere_do_not_lock_the_owner_out(
    proxied: TestClient, outbox: list[EmailMessage]
) -> None:
    email = signup(proxied, outbox, "lockout")
    for i in range(5):
        assert _login_from(proxied, "203.0.113.9", email, f"wrong guess {i}") == 401
    assert _login_from(proxied, "203.0.113.9", email, "wrong guess 6") == 429
    # The owner, from their own address, still gets in.
    assert _login_from(proxied, "198.51.100.7", email, PASSWORD) == 200


def test_failures_per_account_and_address_are_capped(
    proxied: TestClient, outbox: list[EmailMessage]
) -> None:
    email = signup(proxied, outbox, "guessed")
    # Spread over many addresses so the per-IP limit never triggers.
    for i in range(10):
        assert _login_from(proxied, f"203.0.113.{i}", email, "wrong guess") == 401
    limiter: RateLimiter = proxied.app.state.limiter  # type: ignore[attr-defined]
    assert not limiter.blocked(LOGIN_FAILS_PER_EMAIL, email)
    for _ in range(10):
        limiter.hit(LOGIN_FAILS_PER_EMAIL_IP, f"{email}|192.0.2.1")
    assert _login_from(proxied, "192.0.2.1", email, PASSWORD) == 429
    # Successful logins don't count as failures.
    for _ in range(3):
        assert _login_from(proxied, "198.51.100.7", email, PASSWORD) == 200
    assert not limiter.blocked(LOGIN_FAILS_PER_EMAIL_IP, f"{email}|198.51.100.7")


def test_a_reset_request_takes_no_longer_for_a_real_address(
    client: TestClient, outbox: list[EmailMessage], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing that depends on the account happens before the answer is sent."""
    from app.routers import auth

    signup(client, outbox, "wekesa")
    order: list[str] = []
    real = auth._send_reset

    def sending(*args: Any) -> None:
        order.append("looked up")
        real(*args)

    monkeypatch.setattr(auth, "_send_reset", sending)
    real_app = client.app

    async def watched(scope: Any, receive: Any, send: Any) -> None:
        async def tracking(message: Any) -> None:
            if message["type"] == "http.response.body":
                order.append("answered")
            await send(message)

        await real_app(scope, receive, tracking)

    other = TestClient(watched, base_url="http://localhost:8000")
    before = len(outbox)
    for email in ("wekesa@example.com", "nobody@example.com"):
        r = other.post("/api/auth/password-reset/request", json={"email": email})
        assert r.status_code == 202
    assert order == ["answered", "looked up", "answered", "looked up"]
    assert [m.kind for m in outbox[before:]] == ["password_reset"]


def test_a_database_fault_while_sending_a_reset_is_logged_by_code_only(
    client: TestClient, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.routers import auth

    def down(*_: Any) -> None:
        raise OperationalError("SELECT", {}, Exception("row (nobody@example.com)"))

    monkeypatch.setattr(auth, "select", down)
    body = {"email": "nobody@example.com"}
    assert client.post("/api/auth/password-reset/request", json=body).status_code == 202
    assert "database error sending a reset" in caplog.text
    assert "nobody@" not in caplog.text


def test_losing_a_race_on_the_email_says_nothing_about_it(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from collections.abc import Callable

    import app.routers.auth as auth_router

    hash_password: Callable[[str], str] = vars(auth_router)["hash_password"]
    body = {"email": "both@example.com", "password": PASSWORD}

    def other_first(password: str) -> str:
        monkeypatch.setattr(auth_router, "hash_password", hash_password)
        first = client.post("/api/auth/signup", json=body)
        assert first.status_code == 202
        return hash_password(password)

    monkeypatch.setattr(auth_router, "hash_password", other_first)
    late = client.post("/api/auth/signup", json=body)
    assert (late.status_code, late.json()) == (202, auth_router.CHECK_EMAIL)


def test_an_address_gets_three_reset_emails_an_hour(
    client: TestClient, outbox: list[EmailMessage]
) -> None:
    email = signup(client, outbox, "chebet")
    before = len(outbox)

    def ask(address: str) -> int:
        return client.post("/api/auth/password-reset/request", json={"email": address}).status_code

    # Written another way, it is still the same address.
    assert [ask(a) for a in (email, email.upper(), f" {email}", email)] == [202, 202, 202, 429]
    assert len(outbox) == before + 3
    # Below the limit per IP, so the refusal was the address's own.
    assert ask("someone-else@example.com") == 202
