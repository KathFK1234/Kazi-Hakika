"""How much the site is used: one number per day and kind (SPEC 4.4).

Totals only. No user, address, device or time of day is kept, so nobody can be
picked out, and nothing about Dira is counted at all (as /privacy promises).
Counting never gets in the way: if it fails, what was being counted still worked.
"""

import logging
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.errors import describe_db_error
from app.models import DailyCount
from app.services.digest import today_eat

log = logging.getLogger(__name__)

SIGN_UP = "sign_up"
APPLICATION_ADDED = "application_added"
BOARD_POST = "board_post"
CHECK = "check"
KEEP_DAYS = 400


def tool(name: str) -> str:
    return f"tool:{name}"


def count(enabled: bool, sessions: sessionmaker[Session], name: str) -> None:
    """In a short transaction of its own: call it once the work is committed
    and the caller's transaction has ended (commit or rollback). A request
    still holding its connection here needs two, and enough of them at once
    use up the pool and wait on each other until it times out.

    `enabled` is DAILY_COUNTS_ENABLED: off (the default), nothing is written.
    """
    if not enabled:
        return
    day = today_eat()
    # Not now(): the row's times would say when somebody last did something.
    midnight = datetime.combine(day, time.min, UTC)
    try:
        with sessions() as db, db.begin():
            db.execute(
                insert(DailyCount)
                .values(day=day, name=name, count=1, created_at=midnight, updated_at=midnight)
                .on_conflict_do_update(
                    index_elements=["day", "name"],
                    set_={"count": DailyCount.count + 1, "updated_at": midnight},
                )
            )
    except SQLAlchemyError as exc:
        log.error("daily count failed: %s", describe_db_error(exc))


def recent(db: Session, days: int) -> list[tuple[date, str, int]]:
    rows = db.execute(
        select(DailyCount.day, DailyCount.name, DailyCount.count)
        .where(DailyCount.day > today_eat() - timedelta(days=days))
        .order_by(DailyCount.day.desc(), DailyCount.name)
    )
    return [(day, name, n) for day, name, n in rows]


def purge(db: Session, today: date) -> int:
    """The daily job's tidy-up; caller commits."""
    old = delete(DailyCount).where(DailyCount.day < today - timedelta(days=KEEP_DAYS))
    return int(db.execute(old).rowcount)  # type: ignore[attr-defined]
