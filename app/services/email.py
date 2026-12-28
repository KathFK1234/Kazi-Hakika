"""Every email goes through Mailer.send(), which enforces the daily budget.

The budget row is incremented and the email handed to the provider (Resend
or Brevo, whichever key is set) inside one
transaction: if the send fails, the increment rolls back; if the day's budget
is used up, the email is refused and logged, never sent.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from email.utils import parseaddr
from enum import Enum
from typing import Any

import httpx
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings

log = logging.getLogger(__name__)

RESEND_URL = "https://api.resend.com/emails"
BREVO_URL = "https://api.brevo.com/v3/smtp/email"
SEND_TIMEOUT_SECONDS = 5.0
DIGEST_KIND = "digest"


@dataclass(frozen=True)
class EmailMessage:
    to: str
    subject: str
    text: str
    html: str
    # A short label for logs (never the address or the content).
    kind: str


Transport = Callable[[EmailMessage], None]


class EmailSendError(Exception):
    pass


class Sent(Enum):
    """What became of an email. Only YES counts as true."""

    YES = "sent"
    NO_BUDGET = "the day's emails are used up"
    FAILED = "the provider refused it or couldn't be reached"

    def __bool__(self) -> bool:
        return self is Sent.YES


def email_transport(settings: Settings) -> Transport:
    """The provider whose key is set (config refuses both), else the log."""
    if settings.brevo_api_key is not None:
        return brevo_transport(settings)
    if settings.resend_api_key is not None:
        return resend_transport(settings)
    return log_transport(settings)


def _post(provider: str, url: str, headers: dict[str, str], body: dict[str, Any]) -> None:
    """Neither the key nor the provider's reply ever goes into an error."""
    try:
        response = httpx.post(url, headers=headers, json=body, timeout=SEND_TIMEOUT_SECONDS)
    except httpx.HTTPError as exc:
        raise EmailSendError(type(exc).__name__) from None
    if response.status_code == 401:
        # Both providers' answer to a bad key; Brevo's to an unknown IP address too.
        raise EmailSendError(
            f"{provider} refused our key or this server's address (401): "
            "see the README, Deploy, on email"
        )
    if response.status_code >= 400:
        raise EmailSendError(f"{provider} returned {response.status_code}")


def resend_transport(settings: Settings) -> Transport:
    if settings.resend_api_key is None:
        return log_transport(settings)
    api_key = settings.resend_api_key.get_secret_value()

    def send(message: EmailMessage) -> None:
        body = {
            "from": settings.email_from,
            "to": [message.to],
            "subject": message.subject,
            "text": message.text,
            "html": message.html,
        }
        _post("Resend", RESEND_URL, {"Authorization": f"Bearer {api_key}"}, body)

    return send


def brevo_transport(settings: Settings) -> Transport:
    """Brevo's transactional API; EMAIL_FROM must be a sender verified there."""
    if settings.brevo_api_key is None:
        return log_transport(settings)
    api_key = settings.brevo_api_key.get_secret_value()
    name, address = parseaddr(settings.email_from)
    sender = {"email": address, **({"name": name} if name else {})}

    def send(message: EmailMessage) -> None:
        body = {
            "sender": sender,
            "to": [{"email": message.to}],
            "subject": message.subject,
            "htmlContent": message.html,
            "textContent": message.text,
        }
        _post("Brevo", BREVO_URL, {"api-key": api_key, "accept": "application/json"}, body)

    return send


def log_transport(settings: Settings) -> Transport:
    """No API key: nothing leaves the machine. Development prints the text so
    links (verification, reset) can be followed; production prints nothing."""

    def send(message: EmailMessage) -> None:
        if settings.is_production:
            log.warning(
                "email not sent: RESEND_API_KEY or BREVO_API_KEY is not set (kind=%s)",
                message.kind,
            )
        else:
            log.info("DEV EMAIL (kind=%s) %s\n%s", message.kind, message.subject, message.text)

    return send


class Mailer:
    def __init__(self, sessions: sessionmaker[Session], settings: Settings, transport: Transport):
        self.sessions = sessions
        self.limit = settings.email_budget
        self.reserve = min(settings.email_digest_reserve, self.limit)
        self.transport = transport
        provider = settings.email_provider
        # Without a key the log transport "sends": the log mustn't say "sent".
        self.outcome = f"sent via {provider.title()}" if provider else "not sent (no provider key)"

    def _cap(self, kind: str) -> int:
        """Digests may use the whole budget; everything else leaves the reserve.

        Anonymous traffic (sign-ups, resets) can therefore never spend the
        emails the morning reminders need.
        """
        return self.limit if kind == DIGEST_KIND else self.limit - self.reserve

    def remaining_today(self, kind: str = DIGEST_KIND) -> int:
        with self.sessions() as s:
            sent = s.execute(
                text("SELECT sent_count FROM email_budget WHERE day = :d"), {"d": _today()}
            ).scalar_one_or_none()
        return max(self._cap(kind) - (sent or 0), 0)

    def send(self, message: EmailMessage) -> Sent:
        """Tells a used-up budget (tomorrow is another day) from a provider
        that refused the email or couldn't be reached (tomorrow may not help)."""
        cap = self._cap(message.kind)
        day = _today()
        # Counted first, in its own short transaction: the provider call below
        # holds no row lock and no database connection, so other sends (and
        # requests) never wait on it.
        with self.sessions() as s, s.begin():
            # Atomic check-and-increment: concurrent sends can't pass the cap.
            counted = s.execute(
                text(
                    """
                    INSERT INTO email_budget AS b (day, sent_count) VALUES (:d, 1)
                    ON CONFLICT (day) DO UPDATE
                        SET sent_count = b.sent_count + 1, updated_at = now()
                        WHERE b.sent_count < :limit
                    RETURNING sent_count
                    """
                ),
                {"d": day, "limit": cap},
            ).scalar_one_or_none()
            if counted is None or counted > cap:
                s.rollback()
                log.warning(
                    "email refused: daily budget of %d used up (kind=%s)", cap, message.kind
                )
                return Sent.NO_BUDGET
        try:
            self.transport(message)
        except EmailSendError as exc:
            self._give_back(day)
            log.error("email failed (kind=%s): %s", message.kind, exc)
            return Sent.FAILED
        except BaseException:
            self._give_back(day)
            raise
        log.info("email %s (kind=%s, today=%d/%d)", self.outcome, message.kind, counted, self.limit)
        return Sent.YES

    def _give_back(self, day: date) -> None:
        """Not sent after all: the place counted for it is free again. If this
        fails, the day ends one email short, never one over."""
        with self.sessions() as s, s.begin():
            s.execute(
                text(
                    "UPDATE email_budget SET sent_count = sent_count - 1, updated_at = now() "
                    "WHERE day = :d AND sent_count > 0"
                ),
                {"d": day},
            )


def _today() -> date:
    """Budgets reset at midnight UTC, matching Resend's daily limit (Brevo's
    reset time isn't published; 90% of its allowance leaves room either way)."""
    return datetime.now(UTC).date()
