"""Dira maps (Phase 3c): the current map, its snapshots and suggestions.

As private as check-ins: forced RLS, every query filters by the person too,
nothing is logged. Off unless DIRA_ENABLED is set (404 otherwise)."""

import secrets
import uuid
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.deps import AuthDep, UserDb
from app.models import Application, CareerMap, MapSnapshot, MapSuggestion
from app.routers.applications import one_at_a_time
from app.routers.dira import require_dira
from app.services import maps
from app.services.digest import eat_date

router = APIRouter(prefix="/api/dira/map", tags=["dira"], dependencies=[Depends(require_dira)])

# Roles offered for linking: the ones touched last, and those already linked.
ROLES_OFFERED = 100
MAX_PENDING = 50
MAX_ANSWERED = 100


class MapOut(BaseModel):
    nodes: list[dict[str, Any]]
    edges: list[dict[str, str]]
    version: int


class RoleOut(BaseModel):
    id: uuid.UUID
    role_title: str
    company_name: str


class SuggestionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    node: dict[str, Any]
    reason: str


class SnapshotOut(BaseModel):
    id: uuid.UUID
    taken_on: date
    nodes: int


class Overview(BaseModel):
    map: MapOut | None
    roles: list[RoleOut]
    suggestions: list[SuggestionOut]
    snapshots: list[SnapshotOut]
    max_snapshots: int
    max_nodes: int
    max_edges: int


class MapIn(maps.MapContents):
    # The version this was made from; 0 when there was no map yet.
    version: int = Field(ge=0, le=2**31 - 2)
    # Suggestions accepted in this edit: their nodes are among these ones.
    accepted: list[uuid.UUID] = Field(default_factory=list, max_length=MAX_PENDING)


class Contents(BaseModel):
    nodes: list[dict[str, Any]]
    edges: list[dict[str, str]]


def _current(db: Session, user_id: uuid.UUID) -> CareerMap | None:
    return db.scalar(select(CareerMap).where(CareerMap.user_id == user_id))


def _out(found: CareerMap) -> MapOut:
    return MapOut(nodes=found.nodes, edges=found.edges, version=found.version)


def _roles(db: Session, user_id: uuid.UUID, found: CareerMap | None) -> list[RoleOut]:
    columns = (Application.id, Application.role_title, Application.company_name)
    mine = select(*columns).where(Application.user_id == user_id)
    recent = mine.order_by(Application.updated_at.desc(), Application.id)
    rows = list(db.execute(recent.limit(ROLES_OFFERED)))
    linked = {
        uuid.UUID(a) for n in (found.nodes if found else []) for a in n.get("application_ids", [])
    } - {r.id for r in rows}
    if linked:
        rows += db.execute(mine.where(Application.id.in_(linked)))
    return [RoleOut(id=r.id, role_title=r.role_title, company_name=r.company_name) for r in rows]


@router.get("")
def overview(auth: AuthDep, db: UserDb) -> Overview:
    found = _current(db, auth.user_id)
    pending = db.scalars(
        select(MapSuggestion)
        .where(MapSuggestion.user_id == auth.user_id, MapSuggestion.status == "pending")
        .order_by(MapSuggestion.created_at, MapSuggestion.id)
        .limit(MAX_PENDING)
    )
    taken = db.execute(
        select(MapSnapshot.id, MapSnapshot.created_at, func.jsonb_array_length(MapSnapshot.nodes))
        .where(MapSnapshot.user_id == auth.user_id)
        .order_by(MapSnapshot.created_at.desc(), MapSnapshot.id)
        .limit(maps.MAX_SNAPSHOTS)
    )
    return Overview(
        map=_out(found) if found else None,
        roles=_roles(db, auth.user_id, found),
        suggestions=[SuggestionOut.model_validate(s) for s in pending],
        snapshots=[SnapshotOut(id=i, taken_on=eat_date(at), nodes=n) for i, at, n in taken],
        max_snapshots=maps.MAX_SNAPSHOTS,
        max_nodes=maps.MAX_NODES,
        max_edges=maps.MAX_EDGES,
    )


@router.get("/seed")
def seed(auth: AuthDep, db: UserDb) -> Contents:
    """A first draft from the latest check-in and their tags. Not saved."""
    return Contents(**maps.seed(db, auth.user_id).stored())


@router.put("")
def save(body: MapIn, auth: AuthDep, db: UserDb) -> MapOut:
    one_at_a_time(db, auth.user_id)
    found = _current(db, auth.user_id)
    if body.version != (found.version if found else 0):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="Your map was changed in another tab. Reload the page to see it first.",
        )
    maps.only_own_applications(db, auth.user_id, body)
    stored = maps.MapContents.stored(body)
    if found is None:
        # Not 1: a copy of a map deleted since must not match a new one's.
        found = CareerMap(user_id=auth.user_id, version=1 + secrets.randbelow(10**9), **stored)
        db.add(found)
    else:
        found.nodes, found.edges = stored["nodes"], stored["edges"]
        found.version += 1
    if body.accepted:
        db.execute(
            update(MapSuggestion)
            .where(
                MapSuggestion.user_id == auth.user_id,
                MapSuggestion.id.in_(body.accepted),
                MapSuggestion.status == "pending",
            )
            .values(status="accepted")
        )
    db.commit()
    return _out(found)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
def remove(auth: AuthDep, db: UserDb) -> Response:
    """The current map and what apps suggested for it, answered or not: the
    person has no other way to remove those words. Each snapshot is deleted by
    itself."""
    one_at_a_time(db, auth.user_id)
    db.execute(delete(MapSuggestion).where(MapSuggestion.user_id == auth.user_id))
    db.execute(delete(CareerMap).where(CareerMap.user_id == auth.user_id))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _not_found(what: str) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, detail=f"{what} not found.")


@router.get("/snapshots/{snapshot_id}")
def get_snapshot(snapshot_id: uuid.UUID, auth: AuthDep, db: UserDb) -> Contents:
    found = db.scalar(
        select(MapSnapshot).where(
            MapSnapshot.id == snapshot_id, MapSnapshot.user_id == auth.user_id
        )
    )
    if found is None:
        raise _not_found("Snapshot")
    return Contents(nodes=found.nodes, edges=found.edges)


@router.delete("/snapshots/{snapshot_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_snapshot(snapshot_id: uuid.UUID, auth: AuthDep, db: UserDb) -> Response:
    gone = db.execute(
        delete(MapSnapshot)
        .where(MapSnapshot.id == snapshot_id, MapSnapshot.user_id == auth.user_id)
        .returning(MapSnapshot.id)
    ).one_or_none()
    if gone is None:
        raise _not_found("Snapshot")
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/suggestions/{suggestion_id}/dismiss", status_code=status.HTTP_204_NO_CONTENT)
def dismiss(suggestion_id: uuid.UUID, auth: AuthDep, db: UserDb) -> Response:
    changed = db.execute(
        update(MapSuggestion)
        .where(
            MapSuggestion.id == suggestion_id,
            MapSuggestion.user_id == auth.user_id,
            MapSuggestion.status == "pending",
        )
        .values(status="dismissed")
        .returning(MapSuggestion.id)
    ).one_or_none()
    if changed is None:
        raise _not_found("Suggestion")
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _same(node: dict[str, Any]) -> tuple[str, str]:
    return node["kind"], node["label"].casefold()


def suggest(db: Session, user_id: uuid.UUID, proposed: list[tuple[dict[str, Any], str]]) -> None:
    """What the connector's suggest_map_nodes stores: (node, reason) pairs. It
    never touches the map. `db` is RLS-bound to user_id."""
    one_at_a_time(db, user_id)
    waiting = db.scalars(
        select(MapSuggestion.node).where(
            MapSuggestion.user_id == user_id, MapSuggestion.status == "pending"
        )
    ).all()
    seen = {_same(n) for n in waiting}
    new = []
    for node, reason in proposed:
        # Proposed already and still waiting: once is enough.
        if _same(node) not in seen:
            seen.add(_same(node))
            new.append(MapSuggestion(user_id=user_id, node=node, reason=reason))
    if len(waiting) + len(new) > MAX_PENDING:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"{MAX_PENDING} suggestions at most can wait. "
            "Ask the person to look at those in their map first.",
        )
    db.add_all(new)
    # Answered ones are kept for the person's download, but not for ever.
    old = (
        select(MapSuggestion.id)
        .where(MapSuggestion.user_id == user_id, MapSuggestion.status != "pending")
        .order_by(MapSuggestion.updated_at.desc(), MapSuggestion.id)
        .offset(MAX_ANSWERED)
    )
    db.execute(
        delete(MapSuggestion).where(MapSuggestion.user_id == user_id, MapSuggestion.id.in_(old))
    )
    db.commit()
