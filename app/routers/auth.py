"""Sign up, email verification, log in/out and password reset.

Responses never reveal whether an email address has an account: sign-up and
reset requests always answer the same way, and unknown emails cost the same
password-hashing time as known ones.
"""

import logging
import threading
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from sqlalchemy import delete, select, update
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db import get_sessionmaker
from app.deps import (
    Auth,
    AuthDep,
    MailerDep,
    SettingsDep,
    SystemDb,
    client_ip,
    enforce,
    enforce_not_blocked,
    get_limiter,
    optional_auth,
)
from app.errors import describe_db_error, is_unstorable
from app.models import AuthToken, User, UserSession
from app.services import email_templates, invites, metrics, oauth
from app.services.email import Mailer, Sent
from app.services.handles import is_placeholder, new_placeholder
from app.services.passwords import hash_password, needs_rehash, verify_password
from app.services.ratelimit import (
    LOGIN_FAILS_PER_EMAIL,
    LOGIN_FAILS_PER_EMAIL_IP,
    LOGIN_PER_IP,
    RESET_PER_EMAIL,
    RESET_PER_IP,
    SIGNUP_EMAIL_PER_ADDRESS,
    SIGNUP_PER_IP,
    TOKEN_USE_PER_IP,
    VERIFY_RESEND_PER_USER,
    VERIFY_RESEND_PER_USER_DAY,
)
from app.services.sessions import clear_session_cookie, start_session
from app.services.tokens import hash_token, new_token

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/auth", tags=["auth"])

# The email, the sign-up page and /privacy state both times.
VERIFY_TTL = timedelta(minutes=20)
RESET_TTL = timedelta(hours=1)
PASSWORD_MIN, PASSWORD_MAX = 10, 128
CHECK_EMAIL = {"detail": "Check your email to finish signing up."}
RESET_SENT = {"detail": "If that email has an account, a reset link is on its way."}
# For someone signed in who asked for the email, so it can say what happened.
# Unreachable includes "no answer in time", when the email may still arrive.
NOT_SENT = {
    Sent.NO_BUDGET: "We've sent all the emails we can today. Please try again tomorrow.",
    Sent.FAILED: "Something went wrong on our side while sending the email. "
    "If it doesn't arrive, please try again later.",
}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)


def _check_password(value: str) -> str:
    if not PASSWORD_MIN <= len(value) <= PASSWORD_MAX:
        raise ValueError(f"Password must be {PASSWORD_MIN} to {PASSWORD_MAX} characters.")
    if not value.strip():
        raise ValueError("Password can't be only spaces.")
    return value


class SignupIn(_Strict):
    email: EmailStr = Field(max_length=254)
    password: str
    # Sent by pages loaded before handles were chosen after confirming; ignored.
    handle: str | None = Field(default=None, max_length=64)
    invite_code: str = Field(default="", max_length=40)

    @field_validator("email")
    @classmethod
    def _lower(cls, v: str) -> str:
        return v.strip().lower()

    _pw = field_validator("password")(_check_password)


class LoginIn(_Strict):
    email: str = Field(max_length=254)
    password: str = Field(max_length=PASSWORD_MAX)


class TokenIn(_Strict):
    token: str = Field(min_length=20, max_length=128)


class ResetRequestIn(_Strict):
    email: str = Field(max_length=254)


class ResetConfirmIn(TokenIn):
    password: str

    _pw = field_validator("password")(_check_password)


class MeOut(BaseModel):
    id: str
    email: str
    handle: str
    handle_chosen: bool
    email_verified: bool
    reminder_opt_in: bool
    is_admin: bool
    csrf_token: str


def _issue_token(db: Session, user_id: object, purpose: str, ttl: timedelta) -> str:
    # One live token per purpose: issuing a new one retires the old. The person's
    # row is locked first, so two asked for together can't both stay live.
    db.execute(select(User.id).where(User.id == user_id).with_for_update(key_share=True))
    db.execute(delete(AuthToken).where(AuthToken.user_id == user_id, AuthToken.purpose == purpose))
    token = new_token()
    db.add(
        AuthToken(
            user_id=user_id,
            purpose=purpose,
            token_hash=hash_token(token),
            expires_at=datetime.now(UTC) + ttl,
        )
    )
    return token


def _consume_token(db: Session, token: str, purpose: str) -> User | None:
    now = datetime.now(UTC)
    row = db.execute(
        update(AuthToken)
        .where(
            AuthToken.token_hash == hash_token(token),
            AuthToken.purpose == purpose,
            AuthToken.used_at.is_(None),
            AuthToken.expires_at > now,
        )
        .values(used_at=now)
        .returning(AuthToken.user_id)
    ).one_or_none()
    if row is None:
        return None
    return db.get(User, row.user_id)


@router.post("/signup", status_code=status.HTTP_202_ACCEPTED)
def signup(
    body: SignupIn, request: Request, db: SystemDb, mailer: MailerDep, settings: SettingsDep
) -> dict[str, str]:
    enforce(request, SIGNUP_PER_IP, client_ip(request))
    brand = email_templates.Brand.from_settings(settings)

    # Before the email is looked at, so neither the answer nor the code
    # depends on it.
    if settings.invite_only and not invites.use(get_sessionmaker(request), body.invite_code):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            detail="That invite code isn't valid, or has been used up or expired.",
        )

    may_email = get_limiter(request).hit(SIGNUP_EMAIL_PER_ADDRESS, body.email)

    existing = db.scalar(select(User).where(User.email == body.email))
    if existing is not None:
        hash_password(body.password)  # same cost as the new-account path
        db.rollback()
        if may_email:
            mailer.send(email_templates.already_registered(brand, body.email))
        return CHECK_EMAIL

    # The handle is chosen after the email is confirmed (app/services/handles.py).
    user = User(
        email=body.email, handle=new_placeholder(), password_hash=hash_password(body.password)
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        # Lost a race on the same email: the same answer as any other sign-up.
        db.rollback()
        return CHECK_EMAIL
    token = _issue_token(db, user.id, "verify_email", VERIFY_TTL)
    db.commit()
    metrics.count(
        request.app.state.settings.daily_counts_enabled, get_sessionmaker(request), metrics.SIGN_UP
    )
    if may_email:
        mailer.send(email_templates.verify_email(brand, user.email, user.handle, token))
    return CHECK_EMAIL


# Only failures count, and a failure is known only once the password has been
# checked: tries sent together would all get in before the first was counted.
# So they take turns, per address and per account. A fixed number of locks,
# shared out by hash; always the address's first, so nobody waits in a ring.
_ip_turns = [threading.Lock() for _ in range(64)]
_email_turns = [threading.Lock() for _ in range(64)]


def _check_login(request: Request, db: Session, email: str, password: str, ip: str) -> User:
    email_ip = f"{email}|{ip}"
    with _ip_turns[hash(ip) % 64]:
        # Per IP too, failures only: many people share one address on mobile
        # data (carrier-grade NAT), cybercafés and campuses.
        enforce_not_blocked(request, LOGIN_PER_IP, ip)
        with _email_turns[hash(email) % 64]:
            enforce_not_blocked(request, LOGIN_FAILS_PER_EMAIL_IP, email_ip)
            enforce_not_blocked(request, LOGIN_FAILS_PER_EMAIL, email)
            user = db.scalar(select(User).where(User.email == email, User.deleted_at.is_(None)))
            password_ok = verify_password(user.password_hash if user else None, password)
            if user is not None and password_ok:
                return user
            limiter = get_limiter(request)
            limiter.hit(LOGIN_PER_IP, ip)
            limiter.hit(LOGIN_FAILS_PER_EMAIL_IP, email_ip)
            limiter.hit(LOGIN_FAILS_PER_EMAIL, email)
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Wrong email or password.")


@router.post("/login")
def login(
    body: LoginIn, request: Request, response: Response, db: SystemDb, settings: SettingsDep
) -> dict[str, str]:
    email = body.email.strip().lower()
    user = _check_login(request, db, email, body.password, client_ip(request))
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)
    start_session(db, response, settings, user)
    db.commit()
    return {"detail": "Signed in."}


@router.post("/logout")
def logout(auth: AuthDep, response: Response, db: SystemDb, settings: SettingsDep) -> Response:
    db.execute(delete(UserSession).where(UserSession.id == auth.session_id))
    db.commit()
    clear_session_cookie(response, settings)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get("/me")
def me(
    auth: Annotated[Auth | None, Depends(optional_auth)], db: SystemDb, response: Response
) -> MeOut:
    response.headers["Cache-Control"] = "no-store"
    if auth is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Please sign in.")
    user = db.get(User, auth.user_id)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Please sign in.")
    return MeOut(
        id=str(user.id),
        email=user.email,
        handle=user.handle,
        handle_chosen=not is_placeholder(user.handle),
        email_verified=user.email_verified_at is not None,
        reminder_opt_in=user.reminder_opt_in,
        is_admin=user.is_admin and user.email_verified_at is not None,
        csrf_token=auth.csrf_token,
    )


@router.post("/verify-email")
def verify_email(body: TokenIn, request: Request, db: SystemDb) -> dict[str, str]:
    enforce(request, TOKEN_USE_PER_IP, client_ip(request))
    user = _consume_token(db, body.token, "verify_email")
    if user is None:
        db.rollback()
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail="This link has expired or was already used. "
            "Links work for 20 minutes, and only the newest one works.",
        )
    user.email_verified_at = user.email_verified_at or datetime.now(UTC)
    db.commit()
    return {"detail": "Email confirmed."}


@router.post("/resend-verification", status_code=status.HTTP_202_ACCEPTED)
def resend_verification(
    auth: AuthDep, request: Request, db: SystemDb, mailer: MailerDep, settings: SettingsDep
) -> dict[str, str]:
    enforce(request, VERIFY_RESEND_PER_USER, str(auth.user_id))
    enforce(request, VERIFY_RESEND_PER_USER_DAY, str(auth.user_id))
    user = db.get(User, auth.user_id)
    if user is None or user.email_verified_at is not None:
        return {"detail": "Your email is already confirmed."}
    token = _issue_token(db, user.id, "verify_email", VERIFY_TTL)
    db.commit()
    brand = email_templates.Brand.from_settings(settings)
    sent = mailer.send(email_templates.verify_email(brand, user.email, user.handle, token))
    if sent is not Sent.YES:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=NOT_SENT[sent])
    return {"detail": "Check your email. The link works for 20 minutes."}


@router.post("/password-reset/request", status_code=status.HTTP_202_ACCEPTED)
def request_reset(
    body: ResetRequestIn,
    request: Request,
    later: BackgroundTasks,
    mailer: MailerDep,
    settings: SettingsDep,
) -> dict[str, str]:
    email = body.email.strip().lower()
    enforce(request, RESET_PER_IP, client_ip(request))
    enforce(request, RESET_PER_EMAIL, email)
    # All of it after the answer: looking the address up, storing a token and
    # sending take time only for a real account, and that time would say so.
    later.add_task(_send_reset, get_sessionmaker(request), mailer, settings, email)
    return RESET_SENT


def _send_reset(
    sessions: sessionmaker[Session], mailer: Mailer, settings: Settings, email: str
) -> None:
    try:
        with sessions() as db:
            user = db.scalar(select(User).where(User.email == email, User.deleted_at.is_(None)))
            if user is None:
                return
            token = _issue_token(db, user.id, "reset_password", RESET_TTL)
            db.commit()
        brand = email_templates.Brand.from_settings(settings)
        mailer.send(email_templates.password_reset(brand, user.email, token))
    except DBAPIError as exc:
        # Nobody is waiting for this answer: log it by code, as elsewhere.
        if not is_unstorable(exc):
            log.error("database error sending a reset: %s", describe_db_error(exc))


@router.post("/password-reset/confirm")
def confirm_reset(
    body: ResetConfirmIn, request: Request, response: Response, db: SystemDb, settings: SettingsDep
) -> dict[str, str]:
    enforce(request, TOKEN_USE_PER_IP, client_ip(request))
    user = _consume_token(db, body.token, "reset_password")
    if user is None:
        db.rollback()
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail="This link has expired or was already used."
        )
    user.password_hash = hash_password(body.password)
    # Following the emailed link proves the address too.
    user.email_verified_at = user.email_verified_at or datetime.now(UTC)
    # Sign out everywhere (connected apps too), then sign in here.
    db.execute(delete(UserSession).where(UserSession.user_id == user.id))
    start_session(db, response, settings, user)
    # Before and after: nothing allowed in meanwhile by the old session survives,
    # and a failure leaves the old password rather than the old connections.
    # So this one holds two pool connections at once, on purpose (rare and
    # rate-limited per IP).
    sessions = get_sessionmaker(request)
    oauth.disconnect_all(sessions, user.id)
    db.commit()
    oauth.disconnect_all(sessions, user.id)
    return {"detail": "Password changed."}
