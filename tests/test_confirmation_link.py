"""The confirmation link: 20 minutes, only the newest, and enough new ones."""

import threading
from datetime import UTC, datetime, timedelta, tzinfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.routers import auth
from app.services.email import EmailMessage
from tests.helpers import PASSWORD, login, token_from

RESEND = "/api/auth/resend-verification"
EMAIL = "slow@example.com"


def _verify(client: TestClient, message: EmailMessage) -> tuple[int, str]:
    r = client.post("/api/auth/verify-email", json={"token": token_from(message)})
    return r.status_code, r.json()["detail"]


def _signed_up(client: TestClient) -> None:
    client.post("/api/auth/signup", json={"email": EMAIL, "password": PASSWORD})


def _later(monkeypatch: pytest.MonkeyPatch, **by: float) -> None:
    class Later(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> Later:
            return cls.fromtimestamp((datetime.now(UTC) + timedelta(**by)).timestamp(), tz)

    monkeypatch.setattr(auth, "datetime", Later)


def test_it_works_just_before_20_minutes(
    client: TestClient, outbox: list[EmailMessage], monkeypatch: pytest.MonkeyPatch
) -> None:
    _signed_up(client)
    _later(monkeypatch, minutes=19, seconds=30)
    assert _verify(client, outbox[-1]) == (200, "Email confirmed.")


def test_it_is_refused_just_after(
    client: TestClient, outbox: list[EmailMessage], monkeypatch: pytest.MonkeyPatch
) -> None:
    _signed_up(client)
    _later(monkeypatch, minutes=20, seconds=1)
    status, said = _verify(client, outbox[-1])
    assert status == 400
    assert said.startswith("This link has expired") and "20 minutes" in said


def test_the_email_states_the_time_the_link_has(
    client: TestClient, outbox: list[EmailMessage]
) -> None:
    _signed_up(client)
    assert timedelta(minutes=20) == auth.VERIFY_TTL
    for body in (outbox[-1].text, outbox[-1].html):
        assert "works for 20 minutes" in body and "24 hours" not in body
    # The reset link keeps its own time.
    assert timedelta(hours=1) == auth.RESET_TTL


def test_a_new_link_stops_the_older_ones(client: TestClient, outbox: list[EmailMessage]) -> None:
    _signed_up(client)
    login(client, EMAIL)
    client.post(RESEND)
    client.post(RESEND)
    first, second, newest = outbox[-3:]
    assert [_verify(client, m)[0] for m in (first, second, newest)] == [400, 400, 200]


def test_two_asked_for_together_leave_one_working(
    client: TestClient,
    outbox: list[EmailMessage],
    app_sessions: sessionmaker[Session],
    owner_engine: Engine,
) -> None:
    _signed_up(client)
    with owner_engine.connect() as c:
        user_id = c.execute(
            text("SELECT id FROM users WHERE email = :e"), {"e": EMAIL}
        ).scalar_one()

    def ask() -> None:
        with app_sessions() as db:
            auth._issue_token(db, user_id, "verify_email", auth.VERIFY_TTL)
            db.commit()

    other = threading.Thread(target=ask)
    with app_sessions() as db:
        auth._issue_token(db, user_id, "verify_email", auth.VERIFY_TTL)
        db.flush()
        other.start()
        other.join(0.5)
        assert other.is_alive()  # waits for the first one
        db.commit()
    other.join(10)
    with owner_engine.connect() as c:
        live = c.execute(
            text("SELECT count(*) FROM auth_tokens WHERE user_id = :u"), {"u": user_id}
        ).scalar_one()
    assert live == 1


def test_someone_with_slow_mail_can_ask_again(
    client: TestClient, outbox: list[EmailMessage], monkeypatch: pytest.MonkeyPatch
) -> None:
    _signed_up(client)
    login(client, EMAIL)
    limiter = client.app.state.limiter  # type: ignore[attr-defined]
    start = limiter._now()
    seen = []
    for hour in range(3):
        monkeypatch.setattr(limiter, "_now", lambda h=hour: start + h * 3601)
        seen.append([client.post(RESEND).status_code for _ in range(4)])
    # Three an hour, six a day: never shut out for the day after three.
    assert seen == [[202, 202, 202, 429], [202, 202, 202, 429], [429] * 4]
    assert _verify(client, outbox[-1])[0] == 200
