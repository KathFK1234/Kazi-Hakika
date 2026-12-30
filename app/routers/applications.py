"""The private tracker. Every query filters by the signed-in user, and the
session is RLS-bound to that user as well, so a missed filter still leaks nothing."""

import re
import uuid
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import Select, func, select, text
from sqlalchemy.orm import Session, selectinload

from app.db import get_sessionmaker
from app.deps import AuthDep, UserDb
from app.fields import Day, whole_link
from app.models import NOTES_MAX, TAG_PATTERN, TAGS_MAX, Application, StageEvent
from app.services import metrics
from app.services.digest import today_eat

router = APIRouter(prefix="/api/applications", tags=["applications"])

PAGE_SIZE = 50
MAX_APPLICATIONS_PER_USER = 2000
Stage = Literal["saved", "applied", "screening", "interview", "offer", "rejected", "withdrawn"]

MIN_DATE, MAX_DATE = date(2000, 1, 1), date(2100, 12, 31)
TAG_RE = re.compile(TAG_PATTERN)


def _clean_url(value: str | None) -> str | None:
    if value is None:
        return None
    value = whole_link(value)
    if not value:
        return None
    try:
        parts = urlsplit(value)
        web = parts.scheme in ("http", "https") and bool(parts.hostname)
    except ValueError:  # such as https://[
        web = False
    if not web:
        raise ValueError("Use a full link starting with https://")
    return value


def _check_date(value: date | None) -> date | None:
    if value is not None and not MIN_DATE <= value <= MAX_DATE:
        raise ValueError("Date is out of range.")
    return value


def _check_applied(value: date | None) -> date | None:
    """By the same today as the date filled in by default."""
    if value is not None and value > (today := _today()):
        raise ValueError(
            f"The date you applied can't be in the future: today is {today.isoformat()} in Kenya."
        )
    return value


def _strip(value: str | None) -> str | None:
    return value.strip() if isinstance(value, str) else value


def _clean_tags(value: list[str] | None) -> list[str] | None:
    """Lowercase, spaces to hyphens, no repeats; the database checks the rest too."""
    if value is None:
        return None
    tags: list[str] = []
    for raw in value:
        tag = "-".join(raw.strip().lower().split())
        if not tag:
            continue
        if not TAG_RE.fullmatch(tag):
            raise ValueError(
                "Tags use letters, numbers and hyphens, up to 30 characters, like ai-infra."
            )
        if tag not in tags:
            tags.append(tag)
    if len(tags) > TAGS_MAX:
        raise ValueError(f"Use at most {TAGS_MAX} tags.")
    return tags


class ApplicationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role_title: str = Field(min_length=1, max_length=200)
    company_name: str = Field(min_length=1, max_length=200)
    job_url: str | None = Field(default=None, max_length=2048)
    stage: Stage = "saved"
    deadline: Day | None = None
    applied_on: Day | None = None
    salary_note: str | None = Field(default=None, max_length=200)
    notes: str = Field(default="", max_length=NOTES_MAX)
    tags: list[str] = Field(default_factory=list, max_length=20)

    _strip_text = field_validator("role_title", "company_name", "salary_note", mode="before")(
        _strip
    )
    _url = field_validator("job_url")(_clean_url)
    _dates = field_validator("deadline", "applied_on")(_check_date)
    _applied = field_validator("applied_on")(_check_applied)
    _tags = field_validator("tags")(_clean_tags)

    @field_validator("role_title", "company_name")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not v:
            raise ValueError("Can't be blank.")
        return v


class ApplicationPatch(BaseModel):
    """Only the fields sent are changed; send null to clear an optional field."""

    model_config = ConfigDict(extra="forbid")

    role_title: str | None = Field(default=None, min_length=1, max_length=200)
    company_name: str | None = Field(default=None, min_length=1, max_length=200)
    job_url: str | None = Field(default=None, max_length=2048)
    stage: Stage | None = None
    deadline: Day | None = None
    applied_on: Day | None = None
    salary_note: str | None = Field(default=None, max_length=200)
    notes: str | None = Field(default=None, max_length=NOTES_MAX)
    tags: list[str] | None = Field(default=None, max_length=20)

    _strip_text = field_validator("role_title", "company_name", "salary_note", mode="before")(
        _strip
    )
    _url = field_validator("job_url")(_clean_url)
    _dates = field_validator("deadline", "applied_on")(_check_date)
    _applied = field_validator("applied_on")(_check_applied)
    _tags = field_validator("tags")(_clean_tags)


class StageEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    from_stage: str | None
    to_stage: str
    at: datetime


class ApplicationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    role_title: str
    company_name: str
    job_url: str | None
    source: str
    board_role_id: uuid.UUID | None
    stage: str
    deadline: date | None
    applied_on: date | None
    salary_note: str | None
    notes: str
    tags: list[str]
    created_at: datetime
    updated_at: datetime


class ApplicationDetail(ApplicationOut):
    events: list[StageEventOut]


class ApplicationPage(BaseModel):
    items: list[ApplicationOut]
    total: int
    next_offset: int | None


def _today() -> date:
    return today_eat()


def _record_stage(
    db: Session,
    app: Application,
    user_id: uuid.UUID,
    from_stage: str | None,
    *,
    fill_applied_on: bool = True,
) -> None:
    db.add(
        StageEvent(
            application_id=app.id,
            user_id=user_id,
            from_stage=from_stage,
            to_stage=app.stage,
            at=datetime.now(UTC),
        )
    )
    if fill_applied_on and app.stage == "applied" and app.applied_on is None:
        app.applied_on = _today()


def _owned(db: Session, user_id: uuid.UUID, app_id: uuid.UUID) -> Application:
    """To change or delete: locked until the commit, so changes that arrive
    together each see the one before (the stage history depends on it)."""
    app = db.scalar(
        select(Application)
        .where(Application.id == app_id, Application.user_id == user_id)
        .with_for_update()
    )
    if app is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Application not found.")
    return app


@router.get("")
def list_applications(
    auth: AuthDep,
    db: UserDb,
    stage: Annotated[list[Stage] | None, Query()] = None,
    due_within_days: Annotated[int | None, Query(ge=0, le=365)] = None,
    include_overdue: bool = False,
    sort: Literal["deadline", "updated"] = "deadline",
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
    limit: Annotated[int, Query(ge=1, le=PAGE_SIZE)] = PAGE_SIZE,
) -> ApplicationPage:
    return find_applications(
        db,
        auth.user_id,
        stage=stage,
        due_within_days=due_within_days,
        include_overdue=include_overdue,
        sort=sort,
        offset=offset,
        limit=limit,
    )


def find_applications(
    db: Session,
    user_id: uuid.UUID,
    *,
    stage: Sequence[str] | None = None,
    due_within_days: int | None = None,
    include_overdue: bool = False,
    sort: Literal["deadline", "updated"] = "deadline",
    offset: int = 0,
    limit: int = PAGE_SIZE,
) -> ApplicationPage:
    """Also what the connector's tools call. `db` is RLS-bound to user_id."""
    query: Select[Application] = select(Application).where(Application.user_id == user_id)
    if stage:
        query = query.where(Application.stage.in_(stage))
    if due_within_days is not None:
        today = _today()
        query = query.where(Application.deadline <= today + timedelta(days=due_within_days))
        if not include_overdue:
            query = query.where(Application.deadline >= today)

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    if sort == "deadline":
        query = query.order_by(
            Application.deadline.asc().nulls_last(), Application.created_at.desc()
        )
    else:
        query = query.order_by(Application.updated_at.desc())
    items = db.scalars(query.order_by(Application.id).offset(offset).limit(limit)).all()
    next_offset = offset + len(items) if offset + len(items) < total else None
    return ApplicationPage(
        items=[ApplicationOut.model_validate(a) for a in items],
        total=total,
        next_offset=next_offset,
    )


def one_at_a_time(db: Session, user_id: uuid.UUID) -> None:
    """Two adds at once would each count, and look for a copy, before the
    other is stored. Held until the commit."""
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": f"app:{user_id}"}
    )


def add_application(
    db: Session, user_id: uuid.UUID, fields: dict[str, Any], *, source: str = "own"
) -> Application:
    """Create an application and its first stage event (not committed).

    The one way applications are added: by hand, and saved from the board.
    """
    one_at_a_time(db, user_id)
    count = db.scalar(
        select(func.count()).select_from(Application).where(Application.user_id == user_id)
    )
    if (count or 0) >= MAX_APPLICATIONS_PER_USER:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"You can track up to {MAX_APPLICATIONS_PER_USER} applications. "
            "Delete some old ones to add more.",
        )
    app = Application(user_id=user_id, source=source, **fields)
    db.add(app)
    db.flush()
    _record_stage(db, app, user_id, None)
    return app


@router.post("", status_code=status.HTTP_201_CREATED)
def create_application(
    body: ApplicationIn, request: Request, auth: AuthDep, db: UserDb
) -> ApplicationDetail:
    app = add_application(db, auth.user_id, body.model_dump())
    db.commit()
    metrics.count(
        request.app.state.settings.daily_counts_enabled,
        get_sessionmaker(request),
        metrics.APPLICATION_ADDED,
    )
    return detail(db, auth.user_id, app.id)


@router.get("/{app_id}")
def get_application(app_id: uuid.UUID, auth: AuthDep, db: UserDb) -> ApplicationDetail:
    return detail(db, auth.user_id, app_id)


@router.patch("/{app_id}")
def update_application(
    app_id: uuid.UUID, body: ApplicationPatch, auth: AuthDep, db: UserDb
) -> ApplicationDetail:
    change_application(db, auth.user_id, app_id, body.model_dump(exclude_unset=True))
    db.commit()
    return detail(db, auth.user_id, app_id)


def change_application(
    db: Session, user_id: uuid.UUID, app_id: uuid.UUID, changes: dict[str, Any]
) -> None:
    """Apply validated changes and record a stage change (not committed).

    The one way applications change: by hand, by the connector and by the chat.
    """
    app = _owned(db, user_id, app_id)
    for required in ("role_title", "company_name", "stage", "notes", "tags"):
        if required in changes and changes[required] is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, detail=f"{required} can't be empty."
            )
    old_stage = app.stage
    for field, value in changes.items():
        setattr(app, field, value)
    if app.stage != old_stage:
        # Respect an applied_on the user set (or cleared) in this same request.
        _record_stage(db, app, user_id, old_stage, fill_applied_on="applied_on" not in changes)


@router.delete("/{app_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_application(app_id: uuid.UUID, auth: AuthDep, db: UserDb) -> Response:
    db.delete(_owned(db, auth.user_id, app_id))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def detail(db: Session, user_id: uuid.UUID, app_id: uuid.UUID) -> ApplicationDetail:
    app = db.scalar(
        select(Application)
        .where(Application.id == app_id, Application.user_id == user_id)
        .options(selectinload(Application.events))
        .execution_options(populate_existing=True)
    )
    if app is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Application not found.")
    return ApplicationDetail.model_validate(app)
