"""The handles of deleted accounts, kept from anyone else for 12 months.

Only a handle others may have seen on the board is kept, so nobody can pass as
the person who left or shed a bad record. All that stays is a code made from
the handle with SECRET_KEY, which can't be turned back without that key, and
the day it ends."""

import hashlib
import hmac
import uuid

from pydantic import SecretStr
from sqlalchemy import delete, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import HandleBlock, User

# Its own purpose, so the code is of no use for anything else made with the key.
PURPOSE = "deleted-handle:v1:"
ENDS = text("(current_date + interval '12 months')::date")


def _code(handle: str, key: SecretStr) -> str:
    """Handles are kept in lower case, so one spelling has one code."""
    secret = key.get_secret_value().encode()
    return hmac.new(secret, f"{PURPOSE}{handle.lower()}".encode(), hashlib.sha256).hexdigest()


def _present(db: Session, code: str) -> None:
    """The policies show this transaction the one row with this code."""
    db.execute(select(func.set_config("app.handle_code", code, True)))


def is_blocked(db: Session, handle: str, key: SecretStr) -> bool:
    code = _code(handle, key)
    _present(db, code)
    live = select(HandleBlock.code).where(
        HandleBlock.code == code, HandleBlock.until > func.current_date()
    )
    return db.scalar(live) is not None


def remove_account(
    db: Session, user_id: uuid.UUID, key: SecretStr, *, only_unconfirmed: bool = False
) -> bool:
    """The one way an account is deleted (not committed). Foreign keys cascade
    to applications, stage events, reports, sessions, tokens and connected apps;
    board posts left up lose their poster (SET NULL)."""
    asked = select(User.handle, User.handle_shown).where(User.id == user_id)
    if only_unconfirmed:
        asked = asked.where(User.email_verified_at.is_(None))
    user = db.execute(asked.with_for_update()).one_or_none()
    if user is None:
        return False
    if user.handle_shown:
        code = _code(user.handle, key)
        _present(db, code)
        # One that has run out may still wait for the daily job.
        db.execute(
            delete(HandleBlock).where(
                HandleBlock.code == code, HandleBlock.until <= func.current_date()
            )
        )
        db.execute(insert(HandleBlock).values(code=code, until=ENDS).on_conflict_do_nothing())
    db.execute(delete(User).where(User.id == user_id))
    return True


def purge(db: Session) -> int:
    """Those that have ended. For the daily job's session."""
    ended = delete(HandleBlock).where(HandleBlock.until <= func.current_date())
    return db.execute(ended).rowcount  # type: ignore[attr-defined, no-any-return]
