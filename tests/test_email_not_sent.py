"""Asking for a new confirmation link when no email goes out: what they're told."""

import logging
from collections.abc import Callable

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.services.email import EmailMessage, EmailSendError, Mailer, Sent
from tests.helpers import PASSWORD, login

PATH = "/api/auth/resend-verification"
REFUSED = "Brevo refused our key or this server's address (401)"


def _signed_up(client: TestClient) -> TestClient:
    client.post("/api/auth/signup", json={"email": "new@example.com", "password": PASSWORD})
    login(client, "new@example.com")
    return client


def _with(client: TestClient, make: Callable[[], Mailer]) -> None:
    app = client.app
    assert isinstance(app, FastAPI)
    app.state.mailer = make()


def test_when_the_provider_refuses_it_doesnt_say_tomorrow(
    client: TestClient,
    app_sessions: sessionmaker[Session],
    settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def refuse(_: EmailMessage) -> None:
        raise EmailSendError(REFUSED)

    me = _signed_up(client)
    _with(client, lambda: Mailer(app_sessions, settings, refuse))
    caplog.set_level(logging.INFO)
    r = me.post(PATH)
    assert r.status_code == 503
    said = r.json()["detail"]
    assert said.startswith("Something went wrong on our side")
    # Not the provider's name or its answer, and no promise about tomorrow.
    assert not any(word in said for word in ("tomorrow", "Brevo", "401", "key"))
    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert f"email failed (kind=verify_email): {REFUSED}" in logged
    assert "new@example.com" not in logged


def test_when_the_days_emails_are_used_up_it_does(
    client: TestClient, app_sessions: sessionmaker[Session], settings: Settings
) -> None:
    me = _signed_up(client)
    none_left = settings.model_copy(update={"email_daily_limit": 0, "email_digest_reserve": 0})
    _with(client, lambda: Mailer(app_sessions, none_left, lambda _: None))
    r = me.post(PATH)
    assert (r.status_code, r.json()["detail"]) == (
        503,
        "We've sent all the emails we can today. Please try again tomorrow.",
    )


def test_when_it_goes_out(client: TestClient, outbox: list[EmailMessage]) -> None:
    me = _signed_up(client)
    r = me.post(PATH)
    assert (r.status_code, r.json()["detail"]) == (
        202,
        "Check your email. The link works for 20 minutes.",
    )
    assert len(outbox) == 2


def test_only_a_sent_email_counts_as_true() -> None:
    assert [bool(s) for s in (Sent.YES, Sent.NO_BUDGET, Sent.FAILED)] == [True, False, False]
