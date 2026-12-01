"""Dira maps: what a map may hold, the first draft, and snapshots (Phase 3c).

`db` is always RLS-bound to user_id; every query filters by it too."""

import json
import re
import uuid
from datetime import date
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.errors import UNSTORABLE
from app.models import Application, CareerMap, Checkin, MapSnapshot
from app.services.digest import eat_date

MAX_NODES = 120
MAX_EDGES = 200
MAX_BYTES = 32 * 1024
MAX_SNAPSHOTS = 24
MAX_LINKS = 20
LABEL_MAX = 80

NodeKind = Literal[
    "center", "skill", "interest", "value", "energiser", "drainer", "role_type", "other"
]
NodeId = Annotated[str, Field(pattern=r"^[A-Za-z0-9-]{1,36}$")]
# Finite, and not so long that many of them fill the map's 32 KB.
Position = Annotated[float, Field(ge=-10_000, le=10_000, allow_inf_nan=False)]


def one_line(value: object) -> object:
    """Stored as JSONB, which can't hold a NUL or half a surrogate pair."""
    if not isinstance(value, str):
        return value
    if any(c == "\x00" or "\ud800" <= c <= "\udfff" for c in value):
        raise ValueError(UNSTORABLE)
    return " ".join(value.split())


class Node(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: NodeId
    label: str = Field(min_length=1, max_length=LABEL_MAX)
    kind: NodeKind
    application_ids: list[uuid.UUID] = Field(default_factory=list, max_length=MAX_LINKS)
    x: Position | None = None
    y: Position | None = None

    _label = field_validator("label", mode="before")(one_line)

    @model_validator(mode="after")
    def _tidy(self) -> Node:
        if (self.x is None) != (self.y is None):
            raise ValueError("A position needs both x and y.")
        if self.x is not None and self.y is not None:
            self.x, self.y = round(self.x, 1), round(self.y, 1)
        self.application_ids = list(dict.fromkeys(self.application_ids))
        return self

    def stored(self) -> dict[str, Any]:
        """Without what isn't set: most nodes have no links and no position."""
        data = self.model_dump(mode="json", exclude_none=True)
        if not self.application_ids:
            del data["application_ids"]
        return data


class Edge(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_by_name=True, serialize_by_alias=True)

    source: NodeId = Field(alias="from")
    target: NodeId = Field(alias="to")


class MapContents(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nodes: list[Node] = Field(max_length=MAX_NODES)
    edges: list[Edge] = Field(default_factory=list, max_length=MAX_EDGES)

    @model_validator(mode="after")
    def _whole(self) -> MapContents:
        ids = {n.id for n in self.nodes}
        if len(ids) != len(self.nodes):
            raise ValueError("Two items in the map have the same id.")
        if sum(n.kind == "center" for n in self.nodes) > 1:
            raise ValueError("A map has one center.")
        seen: set[frozenset[str]] = set()
        for edge in self.edges:
            pair = frozenset((edge.source, edge.target))
            if len(pair) != 2 or not pair <= ids:
                raise ValueError("A link has to join two items in the map.")
            if pair in seen:
                raise ValueError("Two items are linked twice.")
            seen.add(pair)
        if len(json.dumps(self.stored(), ensure_ascii=False).encode()) > MAX_BYTES:
            raise ValueError("That map is too big (32 KB at most). Remove a few items or links.")
        return self

    def stored(self) -> dict[str, list[dict[str, Any]]]:
        return {
            "nodes": [n.stored() for n in self.nodes],
            "edges": [e.model_dump(by_alias=True) for e in self.edges],
        }


def only_own_applications(db: Session, user_id: uuid.UUID, contents: MapContents) -> None:
    """Links to roles that aren't (or are no longer) theirs are dropped."""
    linked = {a for n in contents.nodes for a in n.application_ids}
    if not linked:
        return
    own = set(
        db.scalars(
            select(Application.id).where(Application.user_id == user_id, Application.id.in_(linked))
        )
    )
    for node in contents.nodes:
        node.application_ids = [a for a in node.application_ids if a in own]


# --- the first draft ---------------------------------------------------------

SEED_PER_KIND = 8
SEED_TAGS = 20


def _short(value: str) -> str:
    """At most 80 characters, cut between words."""
    value = " ".join(value.split())
    if len(value) <= LABEL_MAX:
        return value
    cut = value[: LABEL_MAX - 1]
    return (cut.rsplit(" ", 1)[0] if " " in cut else cut).rstrip(" ,;:") + "…"


def _parts(text: str | None) -> list[str]:
    """What someone listed, one item a line or separated by commas or semicolons."""
    found = [_short(part.strip(" .-*•")) for part in re.split(r"[\n;,]+", text or "")]
    return list(dict.fromkeys(p for p in found if p))[:SEED_PER_KIND]


def seed(db: Session, user_id: uuid.UUID) -> MapContents:
    """A draft from the latest check-in and the tags on their roles. It isn't
    saved: the person edits it first."""
    latest = db.scalar(
        select(Checkin).where(Checkin.user_id == user_id).order_by(Checkin.on_date.desc()).limit(1)
    )
    center = Node(
        id="center", label=_short(latest.ideal_role) if latest else "My next role", kind="center"
    )
    nodes = [center]
    for kind, text in (
        ("energiser", latest.energised if latest else None),
        ("drainer", latest.drained if latest else None),
    ):
        nodes += [
            Node(id=f"{kind}-{i}", label=part, kind=kind) for i, part in enumerate(_parts(text), 1)
        ]
    by_tag: dict[str, list[uuid.UUID]] = {}
    for app_id, tags in db.execute(
        select(Application.id, Application.tags)
        .where(Application.user_id == user_id, func.cardinality(Application.tags) > 0)
        .order_by(Application.updated_at.desc(), Application.id)
    ):
        for tag in tags:
            by_tag.setdefault(tag, []).append(app_id)
    often = sorted(by_tag, key=lambda t: (-len(by_tag[t]), t))[:SEED_TAGS]
    nodes += [
        Node(id=f"tag-{i}", label=tag, kind="role_type", application_ids=by_tag[tag][:MAX_LINKS])
        for i, tag in enumerate(often, 1)
    ]
    edges = [Edge(source="center", target=n.id) for n in nodes[1:]]
    return MapContents(nodes=nodes, edges=edges)


# --- snapshots ---------------------------------------------------------------


def dropped_next(db: Session, user_id: uuid.UUID) -> date | None:
    """When the next snapshot would push the oldest one out: that one's day."""
    if db.scalar(select(CareerMap.id).where(CareerMap.user_id == user_id)) is None:
        return None
    taken = db.scalars(
        select(MapSnapshot.created_at)
        .where(MapSnapshot.user_id == user_id)
        .order_by(MapSnapshot.created_at)
    ).all()
    return eat_date(taken[0]) if len(taken) >= MAX_SNAPSHOTS else None


def take_snapshot(db: Session, user_id: uuid.UUID, checkin_id: uuid.UUID) -> None:
    """Copy the current map, if there is one, dropping the oldest past the cap
    (not committed). The caller holds the person's lock."""
    current = db.scalar(select(CareerMap).where(CareerMap.user_id == user_id))
    if current is None:
        return
    old = (
        select(MapSnapshot.id)
        .where(MapSnapshot.user_id == user_id)
        .order_by(MapSnapshot.created_at.desc(), MapSnapshot.id)
        .offset(MAX_SNAPSHOTS - 1)
    )
    db.execute(delete(MapSnapshot).where(MapSnapshot.user_id == user_id, MapSnapshot.id.in_(old)))
    db.add(
        MapSnapshot(
            user_id=user_id, checkin_id=checkin_id, nodes=current.nodes, edges=current.edges
        )
    )
