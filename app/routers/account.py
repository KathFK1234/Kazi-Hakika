"""Settings, export and permanent deletion of everything a user owns."""

import json
import logging
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from app.db import let_go
from app.deps import AuthDep, SettingsDep, SystemDb, UserDb, VerifiedDep, enforce
from app.models import (
    Application,
    BoardConfirmation,
    BoardEdit,
    BoardRole,
    CareerMap,
    Checkin,
    CompanyReport,
    Entry,
    MapSnapshot,
    MapSuggestion,
    Report,
    User,
    UserSession,
)
from app.services import oauth
from app.services.digest import MAX_ITEMS, today_eat, upcoming
from app.services.handle_blocks import is_blocked, remove_account
from app.services.handles import check_handle, is_placeholder
from app.services.ratelimit import Limit
from app.services.sessions import clear_session_cookie

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/account", tags=["account"])

EXPORT_PER_USER = Limit("export", 10, 3600)
DELETE_PER_USER = Limit("delete-account", 5, 3600)
HANDLE_PER_USER = Limit("choose-handle", 20, 3600)


class SettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reminder_opt_in: bool


class DeleteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirm_handle: str = Field(max_length=30)
    # Board posts otherwise stay up, shown as posted by "deleted-user".
    remove_posts: bool = False


class HandleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    handle: str = Field(max_length=64)

    _handle = field_validator("handle")(check_handle)


@router.put("/handle")
def choose_handle(
    body: HandleIn, request: Request, auth: VerifiedDep, db: SystemDb, settings: SettingsDep
) -> dict[str, str]:
    """Once, after the email is confirmed: a handle is public and others may
    know someone by it, so it doesn't change after that."""
    enforce(request, HANDLE_PER_USER, str(auth.user_id))
    user = db.get(User, auth.user_id)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Please sign in.")
    if not is_placeholder(user.handle):
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Your handle is already chosen.")
    # Only from the placeholder: of two choices sent at once, one wins.
    try:
        changed = db.scalar(
            update(User)
            .where(User.id == auth.user_id, User.handle == user.handle)
            .values(handle=body.handle)
            .returning(User.id)
        )
        # Asked after the handle is ours: an account being deleted at this
        # moment gives up the handle and blocks it in one step. Not asked for
        # someone who has a handle: their answer must not tell the two apart.
        blocked = changed is not None and is_blocked(db, body.handle, settings.secret_key)
        if blocked:
            db.rollback()
        else:
            db.commit()
    except IntegrityError:
        db.rollback()
        blocked = True
    if blocked:
        # The same words for both: a block would say that someone left.
        raise HTTPException(status.HTTP_409_CONFLICT, detail="That handle is taken.")
    if changed is None:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Your handle is already chosen.")
    return {"handle": body.handle}


@router.patch("/settings")
def update_settings(body: SettingsIn, auth: AuthDep, db: SystemDb) -> dict[str, bool]:
    user = db.get(User, auth.user_id)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Please sign in.")
    user.reminder_opt_in = body.reminder_opt_in
    db.commit()
    return {"reminder_opt_in": user.reminder_opt_in}


def build_export(system_db: SystemDb, user_db: UserDb, auth: AuthDep) -> dict[str, Any]:
    user = system_db.get(User, auth.user_id)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Please sign in.")
    sign_ins = system_db.execute(
        select(UserSession.created_at, UserSession.expires_at)
        .where(UserSession.user_id == auth.user_id)
        .order_by(UserSession.created_at)
    ).all()
    let_go(system_db, user)
    apps = user_db.scalars(
        select(Application)
        .where(Application.user_id == auth.user_id)
        .options(selectinload(Application.events))
        .order_by(Application.created_at)
    ).all()
    posts = user_db.scalars(
        select(BoardRole).where(BoardRole.posted_by == auth.user_id).order_by(BoardRole.created_at)
    ).all()
    reports = user_db.execute(
        select(Report.board_role_id, Report.reason, Report.note, Report.created_at)
        .where(Report.reported_by == auth.user_id)
        .order_by(Report.created_at)
    ).all()
    confirmations = user_db.scalars(
        select(BoardConfirmation)
        .where(BoardConfirmation.confirmed_by == auth.user_id)
        .order_by(BoardConfirmation.created_at)
    ).all()
    edits = user_db.execute(
        select(BoardEdit.board_role_id, BoardEdit.created_at)
        .where(BoardEdit.edited_by == auth.user_id)
        .order_by(BoardEdit.created_at)
    ).all()
    company_reports = user_db.scalars(
        select(CompanyReport)
        .where(CompanyReport.reported_by == auth.user_id)
        .order_by(CompanyReport.created_at)
    ).all()
    checkins = user_db.scalars(
        select(Checkin).where(Checkin.user_id == auth.user_id).order_by(Checkin.on_date)
    ).all()
    entries = user_db.scalars(
        select(Entry).where(Entry.user_id == auth.user_id).order_by(Entry.happened_on)
    ).all()
    career_map = user_db.scalar(select(CareerMap).where(CareerMap.user_id == auth.user_id))
    exported_map = {"nodes": career_map.nodes, "edges": career_map.edges} if career_map else None
    snapshots = user_db.scalars(
        select(MapSnapshot)
        .where(MapSnapshot.user_id == auth.user_id)
        .order_by(MapSnapshot.created_at)
    ).all()
    suggestions = user_db.scalars(
        select(MapSuggestion)
        .where(MapSuggestion.user_id == auth.user_id)
        .order_by(MapSuggestion.created_at)
    ).all()
    return {
        "format": "kazi-hakika-export/1",
        "exported_at": datetime.now(UTC).isoformat(),
        "account": {
            "email": user.email,
            "handle": user.handle,
            # Whether others have seen it, beside a role on the board.
            "handle_shown_on_board": user.handle_shown,
            "created_at": user.created_at.isoformat(),
            "email_verified_at": _iso(user.email_verified_at),
            "reminder_opt_in": user.reminder_opt_in,
            "checkin_interval_weeks": user.checkin_interval_weeks,
            "next_checkin_on": _iso(user.next_checkin_on),
            "weekly_target": user.weekly_target,
            # When we last emailed a morning digest or a check-in reminder.
            "last_digest_emailed_on": _iso(user.last_digest_on),
            "last_checkin_email_on": _iso(user.last_checkin_email_on),
            # From ADMIN_EMAILS: lets this account moderate the board.
            "is_admin": user.is_admin,
        },
        # When each current sign-in started and ends (no tokens).
        "sign_ins": [
            {"created_at": row.created_at.isoformat(), "expires_at": row.expires_at.isoformat()}
            for row in sign_ins
        ],
        # AI apps allowed in (no codes or tokens).
        "connected_apps": [
            {
                "name": c.client_name,
                "returns_to": c.redirect_hosts,
                "permissions": c.scopes,
                "connected_at": c.created_at.isoformat(),
                "last_used_at": _iso(c.last_used_at),
                "expires_at": c.expires_at.isoformat(),
            }
            for c in oauth.connections(user_db, auth.user_id)
        ],
        "applications": [
            {
                "id": str(a.id),
                "role_title": a.role_title,
                "company_name": a.company_name,
                "job_url": a.job_url,
                "source": a.source,
                "stage": a.stage,
                "deadline": _iso(a.deadline),
                "applied_on": _iso(a.applied_on),
                "salary_note": a.salary_note,
                "notes": a.notes,
                "tags": list(a.tags),
                "created_at": a.created_at.isoformat(),
                "updated_at": a.updated_at.isoformat(),
                "stage_history": [
                    {"from": e.from_stage, "to": e.to_stage, "at": e.at.isoformat()}
                    for e in a.events
                ],
            }
            for a in apps
        ],
        "board_posts": [
            {
                "id": str(p.id),
                "title": p.title,
                "company_name": p.company_name,
                "job_url": p.job_url,
                "location": p.location,
                "remote": p.remote,
                "deadline": _iso(p.deadline),
                "status": p.label,
                "confirmed_reason": p.confirmed_reason,
                "withdrawn_at": _iso(p.withdrawn_at),
                "checks": p.checks,
                "created_at": p.created_at.isoformat(),
            }
            for p in posts
        ],
        "checkins": [
            {
                "on_date": c.on_date.isoformat(),
                "ideal_role": c.ideal_role,
                "excited": c.excited,
                "energised": c.energised,
                "drained": c.drained,
                "changed": c.changed,
                "confidence": {
                    "planning": c.confidence_planning,
                    "control": c.confidence_control,
                    "curiosity": c.confidence_curiosity,
                    "action": c.confidence_action,
                },
                "roles_shown": c.roles_shown,
            }
            for c in checkins
        ],
        "entries": [
            {
                "kind": e.kind,
                "text": e.text,
                "happened_on": e.happened_on.isoformat(),
                "application_id": str(e.application_id) if e.application_id else None,
                "done_at": _iso(e.done_at),
            }
            for e in entries
        ],
        "map": exported_map,
        "map_snapshots": [
            {
                "taken_at": s.created_at.isoformat(),
                "checkin_id": str(s.checkin_id) if s.checkin_id else None,
                "nodes": s.nodes,
                "edges": s.edges,
            }
            for s in snapshots
        ],
        "map_suggestions": [
            {
                "node": s.node,
                "reason": s.reason,
                "status": s.status,
                "created_at": s.created_at.isoformat(),
            }
            for s in suggestions
        ],
        "reports": [
            {
                "board_role_id": str(r.board_role_id),
                "reason": r.reason,
                "note": r.note,
                "created_at": r.created_at.isoformat(),
            }
            for r in reports
        ],
        "board_confirmations": [
            {
                "board_role_id": str(c.board_role_id),
                "reason": c.reason,
                "at": c.created_at.isoformat(),
            }
            for c in confirmations
        ],
        # As a moderator: which roles on the board they edited, and when.
        "board_edits": [
            {"board_role_id": str(e.board_role_id), "at": e.created_at.isoformat()} for e in edits
        ],
        "company_reports": [
            {
                "company_name": c.company_name,
                "reason": c.reason,
                "note": c.note,
                "created_at": c.created_at.isoformat(),
            }
            for c in company_reports
        ],
    }


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


@router.get("/export")
def export(request: Request, auth: AuthDep, db: SystemDb, user_db: UserDb) -> Response:
    enforce(request, EXPORT_PER_USER, str(auth.user_id))
    data = build_export(db, user_db, auth)
    day = datetime.now(UTC).strftime("%Y-%m-%d")
    return Response(
        content=json.dumps(data, ensure_ascii=False, indent=2),
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="kazi-hakika-export-{day}.json"',
            "Cache-Control": "no-store",
        },
    )


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
def delete_account(
    body: DeleteIn,
    request: Request,
    response: Response,
    auth: AuthDep,
    db: SystemDb,
    user_db: UserDb,
    settings: SettingsDep,
) -> Response:
    enforce(request, DELETE_PER_USER, str(auth.user_id))
    user = db.get(User, auth.user_id)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Please sign in.")
    if body.confirm_handle.strip().lower() != user.handle:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail="Type your handle exactly to confirm."
        )
    let_go(db)  # one connection at a time: user_db may go first
    if body.remove_posts:
        user_db.execute(delete(BoardRole).where(BoardRole.posted_by == auth.user_id))
        user_db.commit()
    remove_account(db, auth.user_id, settings.secret_key)
    db.commit()
    log.info("account deleted")
    clear_session_cookie(response, settings)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get("/digest-preview")
def digest_preview(auth: AuthDep, db: SystemDb, user_db: UserDb) -> dict[str, Any]:
    """What tomorrow morning's reminder would list if it ran now."""
    user = db.get(User, auth.user_id)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Please sign in.")
    let_go(db, user)
    today = today_eat()
    items = upcoming(user_db, auth.user_id, today)
    reasons = []
    if not user.reminder_opt_in:
        reasons.append("Reminders are turned off in Settings.")
    if user.email_verified_at is None:
        reasons.append("Confirm your email address to get reminders.")
    if not items:
        reasons.append("Nothing is due in the next 3 days.")
    return {
        "will_send": not reasons,
        "reasons": reasons,
        "items": [
            {
                "role_title": i.role_title,
                "company_name": i.company_name,
                "stage": i.stage,
                "deadline": i.deadline.isoformat(),
            }
            for i in items[:MAX_ITEMS]
        ],
        # Due too, but past what one email lists.
        "more": len(items) > MAX_ITEMS,
    }
