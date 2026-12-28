import logging

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.services import email_templates
from app.services.email import EmailMessage, EmailSendError, Mailer, Sent
from tests.conftest import make_settings


def _msg(n: int = 0, kind: str = "test") -> EmailMessage:
    return EmailMessage(to=f"u{n}@example.com", subject="s", text="t", html="h", kind=kind)


def _sent_today(owner: Engine) -> int:
    with owner.connect() as c:
        return int(
            c.execute(text("SELECT coalesce(sum(sent_count), 0) FROM email_budget")).scalar_one()
        )


def test_91st_email_is_refused_and_logged(
    app_sessions: sessionmaker[Session],
    owner_engine: Engine,
    settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    delivered: list[EmailMessage] = []
    mailer = Mailer(app_sessions, settings, delivered.append)
    assert settings.email_budget == 90

    # Digests may use the whole budget (other kinds stop at the reserve).
    results = [mailer.send(_msg(i, "digest")) for i in range(90)]
    assert all(results)
    with caplog.at_level(logging.WARNING):
        assert mailer.send(_msg(91, "digest")) is Sent.NO_BUDGET
    assert len(delivered) == 90
    assert _sent_today(owner_engine) == 90
    assert "daily budget of 90 used up" in caplog.text
    assert "u91@example.com" not in caplog.text  # no addresses in logs
    assert mailer.remaining_today() == 0


def test_failed_send_does_not_use_budget(
    app_sessions: sessionmaker[Session], owner_engine: Engine, settings: Settings
) -> None:
    def broken(message: EmailMessage) -> None:
        raise EmailSendError("down")

    assert Mailer(app_sessions, settings, broken).send(_msg()) is Sent.FAILED
    assert _sent_today(owner_engine) == 0


def test_the_provider_is_called_with_the_budget_unlocked(
    app_sessions: sessionmaker[Session], owner_engine: Engine, settings: Settings
) -> None:
    seen: list[int] = []

    def provider(message: EmailMessage) -> None:
        # Another send (or request) can take the row at once: nothing waits
        # on the provider, and this email is already counted.
        with owner_engine.connect() as c:
            seen.append(
                c.execute(
                    text("SELECT sent_count FROM email_budget FOR UPDATE NOWAIT")
                ).scalar_one()
            )

    assert Mailer(app_sessions, settings, provider).send(_msg()) is Sent.YES
    assert seen == [1]
    assert _sent_today(owner_engine) == 1


def test_an_unexpected_error_gives_the_place_back(
    app_sessions: sessionmaker[Session], owner_engine: Engine, settings: Settings
) -> None:
    def broken(message: EmailMessage) -> None:
        raise RuntimeError("bug")

    with pytest.raises(RuntimeError):
        Mailer(app_sessions, settings, broken).send(_msg())
    assert _sent_today(owner_engine) == 0


def test_zero_limit_sends_nothing(
    app_sessions: sessionmaker[Session], database_urls: tuple[str, str]
) -> None:
    delivered: list[EmailMessage] = []
    s = make_settings(database_url=database_urls[1], email_daily_limit=0)
    assert Mailer(app_sessions, s, delivered.append).send(_msg()) is Sent.NO_BUDGET
    assert delivered == []


def test_templates_escape_html_and_keep_token_in_fragment() -> None:
    brand = email_templates.Brand("Kazi <b>", "tag", "https://kazi.example")
    msg = email_templates.verify_email(brand, "a@example.com", "<script>", "tok123")
    assert "<script>" not in msg.html
    assert "&lt;script&gt;" in msg.html
    assert "https://kazi.example/verify-email#token=tok123" in msg.text
    assert "?token" not in msg.text


def test_non_digest_emails_leave_the_digest_reserve(
    app_sessions: sessionmaker[Session], database_urls: tuple[str, str]
) -> None:
    s = make_settings(database_url=database_urls[1], email_daily_limit=5, email_digest_reserve=2)
    sent: list[EmailMessage] = []
    mailer = Mailer(app_sessions, s, sent.append)
    signups = [mailer.send(_msg(i)) for i in range(5)]
    assert signups == [Sent.YES] * 3 + [Sent.NO_BUDGET] * 2
    digest = EmailMessage(to="d@example.com", subject="s", text="t", html="h", kind="digest")
    assert [mailer.send(digest) for _ in range(3)] == [Sent.YES, Sent.YES, Sent.NO_BUDGET]
    assert len(sent) == 5


def test_digest_uses_the_shared_layout_and_escapes() -> None:
    from datetime import date

    from app.services.digest import DigestItem, digest_message

    brand = email_templates.Brand("Kazi", "tag", "https://kazi.example")
    item = DigestItem("<b>Dev</b>", "A & B", "applied", date(2026, 11, 21))
    msg = digest_message(brand, "a@example.com", "amina", [item], date(2026, 11, 20))
    assert msg.kind == "digest"
    assert "&lt;b&gt;Dev&lt;/b&gt;" in msg.html and "A &amp; B" in msg.html
    assert "due tomorrow" in msg.text
    assert msg.html.startswith("<!doctype html>") and "Kazi: tag" in msg.html
    assert msg.text.endswith("-- \nKazi: tag")
    assert "https://kazi.example/settings/reminders" in msg.html


FAKE_KEY = "not-a-real-key"  # pragma: allowlist secret


@pytest.mark.parametrize(
    ("keys", "said"),
    [
        ({}, "email not sent (no provider key) (kind=test"),
        ({"resend_api_key": FAKE_KEY}, "email sent via Resend (kind=test"),
        (
            {"brevo_api_key": FAKE_KEY, "email_from": "a@b.example"},
            "email sent via Brevo (kind=test",
        ),
    ],
)
def test_the_log_says_sent_only_when_a_provider_took_it(
    app_sessions: sessionmaker[Session],
    database_urls: tuple[str, str],
    caplog: pytest.LogCaptureFixture,
    keys: dict[str, str],
    said: str,
) -> None:
    s = make_settings(database_url=database_urls[1], **keys)
    with caplog.at_level(logging.INFO, logger="app.services.email"):
        assert Mailer(app_sessions, s, lambda m: None).send(_msg()) is Sent.YES
    assert said in caplog.text
