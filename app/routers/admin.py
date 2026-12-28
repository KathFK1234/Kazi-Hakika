"""Moderation for admins: the review queue, reports, hide/restore and the NEA list.

Every endpoint needs an admin (ADMIN_EMAILS, confirmed email) and runs in a
session bound to that admin, so the board policies check kh_is_admin() too.
Non-admins get 404, as if the page didn't exist.
"""

import csv
import io
import logging
import threading
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import ColumnElement, delete, func, insert, select, text
from sqlalchemy.orm import Session

from app.deps import AdminDep, UserDb
from app.models import VISIBLE_STATUSES, BoardRole, Invite, NeaAgency, Report, User
from app.routers.board import BoardRoleOut, role_out
from app.services import invites, metrics
from app.services.checking import is_licensed
from app.services.verify import name_key, verdict

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/admin", tags=["admin"])

QUEUE_LIMIT = 100
NEA_MAX_ROWS = 5000
NEA_MAX_PARTS = 200
NEA_CHUNK_MAX = 60_000  # characters per upload; the page splits bigger files


class ReportOut(BaseModel):
    reason: str
    note: str | None
    created_at: datetime


class AdminRoleOut(BoardRoleOut):
    report_count: int
    reports: list[ReportOut]
    approved: bool


class Queue(BaseModel):
    pending: list[AdminRoleOut]
    hidden: list[AdminRoleOut]
    flagged: list[AdminRoleOut]


class NeaUpload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    csv: str = Field(min_length=1, max_length=NEA_CHUNK_MAX)
    # A file bigger than one request comes in parts, in order. The list changes
    # only when the last one is in, all at once.
    upload: str = Field(default="one", min_length=1, max_length=64)
    part: int = Field(default=0, ge=0, lt=NEA_MAX_PARTS)
    parts: int = Field(default=1, ge=1, le=NEA_MAX_PARTS)


class NeaStatus(BaseModel):
    total: int
    synced_at: datetime | None


def _reports_for(db: Session, role_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[ReportOut]]:
    """Every listed role's reports in one query."""
    grouped: dict[uuid.UUID, list[ReportOut]] = defaultdict(list)
    if role_ids:
        rows = db.execute(
            select(Report.board_role_id, Report.reason, Report.note, Report.created_at)
            .where(Report.board_role_id.in_(role_ids))
            .order_by(Report.created_at)
        ).all()
        for r in rows:
            grouped[r.board_role_id].append(
                ReportOut(reason=r.reason, note=r.note, created_at=r.created_at)
            )
    return grouped


def _admin_out(
    role: BoardRole, handle: str | None, admin: uuid.UUID, reports: list[ReportOut]
) -> AdminRoleOut:
    base = role_out(role, handle, admin).model_dump()
    return AdminRoleOut(
        **base,
        report_count=role.report_count,
        reports=reports,
        approved=role.approved_at is not None,
    )


def _roles(db: Session, admin: uuid.UUID, *where: ColumnElement[bool]) -> list[AdminRoleOut]:
    rows = db.execute(
        select(BoardRole, User.handle)
        .outerjoin(User, User.id == BoardRole.posted_by)
        .where(*where)
        .order_by(BoardRole.created_at)
        .limit(QUEUE_LIMIT)
    ).all()
    reports = _reports_for(db, [role.id for role, _ in rows])
    return [_admin_out(role, handle, admin, reports[role.id]) for role, handle in rows]


@router.get("/queue")
def queue(auth: AdminDep, db: UserDb) -> Queue:
    return Queue(
        pending=_roles(
            db,
            auth.user_id,
            BoardRole.approved_at.is_(None),
            BoardRole.status.in_(VISIBLE_STATUSES),
        ),
        hidden=_roles(db, auth.user_id, BoardRole.status == "hidden"),
        flagged=_roles(db, auth.user_id, BoardRole.status == "flagged"),
    )


def _role(db: Session, role_id: uuid.UUID) -> BoardRole:
    """To moderate: locked until the commit, so the daily job can't replace
    the checks between reading and labelling. The poster first, as when an
    account is deleted: a first approval also marks their handle as seen, and
    two orders could leave each waiting for the other."""
    poster = select(BoardRole.posted_by).where(BoardRole.id == role_id).scalar_subquery()
    db.execute(select(User.id).where(User.id == poster).with_for_update())
    role = db.get(BoardRole, role_id, with_for_update=True)
    if role is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Role not found.")
    return role


def _done(db: Session, role: BoardRole, admin: uuid.UUID) -> AdminRoleOut:
    db.commit()
    db.refresh(role)
    handle = db.scalar(select(User.handle).where(User.id == role.posted_by))
    return _admin_out(role, handle, admin, _reports_for(db, [role.id])[role.id])


@router.post("/board/{role_id}/approve")
def approve(role_id: uuid.UUID, auth: AdminDep, db: UserDb) -> AdminRoleOut:
    role = _role(db, role_id)
    if role.status not in VISIBLE_STATUSES:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="Only verified or unverified roles can be approved."
        )
    role.approved_at = role.approved_at or datetime.now(UTC)
    return _done(db, role, auth.user_id)


@router.post("/board/{role_id}/hide")
def hide(role_id: uuid.UUID, auth: AdminDep, db: UserDb) -> AdminRoleOut:
    role = _role(db, role_id)
    if role.status == "archived":
        raise HTTPException(status.HTTP_409_CONFLICT, detail="That role is already archived.")
    role.status = "hidden"
    return _done(db, role, auth.user_id)


@router.post("/board/{role_id}/restore")
def restore(role_id: uuid.UUID, auth: AdminDep, db: UserDb) -> AdminRoleOut:
    """Back on the board with the label its checks earned. Its reports are
    cleared (they've been reviewed). A flagged role stays flagged: the rules,
    not a moderator, decide that label."""
    role = _role(db, role_id)
    if role.status != "hidden":
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Only hidden roles can be restored.")
    db.execute(delete(Report).where(Report.board_role_id == role.id))
    role.status = verdict(c.get("result", "") for c in role.checks)
    if role.status != "flagged":
        role.approved_at = role.approved_at or datetime.now(UTC)
    return _done(db, role, auth.user_id)


def parse_nea_csv(content: str) -> list[tuple[str, str]]:
    """(name, licence status) rows. Needs a header with a name column
    ("name", "agency" or "agency name"); a status column is optional."""
    try:
        # newline=None: lines may end the Windows, Unix or old Mac way.
        table = list(csv.reader(io.StringIO(content.lstrip("﻿"), newline=None)))
    except csv.Error:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, detail="That file couldn't be read as a CSV."
        ) from None
    if not table:
        return []
    header = [h.strip().lower() for h in table[0]]
    name_col = next(
        (i for i, h in enumerate(header) if h in ("name", "agency", "agency name")), None
    )
    if name_col is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The first row must name the columns, with one called Name or Agency.",
        )
    status_col = next((i for i, h in enumerate(header) if "status" in h), None)
    rows = []
    for row in table[1:]:
        if len(row) <= name_col or not row[name_col].strip():
            continue
        status_value = (
            row[status_col].strip() if status_col is not None and len(row) > status_col else ""
        )
        kept = (status_value or "licensed")[:40]
        if is_licensed(kept) and not is_licensed(status_value):
            kept = "not licensed"  # the words that said so were cut off
        rows.append((row[name_col].strip()[:200], kept))
    return rows


@dataclass
class _Upload:
    """The parts of one file so far. Kept in memory (there is one process): a
    restart loses it, the next part is refused and the old list still stands."""

    name: str
    parts: int
    next_part: int = 0
    rows: dict[str, tuple[str, str]] = field(default_factory=dict)


# One per admin at most: a new upload takes the place of an unfinished one.
_uploads: dict[uuid.UUID, _Upload] = {}
_uploads_lock = threading.Lock()


def _add_part(admin: uuid.UUID, body: NeaUpload, rows: list[tuple[str, str]]) -> _Upload:
    with _uploads_lock:
        if body.part == 0:
            # Admins are few (ADMIN_EMAILS), but people stop being one.
            if len(_uploads) >= 20:
                _uploads.clear()
            _uploads[admin] = _Upload(body.upload, body.parts)
        now = _uploads.get(admin)
        if now is None or (now.name, now.parts, now.next_part) != (
            body.upload,
            body.parts,
            body.part,
        ):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail="That upload was interrupted. The list is unchanged: upload the file again.",
            )
        for name, licence in rows:
            if key := name_key(name):
                now.rows.setdefault(key, (name, licence))
        if len(now.rows) > NEA_MAX_ROWS:
            del _uploads[admin]
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"The list can hold up to {NEA_MAX_ROWS} agencies. It is unchanged.",
            )
        now.next_part += 1
        if now.next_part == now.parts:
            del _uploads[admin]
        return now


@router.post("/nea")
def upload_nea(body: NeaUpload, auth: AdminDep, db: UserDb) -> NeaStatus:
    upload = _add_part(auth.user_id, body, parse_nea_csv(body.csv))
    if upload.next_part < upload.parts:
        return nea_status(auth, db)
    if not upload.rows:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="That file lists no agencies. The list is unchanged.",
        )
    now = datetime.now(UTC)
    # One replacement at a time: two at once would each delete only what was
    # there before, and leave both lists.
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext('nea_agencies'))"))
    db.execute(delete(NeaAgency))
    db.execute(
        insert(NeaAgency),
        [
            {"name_key": key, "name": name, "licence_status": licence, "synced_at": now}
            for key, (name, licence) in upload.rows.items()
        ],
    )
    db.commit()
    log.info("NEA list upload: %d rows", len(upload.rows))
    return nea_status(auth, db)


class InviteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    uses: int = Field(default=1, ge=1, le=invites.MAX_INVITED)
    days: int = Field(default=30, ge=1, le=invites.MAX_DAYS)


class InviteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    max_uses: int
    used_count: int
    expires_at: datetime


class NewInvite(InviteOut):
    # Shown this once: only its hash is stored.
    code: str


class Invites(BaseModel):
    items: list[InviteOut]
    places_left: int
    max_places: int


@router.get("/invites")
def list_invites(auth: AdminDep, db: UserDb) -> Invites:
    rows = db.scalars(select(Invite).order_by(Invite.created_at.desc(), Invite.id).limit(200))
    return Invites(
        items=[InviteOut.model_validate(i) for i in rows],
        places_left=invites.places_left(db),
        max_places=invites.MAX_INVITED,
    )


@router.post("/invites", status_code=status.HTTP_201_CREATED)
def create_invite(body: InviteIn, auth: AdminDep, db: UserDb) -> NewInvite:
    invite, code = invites.create(db, body.uses, body.days)
    made = InviteOut.model_validate(invite).model_dump()
    db.commit()
    return NewInvite(**made, code=code)


@router.post("/invites/{invite_id}/revoke")
def revoke_invite(invite_id: uuid.UUID, auth: AdminDep, db: UserDb) -> InviteOut:
    """It stops working now; the accounts it let in stay."""
    invite = db.get(Invite, invite_id)
    if invite is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Invite not found.")
    invite.expires_at = min(invite.expires_at, datetime.now(UTC))
    db.commit()
    return InviteOut.model_validate(invite)


class CountOut(BaseModel):
    day: date
    name: str
    count: int


@router.get("/counts")
def daily_counts(auth: AdminDep, db: UserDb) -> list[CountOut]:
    """The last 30 days' totals. Nothing here is about anyone."""
    return [CountOut(day=d, name=n, count=c) for d, n, c in metrics.recent(db, 30)]


@router.get("/nea")
def nea_status(auth: AdminDep, db: UserDb) -> NeaStatus:
    total, synced_at = db.execute(
        select(func.count(), func.max(NeaAgency.synced_at)).select_from(NeaAgency)
    ).one()
    return NeaStatus(total=total, synced_at=synced_at)
