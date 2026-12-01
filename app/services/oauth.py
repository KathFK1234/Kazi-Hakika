"""The OAuth 2.1 authorization server behind the connector (SPEC 3.1).

Public clients only, authorization code with PKCE S256. Codes and tokens are
256-bit random values stored as SHA-256 hashes. Everything a person owns here
(grants, codes, tokens) is under forced RLS: a presented code or token is
first looked up in a session that can read only the row with that hash, then
every change happens in a session bound to the row's owner.

Nothing here logs a code, a token, a URL, a client name or a user.
"""

import base64
import hashlib
import hmac
import logging
import re
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode, urlsplit

from sqlalchemy import delete, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.db import set_session_token, set_session_user
from app.models import (
    COMPASS_SCOPES,
    OAUTH_SCOPES,
    OAuthClient,
    OAuthCode,
    OAuthGrant,
    OAuthToken,
    User,
)
from app.services.tokens import hash_token, new_token

log = logging.getLogger(__name__)

# Asking for a refresh token is allowed and changes nothing: one always comes.
OFFLINE_ACCESS = "offline_access"
CODE_TTL = timedelta(seconds=120)
ACCESS_TTL = timedelta(hours=1)
REFRESH_TTL = timedelta(days=30)
# Used refresh tokens are kept this long so their reuse is noticed.
REUSE_WINDOW = timedelta(days=7)
TOUCH_EVERY = timedelta(hours=1)
MAX_GRANTS_PER_USER = 20
MAX_LIVE_CODES_PER_USER = 10
MAX_CLIENTS = 1000
MAX_REDIRECT_URIS = 10
MAX_REDIRECT_URI = 512
MAX_CLIENT_NAME = 60
MAX_STATE = 4096
# Registered but never connected by anyone: gone after a day (sooner if the
# table is full). Connected once, but by nobody for this long: gone too.
UNUSED_CLIENT_TTL = timedelta(days=1)
EVICTABLE_AFTER = timedelta(hours=1)
IDLE_CLIENT_TTL = timedelta(days=7)

# The two apps /connect explains, by the one address each registers with. An
# answer sent there reaches nobody else, so the name is true, everyone can
# share one registration, and a flood of other registrations can't crowd them
# out: they skip the caps and limits, and are never purged (ChatGPT keeps its
# client_id for as long as the connection lasts).
KNOWN_APPS = {
    "https://claude.ai/api/mcp/auth_callback": "Claude",
    "https://chatgpt.com/connector_platform_oauth_redirect": "ChatGPT",
}

# Prefixes say what a leaked value is (and let secret scanners spot it).
CODE_PREFIX = "khc_"
ACCESS_PREFIX = "kha_"
REFRESH_PREFIX = "khr_"
_VALUE = re.compile(r"kh[acr]_[A-Za-z0-9_-]{43}")
_CHALLENGE = re.compile(r"[A-Za-z0-9_-]{43}")
_VERIFIER = re.compile(r"[A-Za-z0-9._~-]{43,128}")
_URI_CHARS = re.compile(r"[A-Za-z0-9._~:/?\[\]@!$&'()*+,;=%-]+")
_HOST = re.compile(r"(?=.{1,253}$)[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+")
LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class OAuthError(Exception):
    """An error in OAuth's own vocabulary. `description` is ours, never input."""

    def __init__(self, error: str, description: str) -> None:
        super().__init__(error)
        self.error = error
        self.description = description


# --- registration ----------------------------------------------------------


def clean_client_name(value: object) -> str:
    """What the consent screen may show: one line, printable, short. Control,
    formatting (bidi overrides, zero-width) and private characters go."""
    if not isinstance(value, str):
        return "Unnamed app"
    value = unicodedata.normalize("NFKC", value[:500])
    kept = "".join(
        " " if unicodedata.category(c) in ("Zs", "Zl", "Zp") or c in "\t\r\n" else c
        for c in value
        if c in "\t\r\n" or unicodedata.category(c)[0] != "C"
    )
    return " ".join(kept.split())[:MAX_CLIENT_NAME].strip() or "Unnamed app"


def redirect_host(uri: str) -> str:
    return urlsplit(uri).hostname or ""


def is_loopback(uri: str) -> bool:
    return redirect_host(uri) in LOOPBACK_HOSTS


def valid_redirect_uri(value: object) -> bool:
    """https with a real ASCII host name, or http on this computer. Nothing
    else: no custom schemes, IP addresses, credentials, fragments or spaces."""
    if not isinstance(value, str) or not 1 <= len(value) <= MAX_REDIRECT_URI:
        return False
    if not _URI_CHARS.fullmatch(value):
        return False
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        return False
    host = parts.hostname or ""
    if "@" in parts.netloc or parts.netloc.endswith(":") or port == 0:
        return False
    # Written exactly as it will be compared: no upper-case scheme or host.
    if not value.startswith(f"{parts.scheme}://{parts.netloc.lower()}"):
        return False
    if parts.scheme == "http":
        return host in LOOPBACK_HOSTS
    if parts.scheme != "https":
        return False
    # A last label of digits would be an IP address.
    return bool(_HOST.fullmatch(host)) and not host.rsplit(".", 1)[-1].isdigit()


@dataclass(frozen=True)
class Registered:
    client_id: str
    client_name: str
    redirect_uris: list[str]
    created_at: datetime


def known_app(redirect_uris: object) -> str | None:
    """The address, if this is exactly one of KNOWN_APPS and nothing more."""
    match redirect_uris:
        case [str(uri)] if uri in KNOWN_APPS:
            return uri
    return None


def _register_known(sessions: sessionmaker[Session], uri: str) -> Registered:
    """The shared registration for a known app, made the first time."""
    # The same id every time, and not a secret: public clients have none.
    client_id = KNOWN_APPS[uri].lower()
    with sessions() as db, db.begin():
        db.execute(
            insert(OAuthClient)
            .values(client_id=client_id, client_name=KNOWN_APPS[uri], redirect_uris=[uri])
            .on_conflict_do_nothing(index_elements=["client_id"])
        )
        client = db.scalars(select(OAuthClient).where(OAuthClient.client_id == client_id)).one()
        return Registered(client_id, client.client_name, [uri], client.created_at)


def register(
    sessions: sessionmaker[Session], client_name: object, redirect_uris: object
) -> Registered:
    if (
        not isinstance(redirect_uris, list)
        or not 1 <= len(redirect_uris) <= MAX_REDIRECT_URIS
        or not all(valid_redirect_uri(u) for u in redirect_uris)
    ):
        raise OAuthError(
            "invalid_redirect_uri",
            f"Send 1 to {MAX_REDIRECT_URIS} redirect URIs: https, or http on localhost.",
        )
    if (uri := known_app(redirect_uris)) is not None:
        return _register_known(sessions, uri)
    now = datetime.now(UTC)
    with sessions() as db, db.begin():
        # One registration at a time, so the cap can't be raced past.
        db.execute(text("SELECT pg_advisory_xact_lock(hashtext('oauth_clients'))"))
        count = db.scalar(select(func.count()).select_from(OAuthClient)) or 0
        if count >= MAX_CLIENTS:
            # Make room by dropping the oldest ones nobody ever approved.
            stale = (
                select(OAuthClient.id)
                .where(
                    OAuthClient.last_used_at.is_(None),
                    OAuthClient.created_at < now - EVICTABLE_AFTER,
                )
                .order_by(OAuthClient.created_at)
                .limit(max(count - MAX_CLIENTS + 1, 100))
            )
            removed = db.execute(
                delete(OAuthClient).where(OAuthClient.id.in_(stale)).returning(OAuthClient.id)
            ).all()
            if count - len(removed) >= MAX_CLIENTS:
                raise OAuthError(
                    "temporarily_unavailable", "Too many apps are registered. Try again later."
                )
        client = OAuthClient(
            client_id=new_token(),
            client_name=clean_client_name(client_name),
            redirect_uris=list(dict.fromkeys(redirect_uris)),
            created_at=now,
        )
        db.add(client)
        db.flush()
        return Registered(client.client_id, client.client_name, list(client.redirect_uris), now)


# --- authorization ---------------------------------------------------------


@dataclass(frozen=True)
class AuthorizeRequest:
    """The parameters an app sent, already validated."""

    client_pk: uuid.UUID
    client_name: str
    redirect_uri: str
    state: str | None
    code_challenge: str
    scopes: list[str]
    resource: str


class RedirectableError(OAuthError):
    """Valid client and redirect URI, so the app may be told what went wrong."""

    def __init__(self, error: str, description: str, return_to: str) -> None:
        super().__init__(error, description)
        self.return_to = return_to


def return_url(issuer: str, redirect_uri: str, state: str | None, **params: str) -> str:
    """The redirect back to the app, with `iss` (RFC 9207) on every answer."""
    if state is not None:
        params["state"] = state
    params["iss"] = issuer
    joiner = "&" if urlsplit(redirect_uri).query else "?"
    if redirect_uri.endswith("?"):
        joiner = ""
    return redirect_uri + joiner + urlencode(params)


def same_resource(value: str, expected: str) -> bool:
    """Exact, except for letter case in scheme and host, and a trailing slash."""
    try:
        parts = urlsplit(value)
    except ValueError:
        return False
    head = f"{parts.scheme}://{parts.netloc}".lower()
    rest = value[len(head) :].rstrip("/")
    return hmac.compare_digest((head + rest).encode(), expected.encode())


def offered_scopes(dira: bool) -> tuple[str, ...]:
    """What an app can be allowed now: Dira's only while Dira is on."""
    return tuple(s for s in OAUTH_SCOPES if dira or s not in COMPASS_SCOPES)


def parse_authorize(
    db: Session, issuer: str, resource: str, params: dict[str, str], *, dira: bool
) -> AuthorizeRequest:
    """Checks in OAuth's order: until the client and redirect URI are known
    good, errors are only shown here and never sent anywhere."""
    client_id = params.get("client_id", "")
    client = (
        db.scalar(select(OAuthClient).where(OAuthClient.client_id == client_id))
        if 1 <= len(client_id) <= 64 and client_id.isascii() and client_id.isprintable()
        else None
    )
    if client is None:
        raise OAuthError(
            "invalid_client",
            "This app isn't registered here (or its registration has expired). "
            "Remove the connector in your AI app and add it again.",
        )
    redirect_uri = params.get("redirect_uri", "")
    # Exact string match, with no exceptions.
    if redirect_uri not in client.redirect_uris:
        raise OAuthError(
            "invalid_redirect_uri",
            "The app asked us to send you somewhere it didn't register, so we stopped.",
        )
    state = params.get("state")
    if state is not None and len(state) > MAX_STATE:
        raise OAuthError("invalid_request", "The app sent a request that is too long.")

    def fail(error: str, description: str) -> RedirectableError:
        url = return_url(issuer, redirect_uri, state, error=error, error_description=description)
        return RedirectableError(error, description, url)

    if params.get("response_type") != "code":
        raise fail("unsupported_response_type", "Only response_type=code is supported.")
    challenge = params.get("code_challenge", "")
    if params.get("code_challenge_method") != "S256" or not _CHALLENGE.fullmatch(challenge):
        raise fail("invalid_request", "PKCE with code_challenge_method=S256 is required.")
    if not same_resource(params.get("resource", ""), resource):
        raise fail("invalid_target", "The resource parameter must be this server's MCP endpoint.")
    asked = params.get("scope", "").split()
    if not asked:
        asked = [OAUTH_SCOPES[0]]
    if any(s not in OAUTH_SCOPES and s != OFFLINE_ACCESS for s in asked):
        raise fail("invalid_scope", "The app asked for a permission that doesn't exist.")
    # One that isn't offered now is left out, not refused: the app may have
    # learned of it while it was.
    scopes = [s for s in offered_scopes(dira) if s in asked]
    if not scopes:
        raise fail("invalid_scope", "The app asked for no permission.")
    return AuthorizeRequest(
        client_pk=client.id,
        client_name=client.client_name,
        redirect_uri=redirect_uri,
        state=state,
        code_challenge=challenge,
        scopes=scopes,
        resource=resource,
    )


def _at_cap(db: Session, user_id: uuid.UUID, client_pk: uuid.UUID) -> bool:
    """Connecting an app already connected replaces it, so that one isn't counted."""
    others = db.scalar(
        select(func.count())
        .select_from(OAuthGrant)
        .where(OAuthGrant.user_id == user_id, OAuthGrant.client_id != client_pk)
    )
    return (others or 0) >= MAX_GRANTS_PER_USER


def issue_code(
    sessions: sessionmaker[Session], user_id: uuid.UUID, req: AuthorizeRequest, scopes: list[str]
) -> str:
    """The person said yes: a single-use code for what they ticked."""
    now = datetime.now(UTC)
    with sessions() as db:
        set_session_user(db, user_id)
        with db.begin():
            # Held until the code is stored: a client nobody has used may be
            # dropped at any moment, and codes refer to it.
            kept = db.scalar(
                select(OAuthClient.id)
                .where(OAuthClient.id == req.client_pk)
                .with_for_update(key_share=True)
            )
            if kept is None:
                raise OAuthError(
                    "invalid_client",
                    "This app's registration has just expired. Add the connector again.",
                )
            db.execute(
                delete(OAuthGrant).where(
                    OAuthGrant.user_id == user_id, OAuthGrant.expires_at <= now
                )
            )
            if _at_cap(db, user_id, req.client_pk):
                raise OAuthError(
                    "access_denied",
                    f"You already have {MAX_GRANTS_PER_USER} connected apps. "
                    "Disconnect one in Settings first.",
                )
            # Unexchanged codes from abandoned attempts don't pile up.
            spare = (
                select(OAuthCode.id)
                .where(OAuthCode.user_id == user_id, OAuthCode.used_at.is_(None))
                .order_by(OAuthCode.created_at.desc(), OAuthCode.id)
                .offset(MAX_LIVE_CODES_PER_USER - 1)
            )
            db.execute(
                delete(OAuthCode).where(
                    OAuthCode.user_id == user_id,
                    or_(
                        OAuthCode.id.in_(spare),
                        (OAuthCode.used_at.is_(None)) & (OAuthCode.expires_at <= now),
                    ),
                )
            )
            code = CODE_PREFIX + new_token()
            db.add(
                OAuthCode(
                    user_id=user_id,
                    client_id=req.client_pk,
                    code_hash=hash_token(code),
                    redirect_uri=req.redirect_uri,
                    code_challenge=req.code_challenge,
                    scopes=scopes,
                    resource=req.resource,
                    expires_at=now + CODE_TTL,
                )
            )
    return code


# --- tokens ----------------------------------------------------------------


@dataclass(frozen=True)
class TokenPair:
    access_token: str
    refresh_token: str
    scopes: list[str]
    expires_in: int = int(ACCESS_TTL.total_seconds())


def _is(value: str, prefix: str) -> bool:
    return value.startswith(prefix) and _VALUE.fullmatch(value) is not None


def looks_like_access_token(value: str) -> bool:
    """The right shape, so worth a lookup. Says nothing about being good."""
    return _is(value, ACCESS_PREFIX)


def _client_pk(sessions: sessionmaker[Session], client_id: str) -> uuid.UUID:
    pk = None
    if 1 <= len(client_id) <= 64 and client_id.isascii() and client_id.isprintable():
        with sessions() as db:
            pk = db.scalar(select(OAuthClient.id).where(OAuthClient.client_id == client_id))
    if pk is None:
        raise OAuthError("invalid_client", "Unknown client.")
    return pk


def pkce_ok(verifier: str, challenge: str) -> bool:
    if not _VERIFIER.fullmatch(verifier):
        return False
    digest = hashlib.sha256(verifier.encode()).digest()
    expected = base64.urlsafe_b64encode(digest).rstrip(b"=")
    return hmac.compare_digest(expected, challenge.encode())


def _mint(db: Session, user_id: uuid.UUID, grant: OAuthGrant, now: datetime) -> TokenPair:
    """A new access and refresh token for a grant (caller commits)."""
    access, refresh = ACCESS_PREFIX + new_token(), REFRESH_PREFIX + new_token()
    for kind, value, ttl in (("access", access, ACCESS_TTL), ("refresh", refresh, REFRESH_TTL)):
        db.add(
            OAuthToken(
                user_id=user_id,
                grant_id=grant.id,
                kind=kind,
                token_hash=hash_token(value),
                expires_at=now + ttl,
            )
        )
    grant.expires_at = now + REFRESH_TTL
    # Once an hour at most: Claude's row is shared by everyone who uses it, and
    # each writer would hold it, and so the next refresh, until its commit.
    db.execute(
        update(OAuthClient)
        .where(
            OAuthClient.id == grant.client_id,
            or_(OAuthClient.last_used_at.is_(None), OAuthClient.last_used_at < now - TOUCH_EVERY),
        )
        .values(last_used_at=now)
    )
    return TokenPair(access, refresh, list(grant.scopes))


INVALID_CODE = ("invalid_grant", "The code is wrong, expired or already used.")
INVALID_REFRESH = ("invalid_grant", "The refresh token is wrong, expired or already used.")


def exchange_code(
    sessions: sessionmaker[Session], expected_resource: str, form: dict[str, str]
) -> TokenPair:
    try:
        return _exchange_code(sessions, expected_resource, form)
    except IntegrityError:
        # The app's registration or the account was deleted meanwhile, and
        # what was being stored refers to it.
        raise OAuthError(*INVALID_CODE) from None


def _exchange_code(
    sessions: sessionmaker[Session], expected_resource: str, form: dict[str, str]
) -> TokenPair:
    client_pk = _client_pk(sessions, form.get("client_id", ""))
    code = form.get("code", "")
    if not _is(code, CODE_PREFIX):
        raise OAuthError(*INVALID_CODE)
    code_hash = hash_token(code)
    with sessions() as db:
        set_session_token(db, code_hash)
        owner = db.scalar(
            select(OAuthCode.user_id)
            .join(User, User.id == OAuthCode.user_id)
            .where(OAuthCode.code_hash == code_hash, User.deleted_at.is_(None))
        )
    if owner is None:
        raise OAuthError(*INVALID_CODE)

    now = datetime.now(UTC)
    with sessions() as db:
        set_session_user(db, owner)
        # Used up first, in its own transaction: whatever happens next, this
        # code never works again, and two racing exchanges can't both win.
        with db.begin():
            row = db.execute(
                update(OAuthCode)
                .where(
                    OAuthCode.code_hash == code_hash,
                    OAuthCode.user_id == owner,
                    OAuthCode.used_at.is_(None),
                )
                .values(used_at=now)
                .returning(OAuthCode)
            ).scalar_one_or_none()
            if row is None:
                # A second use: whoever got tokens from it loses them.
                revoked = db.execute(
                    delete(OAuthGrant)
                    .where(
                        OAuthGrant.user_id == owner,
                        OAuthGrant.id.in_(
                            select(OAuthCode.grant_id).where(
                                OAuthCode.code_hash == code_hash, OAuthCode.user_id == owner
                            )
                        ),
                    )
                    .returning(OAuthGrant.id)
                ).all()
                if not revoked:
                    # Its first use may still be creating the grant: without
                    # its code it can't.
                    db.execute(
                        delete(OAuthCode).where(
                            OAuthCode.code_hash == code_hash, OAuthCode.user_id == owner
                        )
                    )
                log.warning("oauth: an authorization code was replayed; grant revoked")
        if (
            row is None
            or row.expires_at <= now
            or row.client_id != client_pk
            or ("redirect_uri" in form and form["redirect_uri"] != row.redirect_uri)
            or not pkce_ok(form.get("code_verifier", ""), row.code_challenge)
        ):
            raise OAuthError(*INVALID_CODE)
        asked = form.get("resource", row.resource)
        if not same_resource(asked, row.resource) or row.resource != expected_resource:
            raise OAuthError("invalid_target", "That isn't the resource the code was issued for.")
        with db.begin():
            # One at a time per person: several codes approved below the cap
            # must not be exchanged past it.
            db.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
                {"k": f"oauth:{owner}"},
            )
            if _at_cap(db, owner, client_pk):
                raise OAuthError("invalid_grant", "Too many apps are connected already.")
            # Connecting the same app again replaces the old connection.
            db.execute(
                delete(OAuthGrant).where(
                    OAuthGrant.user_id == owner, OAuthGrant.client_id == client_pk
                )
            )
            grant = OAuthGrant(
                user_id=owner,
                client_id=client_pk,
                scopes=list(row.scopes),
                resource=row.resource,
                expires_at=now + REFRESH_TTL,
            )
            db.add(grant)
            db.flush()
            kept = db.execute(
                update(OAuthCode)
                .where(OAuthCode.id == row.id, OAuthCode.user_id == owner)
                .values(grant_id=grant.id)
                .returning(OAuthCode.id)
            ).one_or_none()
            if kept is None:
                # Taken away since we used it up (a password reset, a
                # replay, a disconnect): rolls the new grant back.
                raise OAuthError(*INVALID_CODE)
            return _mint(db, owner, grant, now)


def refresh(
    sessions: sessionmaker[Session], expected_resource: str, form: dict[str, str]
) -> TokenPair:
    client_pk = _client_pk(sessions, form.get("client_id", ""))
    value = form.get("refresh_token", "")
    if not _is(value, REFRESH_PREFIX):
        raise OAuthError(*INVALID_REFRESH)
    found = _presented(sessions, value, "refresh")
    if found is None:
        raise OAuthError(*INVALID_REFRESH)
    owner, grant_id = found
    now = datetime.now(UTC)
    with sessions() as db:
        set_session_user(db, owner)
        with db.begin():
            grant = db.scalar(
                select(OAuthGrant)
                .where(OAuthGrant.id == grant_id, OAuthGrant.user_id == owner)
                .with_for_update()
            )
            if grant is None or grant.client_id != client_pk:
                # Someone else's token: refuse, without using it up.
                raise OAuthError(*INVALID_REFRESH)
            if grant.resource != expected_resource or not same_resource(
                form.get("resource", grant.resource), grant.resource
            ):
                raise OAuthError("invalid_target", "That isn't the resource this token is for.")
            used = db.execute(
                update(OAuthToken)
                .where(
                    OAuthToken.token_hash == hash_token(value),
                    OAuthToken.user_id == owner,
                    OAuthToken.used_at.is_(None),
                )
                .values(used_at=now)
                .returning(OAuthToken.expires_at)
            ).scalar_one_or_none()
            if used is not None and used > now:
                # No narrower scopes: the pair always carries what was granted.
                db.execute(
                    delete(OAuthToken).where(
                        OAuthToken.user_id == owner,
                        OAuthToken.grant_id == grant_id,
                        or_(
                            OAuthToken.expires_at <= now,
                            OAuthToken.used_at < now - REUSE_WINDOW,
                        ),
                    )
                )
                return _mint(db, owner, grant, now)
            if used is None:
                # Already used once: two parties hold it, so nobody keeps it.
                db.execute(
                    delete(OAuthGrant).where(OAuthGrant.id == grant_id, OAuthGrant.user_id == owner)
                )
                log.warning("oauth: a refresh token was reused; grant revoked")
    raise OAuthError(*INVALID_REFRESH)


def _presented(
    sessions: sessionmaker[Session], value: str, kind: str
) -> tuple[uuid.UUID, uuid.UUID] | None:
    """(owner, grant) of a presented token, whether or not it's still good."""
    token_hash = hash_token(value)
    with sessions() as db:
        set_session_token(db, token_hash)
        row = db.execute(
            select(OAuthToken.user_id, OAuthToken.grant_id)
            .join(User, User.id == OAuthToken.user_id)
            .where(
                OAuthToken.token_hash == token_hash,
                OAuthToken.kind == kind,
                User.deleted_at.is_(None),
            )
        ).one_or_none()
    return (row.user_id, row.grant_id) if row else None


def revoke_token(sessions: sessionmaker[Session], form: dict[str, str]) -> None:
    """RFC 7009: revoking either token ends the whole connection. Unknown
    tokens, or another client's, are ignored and answered the same."""
    client_pk = _client_pk(sessions, form.get("client_id", ""))
    value = form.get("token", "")
    for prefix, kind in ((ACCESS_PREFIX, "access"), (REFRESH_PREFIX, "refresh")):
        if not _is(value, prefix):
            continue
        found = _presented(sessions, value, kind)
        if found is None:
            return
        owner, grant_id = found
        with sessions() as db:
            set_session_user(db, owner)
            with db.begin():
                db.execute(
                    delete(OAuthGrant).where(
                        OAuthGrant.id == grant_id,
                        OAuthGrant.user_id == owner,
                        OAuthGrant.client_id == client_pk,
                    )
                )


@dataclass(frozen=True)
class Access:
    user_id: uuid.UUID
    grant_id: uuid.UUID
    scopes: frozenset[str]


def check_access(
    sessions: sessionmaker[Session], expected_resource: str, value: str
) -> Access | None:
    """Who a bearer token speaks for, or None (wrong, expired, revoked, a
    refresh token, or issued for another audience)."""
    if not _is(value, ACCESS_PREFIX):
        return None
    now = datetime.now(UTC)
    token_hash = hash_token(value)
    with sessions() as db:
        set_session_token(db, token_hash)
        row = db.execute(
            select(OAuthToken.user_id, OAuthToken.grant_id)
            .join(User, User.id == OAuthToken.user_id)
            .where(
                OAuthToken.token_hash == token_hash,
                OAuthToken.kind == "access",
                OAuthToken.expires_at > now,
                User.deleted_at.is_(None),
            )
        ).one_or_none()
    if row is None:
        return None
    with sessions() as db:
        set_session_user(db, row.user_id)
        with db.begin():
            grant = db.scalar(
                select(OAuthGrant).where(
                    OAuthGrant.id == row.grant_id,
                    OAuthGrant.user_id == row.user_id,
                    OAuthGrant.resource == expected_resource,
                    OAuthGrant.expires_at > now,
                )
            )
            if grant is None:
                return None
            if grant.last_used_at is None or grant.last_used_at < now - TOUCH_EVERY:
                touched = db.execute(
                    update(OAuthGrant)
                    .where(OAuthGrant.id == grant.id, OAuthGrant.user_id == row.user_id)
                    .values(last_used_at=now)
                    .returning(OAuthGrant.id)
                ).one_or_none()
                if touched is None:  # disconnected since we read it
                    return None
            return Access(row.user_id, grant.id, frozenset(grant.scopes))


# --- what people and the daily job do --------------------------------------


@dataclass(frozen=True)
class Connection:
    id: uuid.UUID
    client_name: str
    redirect_hosts: list[str]
    scopes: list[str]
    created_at: datetime
    last_used_at: datetime | None
    expires_at: datetime


def connections(db: Session, user_id: uuid.UUID) -> list[Connection]:
    """Must run in a session RLS-bound to user_id; the filter is repeated here too."""
    rows = db.execute(
        select(OAuthGrant, OAuthClient.client_name, OAuthClient.redirect_uris)
        .join(OAuthClient, OAuthClient.id == OAuthGrant.client_id)
        .where(OAuthGrant.user_id == user_id, OAuthGrant.expires_at > datetime.now(UTC))
        .order_by(OAuthGrant.created_at.desc(), OAuthGrant.id)
    ).all()
    return [
        Connection(
            id=grant.id,
            client_name=name,
            redirect_hosts=sorted({redirect_host(u) for u in uris}),
            scopes=[s for s in OAUTH_SCOPES if s in grant.scopes],
            created_at=grant.created_at,
            last_used_at=grant.last_used_at,
            expires_at=grant.expires_at,
        )
        for grant, name, uris in rows
    ]


def disconnect(db: Session, user_id: uuid.UUID, grant_id: uuid.UUID) -> bool:
    """Ends the connection, and any approval of the same app not yet used."""
    client_pk = db.scalar(
        select(OAuthGrant.client_id).where(OAuthGrant.id == grant_id, OAuthGrant.user_id == user_id)
    )
    if client_pk is None:
        db.rollback()
        return False
    # Codes first, as in disconnect_all.
    db.execute(
        delete(OAuthCode).where(OAuthCode.user_id == user_id, OAuthCode.client_id == client_pk)
    )
    db.execute(
        delete(OAuthGrant).where(OAuthGrant.user_id == user_id, OAuthGrant.client_id == client_pk)
    )
    db.commit()
    return True


def disconnect_all(sessions: sessionmaker[Session], user_id: uuid.UUID) -> None:
    """After a password reset: whoever had the account loses their apps too.

    Codes go first: an exchange in progress either finds its code gone, or
    has it locked until its grant is committed and can be deleted below."""
    with sessions() as db:
        set_session_user(db, user_id)
        with db.begin():
            db.execute(delete(OAuthCode).where(OAuthCode.user_id == user_id))
            db.execute(delete(OAuthGrant).where(OAuthGrant.user_id == user_id))


@dataclass(frozen=True)
class Purged:
    codes: int
    tokens: int
    grants: int
    clients: int


def purge(db: Session, now: datetime) -> Purged:
    """The daily job's tidy-up, in its own session (app.job); caller commits."""
    codes = db.execute(delete(OAuthCode).where(OAuthCode.expires_at < now - timedelta(days=1)))
    tokens = db.execute(
        delete(OAuthToken).where(
            or_(OAuthToken.expires_at <= now, OAuthToken.used_at < now - REUSE_WINDOW)
        )
    )
    grants = db.execute(delete(OAuthGrant).where(OAuthGrant.expires_at <= now))
    clients = db.execute(
        delete(OAuthClient).where(
            OAuthClient.client_id.not_in([name.lower() for name in KNOWN_APPS.values()]),
            or_(
                (OAuthClient.last_used_at.is_(None))
                & (OAuthClient.created_at < now - UNUSED_CLIENT_TTL),
                OAuthClient.last_used_at < now - IDLE_CLIENT_TTL,
            ),
            # Somebody is still connected (this session may read every grant).
            ~select(OAuthGrant.id).where(OAuthGrant.client_id == OAuthClient.id).exists(),
        )
    )
    return Purged(*(r.rowcount for r in (codes, tokens, grants, clients)))  # type: ignore[attr-defined]
