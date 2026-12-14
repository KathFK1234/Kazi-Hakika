"""Engine, sessions and the per-transaction RLS identity (app.user_id)."""

import time
import uuid
from functools import lru_cache
from typing import Any

import psycopg
from fastapi import Request
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, SessionTransaction, sessionmaker

from app.config import Settings, get_settings

RLS_USER_KEY = "rls_user_id"
RLS_JOB_KEY = "rls_job"
RLS_PRESENTED_KEY = "rls_presented_hash"


WAKE_PAUSE_SECONDS = 2.0


def make_engine(settings: Settings) -> Engine:
    engine = create_engine(
        settings.database_url,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_pool_size,
        pool_pre_ping=True,
        pool_recycle=1800,
        # Error messages must not carry emails, notes or tokens into logs.
        hide_parameters=True,
        connect_args={
            "options": (
                f"-c statement_timeout={settings.db_statement_timeout_ms} "
                "-c idle_in_transaction_session_timeout="
                f"{settings.db_idle_in_transaction_timeout_ms}"
            ),
            "connect_timeout": 5,
        },
    )
    wake_seconds = settings.db_wake_seconds

    @event.listens_for(engine, "do_connect")
    def _patient_connect(dialect: Any, _record: Any, cargs: Any, cparams: Any) -> Any:
        """Postgres asleep on Railway refuses connections while it wakes:
        try again for a while instead of failing the request."""
        deadline = time.monotonic() + wake_seconds
        while True:
            try:
                return dialect.connect(*cargs, **cparams)
            except psycopg.OperationalError:
                if time.monotonic() + WAKE_PAUSE_SECONDS > deadline:
                    raise
                time.sleep(WAKE_PAUSE_SECONDS)

    return engine


@lru_cache
def _default_sessionmaker() -> sessionmaker[Session]:
    return sessionmaker(bind=make_engine(get_settings()), expire_on_commit=False)


def get_sessionmaker(request: Request) -> sessionmaker[Session]:
    factory: sessionmaker[Session] | None = getattr(request.app.state, "sessionmaker", None)
    return factory or _default_sessionmaker()


@event.listens_for(Session, "after_begin")
def _set_rls_user(session: Session, transaction: SessionTransaction, connection: Any) -> None:
    """Every transaction starts by declaring whose rows it may see.

    `is_local=true` scopes the setting to the transaction, so a pooled
    connection never carries one user's identity into another request.
    An empty value matches no rows under the RLS policies.
    """
    user_id = session.info.get(RLS_USER_KEY)
    connection.execute(
        text(
            "SELECT set_config('app.user_id', :uid, true), set_config('app.job', :job, true), "
            "set_config('app.token_hash', :tok, true)"
        ),
        {
            "uid": str(user_id) if user_id else "",
            "job": session.info.get(RLS_JOB_KEY, ""),
            "tok": session.info.get(RLS_PRESENTED_KEY, ""),
        },
    )


def let_go(session: Session, *keep: object) -> None:
    """End `session`'s transaction, giving its connection back, while the
    objects in `keep` stay readable (detached with what they loaded).

    A request that reads through one session and then uses another would
    otherwise hold two connections at once; enough such requests together use
    up the pool and wait on each other until it times out.
    """
    for obj in keep:
        session.expunge(obj)
    session.rollback()


def set_session_user(session: Session, user_id: uuid.UUID | None) -> None:
    """Bind a session to a user. Takes effect from the next transaction.

    In requests, app.deps.get_user_db is the one place this is called; the
    daily job calls it per user.
    """
    if session.in_transaction():
        raise RuntimeError("Set the RLS user before the session starts a transaction")
    session.info[RLS_USER_KEY] = user_id


def set_session_job(session: Session) -> None:
    """Mark a session as the daily job's board maintenance (re-checks, archive,
    purge): the board policies let it change any post's status. Only
    app.jobs.daily calls this; requests never do."""
    if session.in_transaction():
        raise RuntimeError("Set the job identity before the session starts a transaction")
    session.info[RLS_JOB_KEY] = "daily"


def set_session_token(session: Session, token_hash: str) -> None:
    """Let a session read the one OAuth code or token with this hash, whose
    owner isn't known yet. Only app.services.oauth calls this."""
    if session.in_transaction():
        raise RuntimeError("Set the presented token before the session starts a transaction")
    session.info[RLS_PRESENTED_KEY] = token_hash
