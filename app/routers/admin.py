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
from typing import Annotated

from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import ColumnElement, delete, func, insert, select, text
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.deps import AdminDep, FetcherDep, UserDb, get_limiter
from app.fields import Day
from app.models import (
    VISIBLE_STATUSES,
    BoardConfirmation,
    BoardEdit,
    BoardRole,
    CompanyReport,
    Invite,
    NeaAgency,
    Report,
    User,
)
from app.routers.board import (
    AdFields,
    BoardRoleOut,
    RoleFields,
    already_posted,
    refuse_duplicate,
    role_out,
)
from app.services import invites, metrics
from app.services.checking import Recheck, is_licensed, look_again
from app.services.digest import today_eat
from app.services.maps import one_line
from app.services.verify import (
    Ad,
    company_key,
    label_for,
    name_key,
    parse_link,
    recheck,
    still_stands,
)

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/admin", tags=["admin"])

QUEUE_LIMIT = 100
ON_BOARD = (BoardRole.approved_at.is_not(None), BoardRole.status.in_(VISIBLE_STATUSES))
NEA_MAX_ROWS = 5000
NEA_MAX_PARTS = 200
NEA_CHUNK_MAX = 60_000  # characters per upload; the page splits bigger files


class ReportOut(BaseModel):
    reason: str
    note: str | None
    created_at: datetime


class EditOut(BaseModel):
    # None once that moderator's account is gone.
    by: str | None
    at: datetime


class AdminRoleOut(BoardRoleOut):
    report_count: int
    reports: list[ReportOut]
    approved: bool
    edited: EditOut | None
    # The confirmation in force; None too when there is none.
    confirmed: EditOut | None


class RoleBefore(BaseModel):
    """The fields as the editor saw them: as stored, so nothing is tidied or refused."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(max_length=200)
    company_name: str = Field(max_length=200)
    job_url: str = Field(max_length=2048)
    location: str | None = Field(max_length=100)
    remote: bool
    deadline: Day | None


class RoleEditIn(RoleFields, AdFields):
    before: RoleBefore


class RoleEdited(BaseModel):
    role: AdminRoleOut
    message: str


class ConfirmIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=10, max_length=300)
    # What the moderator looked at. "flags" are the red flags they were asked
    # about by name, and said yes to; "warnings" the ones on their page.
    job_url: str = Field(max_length=2048)
    company_name: str = Field(max_length=200)
    flags: list[Annotated[str, Field(max_length=40)]] = Field(max_length=20)
    warnings: list[Annotated[str, Field(max_length=40)]] = Field(default=[], max_length=20)

    _reason = field_validator("reason", mode="before")(one_line)


class ReportedCompany(BaseModel):
    company_key: str
    company_name: str
    reports: list[ReportOut]
    # On the board now, under a name that compares the same.
    roles: list[AdminRoleOut]


class Queue(BaseModel):
    pending: list[AdminRoleOut]
    # Still on the board, with one or two reports.
    reported: list[AdminRoleOut]
    companies: list[ReportedCompany]
    hidden: list[AdminRoleOut]  # by three reports
    withdrawn: list[AdminRoleOut]  # by a moderator
    flagged: list[AdminRoleOut]


class CompanyDone(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company_key: str = Field(min_length=1, max_length=200)
    # The newest report the admin was shown: a later one stays.
    seen_until: datetime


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


def _edits_for(db: Session, role_ids: list[uuid.UUID]) -> dict[uuid.UUID, EditOut]:
    """The last edit of every listed role, in one query."""
    if not role_ids:
        return {}
    rows = db.execute(
        select(BoardEdit.board_role_id, User.handle, BoardEdit.created_at)
        .outerjoin(User, User.id == BoardEdit.edited_by)
        .where(BoardEdit.board_role_id.in_(role_ids))
        .ext(distinct_on(BoardEdit.board_role_id))
        .order_by(BoardEdit.board_role_id, BoardEdit.created_at.desc())
    ).all()
    return {r.board_role_id: EditOut(by=r.handle, at=r.created_at) for r in rows}


def _confirmations_for(db: Session, role_ids: list[uuid.UUID]) -> dict[uuid.UUID, EditOut]:
    """The last confirmation of every listed role, in one query."""
    if not role_ids:
        return {}
    rows = db.execute(
        select(BoardConfirmation.board_role_id, User.handle, BoardConfirmation.created_at)
        .outerjoin(User, User.id == BoardConfirmation.confirmed_by)
        .where(BoardConfirmation.board_role_id.in_(role_ids))
        .ext(distinct_on(BoardConfirmation.board_role_id))
        .order_by(BoardConfirmation.board_role_id, BoardConfirmation.created_at.desc())
    ).all()
    return {r.board_role_id: EditOut(by=r.handle, at=r.created_at) for r in rows}


def _admin_out(
    role: BoardRole,
    handle: str | None,
    admin: uuid.UUID,
    reports: list[ReportOut],
    edited: EditOut | None,
    confirmed: EditOut | None,
) -> AdminRoleOut:
    base = role_out(role, handle, admin).model_dump()
    return AdminRoleOut(
        **base,
        report_count=role.report_count,
        reports=reports,
        approved=role.approved_at is not None,
        edited=edited,
        confirmed=confirmed if role.confirmed_reason else None,
    )


def _roles(db: Session, admin: uuid.UUID, *where: ColumnElement[bool]) -> list[AdminRoleOut]:
    rows = db.execute(
        select(BoardRole, User.handle)
        .outerjoin(User, User.id == BoardRole.posted_by)
        .where(*where)
        .order_by(BoardRole.created_at)
        .limit(QUEUE_LIMIT)
    ).all()
    ids = [role.id for role, _ in rows]
    reports, edits = _reports_for(db, ids), _edits_for(db, ids)
    confirmed = _confirmations_for(db, ids)
    return [
        _admin_out(
            role, handle, admin, reports[role.id], edits.get(role.id), confirmed.get(role.id)
        )
        for role, handle in rows
    ]


def _companies(db: Session, admin: uuid.UUID) -> list[ReportedCompany]:
    keys = (
        select(CompanyReport.company_key)
        .group_by(CompanyReport.company_key)
        .order_by(func.min(CompanyReport.created_at), CompanyReport.company_key)
        .limit(QUEUE_LIMIT)
    )
    reports: dict[str, list[CompanyReport]] = {key: [] for key in db.scalars(keys)}
    if not reports:
        return []
    for report in db.scalars(
        select(CompanyReport)
        .where(CompanyReport.company_key.in_(reports))
        .order_by(CompanyReport.created_at, CompanyReport.id)
    ):
        reports[report.company_key].append(report)
    # Names are compared in Python, so every live one is read, without its role.
    live = db.execute(select(BoardRole.id, BoardRole.company_name).where(*ON_BOARD)).all()
    ids = [role_id for role_id, name in live if company_key(name) in reports]
    roles: dict[str, list[AdminRoleOut]] = defaultdict(list)
    for role in _roles(db, admin, BoardRole.id.in_(ids)) if ids else []:
        roles[company_key(role.company_name)].append(role)
    return [
        ReportedCompany(
            company_key=key,
            company_name=filed[-1].company_name,
            reports=[
                ReportOut(reason=r.reason, note=r.note, created_at=r.created_at) for r in filed
            ],
            roles=roles[key],
        )
        for key, filed in reports.items()
        if filed  # none left if another admin cleared them in between
    ]


@router.get("/queue")
def queue(auth: AdminDep, db: UserDb) -> Queue:
    return Queue(
        pending=_roles(
            db,
            auth.user_id,
            BoardRole.approved_at.is_(None),
            BoardRole.status.in_(VISIBLE_STATUSES),
        ),
        reported=_roles(db, auth.user_id, *ON_BOARD, BoardRole.report_count > 0),
        companies=_companies(db, auth.user_id),
        hidden=_roles(
            db, auth.user_id, BoardRole.status == "hidden", BoardRole.withdrawn_at.is_(None)
        ),
        withdrawn=_roles(
            db, auth.user_id, BoardRole.status == "hidden", BoardRole.withdrawn_at.is_not(None)
        ),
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
    reports, edits = _reports_for(db, [role.id]), _edits_for(db, [role.id])
    confirmed = _confirmations_for(db, [role.id]).get(role.id)
    return _admin_out(role, handle, admin, reports[role.id], edits.get(role.id), confirmed)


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
    """Withdraw a post, wherever it stands. Its poster sees that a moderator did."""
    role = _role(db, role_id)
    if role.status == "archived":
        raise HTTPException(status.HTTP_409_CONFLICT, detail="That role is already archived.")
    role.status = "hidden"
    role.withdrawn_at = role.withdrawn_at or datetime.now(UTC)
    return _done(db, role, auth.user_id)


@router.post("/board/{role_id}/restore")
def restore(role_id: uuid.UUID, auth: AdminDep, db: UserDb) -> AdminRoleOut:
    """Back on the board with the label its checks earned. Its reports are
    cleared (they've been reviewed). A flagged role stays flagged unless a
    moderator confirmed it: the rules decide that label."""
    role = _role(db, role_id)
    if role.status != "hidden":
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Only hidden roles can be restored.")
    db.execute(delete(Report).where(Report.board_role_id == role.id))
    role.withdrawn_at = None
    role.status = label_for(role.checks, role.checks, role.confirmed_reason is not None)
    if role.status != "flagged":
        role.approved_at = role.approved_at or datetime.now(UTC)
    return _done(db, role, auth.user_id)


@router.post("/board/{role_id}/confirm")
def confirm(role_id: uuid.UUID, body: ConfirmIn, auth: AdminDep, db: UserDb) -> AdminRoleOut:
    """A moderator has looked at a role the checks didn't pass, and says why it
    is real. The checks and the stored status stay as they are; it is shown as
    verified (BoardRole.label) while this stands. A flagged one goes on the
    board too, but as unverified, with what was found."""
    role = _role(db, role_id)
    if role.status in ("hidden", "archived"):
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="Only a role that isn't hidden can be confirmed."
        )
    if role.status == "verified":
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Every check passed already.")
    found = {r: {c["id"] for c in role.checks if c.get("result") == r} for r in ("flag", "warn")}
    seen = (body.job_url, body.company_name, set(body.flags), set(body.warnings))
    if seen != (role.job_url, role.company_name, found["flag"], found["warn"]):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="This role changed after you opened it. Look at it again.",
        )
    role.status = "unverified"
    role.approved_at = role.approved_at or datetime.now(UTC)
    role.confirmed_reason = body.reason
    db.add(BoardConfirmation(board_role_id=role.id, confirmed_by=auth.user_id, reason=body.reason))
    return _done(db, role, auth.user_id)


@router.delete("/board/{role_id}/confirm")
def take_back_confirmation(role_id: uuid.UUID, auth: AdminDep, db: UserDb) -> AdminRoleOut:
    """The label is the checks' alone again: a flagged role leaves the board."""
    role = _role(db, role_id)
    if role.confirmed_reason is not None:
        role.confirmed_reason = None
        label = label_for(role.checks, role.checks, confirmed=False)
        if role.status in VISIBLE_STATUSES and label == "flagged":
            role.status, role.approved_at = label, None
    return _done(db, role, auth.user_id)


def _refuse_stale(role: BoardRole, before: RoleBefore) -> None:
    """Nobody overwrites what they haven't seen."""
    if role.status == "archived":
        raise HTTPException(status.HTTP_409_CONFLICT, detail="That role is already archived.")
    if any(getattr(role, name) != value for name, value in before):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="Someone changed this role after you opened it. Nothing of yours was saved.",
        )


@router.patch("/board/{role_id}")
def edit(
    role_id: uuid.UUID,
    body: RoleEditIn,
    request: Request,
    auth: AdminDep,
    db: UserDb,
    fetcher: FetcherDep,
) -> RoleEdited:
    """Correct what a role says. The label is never set here: it follows from
    the checks: those that depend on the link or the company are redone, and
    those on the ad's text if it is given (used once, never stored)."""
    role = db.get(BoardRole, role_id)
    if role is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Role not found.")
    _refuse_stale(role, body.before)
    new = {name: getattr(body, name) for name in RoleBefore.model_fields}
    if new == body.before.model_dump() and not body.ad_text.strip():
        return RoleEdited(role=_done(db, role, auth.user_id), message="Nothing was changed.")
    moved = body.job_url != body.before.job_url
    if moved:
        refuse_duplicate(db, body.job_url)
    was = Ad(body.before.job_url, "", body.before.company_name, None)
    now = Ad(body.job_url, body.ad_text.strip(), body.company_name, body.agency_name)
    again: Recheck | None = None
    if moved or was.company != now.company or now.text:
        # Up to ten seconds, so before the row is locked.
        again = look_again(db, fetcher, get_limiter(request), f"user:{auth.user_id}", was, now)
    db.rollback()
    role = _role(db, role_id)
    _refuse_stale(role, body.before)
    label, confirmed = role.label, role.confirmed_reason is not None
    for name, value in new.items():
        setattr(role, name, value)
    if again is not None:
        link = parse_link(body.job_url)
        if link is None:  # the model already refused these; kept for the type checker
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Check the link.")
        role.company_domain = link.domain
        fresh = recheck(role.checks, was, now, again.facts, today_eat(), again.keys)
        same = not moved and was.company == now.company
        earned = label_for(role.checks, fresh, same and role.confirmed_reason is not None)
        if not still_stands(role.checks, fresh):  # also while the role is hidden
            role.confirmed_reason = None
        role.checks = fresh
        if moved:
            role.checked_at = datetime.now(UTC)
        if role.status != "hidden":  # Restore gives a hidden one its label
            role.status = earned
    db.add(BoardEdit(board_role_id=role.id, edited_by=auth.user_id))
    try:
        saved = _done(db, role, auth.user_id)
    except IntegrityError:
        db.rollback()
        raise already_posted() from None
    return RoleEdited(role=saved, message=_edit_message(saved, label, confirmed, again))


def _edit_message(role: AdminRoleOut, label: str, confirmed: bool, again: Recheck | None) -> str:
    if again is None:
        return "Saved."
    said = "Saved, and the checks that depend on what you changed ran again."
    if again.paused:
        said += " The new link couldn't be looked up just now: the daily check opens it again."
    if confirmed and role.confirmed_by_moderator is None:
        said += " The moderator's confirmation ended with this."
    if role.status == label:
        return said
    if role.status == "flagged":
        return f"{said} The checks flagged it as a likely scam, so it's off the board."
    where = "" if role.approved else " It waits for approval on the Moderation page."
    return f"{said} Its label is now {role.status.capitalize()}.{where}"


@router.post("/companies/done", status_code=status.HTTP_204_NO_CONTENT)
def company_done(body: CompanyDone, auth: AdminDep, db: UserDb) -> Response:
    """Its reports have been dealt with. Its roles stay as they are."""
    db.execute(
        delete(CompanyReport).where(
            CompanyReport.company_key == body.company_key,
            CompanyReport.created_at <= body.seen_until,
        )
    )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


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
