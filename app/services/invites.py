"""Invite codes for the first accounts (SPEC 4.3). Only their hash is kept.

A code says nothing about who it was for or who used it: no name, no address
and no link to the account."""

import secrets
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException, status
from sqlalchemy import case, func, select, text, update
from sqlalchemy.orm import Session, sessionmaker

from app.db import set_session_token
from app.models import Invite
from app.services.tokens import hash_token

# Accounts that can come in by invitation, all codes together.
MAX_INVITED = 50
MAX_DAYS = 90
# No 0/O, 1/I/L: codes get read out and typed on phones. 31**10 is about 2**49.5.
ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"  # pragma: allowlist secret
LENGTH = 10


def tidy(code: str) -> str:
    """As people type it: any case, with or without the dash or spaces."""
    return "".join(c for c in code.upper() if c.isascii() and c.isalnum())


def _hash(code: str) -> str:
    return hash_token(f"invite:{tidy(code)}")


def use(sessions: sessionmaker[Session], code: str) -> bool:
    """Take one use of a code, for good, whatever happens to the sign-up: the
    answer to a sign-up mustn't depend on whether the email has an account,
    and neither may what is left of the code."""
    if len(tidy(code)) != LENGTH:
        return False
    code_hash = _hash(code)
    with sessions() as db:
        set_session_token(db, code_hash)
        with db.begin():
            used = db.execute(
                update(Invite)
                .where(
                    Invite.code_hash == code_hash,
                    Invite.used_count < Invite.max_uses,
                    Invite.expires_at > datetime.now(UTC),
                )
                # updated_at stays put: the time of use would match the new
                # account's created_at and say which code it came in with.
                .values(used_count=Invite.used_count + 1, updated_at=Invite.updated_at)
                .returning(Invite.id)
            ).one_or_none()
    return used is not None


def places_left(db: Session) -> int:
    """`db` is an admin's session (RLS). A code that ran out of time gives its
    unused places back."""
    now = datetime.now(UTC)
    taken = db.scalar(
        select(
            func.coalesce(
                func.sum(case((Invite.expires_at > now, Invite.max_uses), else_=Invite.used_count)),
                0,
            )
        )
    )
    return max(MAX_INVITED - int(taken or 0), 0)


def create(db: Session, uses: int, days: int) -> tuple[Invite, str]:
    """A new code (not committed). The code itself can't be shown again."""
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext('invites'))"))
    left = places_left(db)
    if uses > left:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"Only {left} of {MAX_INVITED} invited places are left.",
        )
    code = "".join(secrets.choice(ALPHABET) for _ in range(LENGTH))
    invite = Invite(
        code_hash=_hash(code), max_uses=uses, expires_at=datetime.now(UTC) + timedelta(days=days)
    )
    db.add(invite)
    db.flush()
    return invite, f"{code[:5]}-{code[5:]}"
