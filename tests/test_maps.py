"""Dira maps (3c): caps, saving, seed, snapshots, suggestions, privacy."""

import contextlib
import json
import logging
import threading
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.mcp import tools
from app.mcp.tools import TOOLS
from app.routers import maps as maps_router
from app.services import maps
from app.services.email import EmailMessage
from app.services.ratelimit import Limit
from tests.factories import make_application, make_user
from tests.helpers import signed_in
from tests.oauth_helpers import ALL_SCOPES, Flow
from tests.test_mcp import Caller, _uid
from tests.test_mcp_dira import _start

SENTINEL = "zq-map-sentinel-3391"


@pytest.fixture
def me(
    settings: Settings, app_sessions: sessionmaker[Session], outbox: list[EmailMessage]
) -> Iterator[TestClient]:
    with _start(settings, app_sessions, outbox, dira_on=True) as client:
        yield signed_in(client, outbox, "wanjiru")


def _node(id_: str, label: str = "Something", kind: str = "skill", **rest: Any) -> dict[str, Any]:
    return {"id": id_, "label": label, "kind": kind, **rest}


def _save(me: TestClient, nodes: list[Any], edges: list[Any] | None = None, **rest: Any) -> Any:
    body = {"nodes": nodes, "edges": edges or [], "version": 0, **rest}
    return me.put("/api/dira/map", json=body)


def _checkin(me: TestClient, owner: Engine, **fields: Any) -> None:
    """One more check-in, as if the ones before were on earlier days."""
    with owner.begin() as c:
        # In two steps, so that no two are on one day in between.
        for days in (-1000, 999):
            c.execute(text("UPDATE checkins SET on_date = on_date + :d"), {"d": days})
        c.execute(text("UPDATE map_snapshots SET created_at = created_at - interval '1 day'"))
    r = me.post("/api/dira/checkins", json={"ideal_role": "Platform engineer", **fields})
    assert r.status_code == 201, r.text


def _map(me: TestClient) -> Any:
    return me.get("/api/dira/map").json()


# --- saving -----------------------------------------------------------------


def test_off_unless_dira_is_on(client: TestClient, outbox: list[EmailMessage]) -> None:
    off = signed_in(client, outbox, "wanjiru")
    for path in ("", "/seed", f"/snapshots/{uuid.uuid4()}"):
        assert off.get(f"/api/dira/map{path}").status_code == 404
    assert _save(off, []).status_code == 404


def test_signed_out_people_get_nothing(me: TestClient) -> None:
    del me.headers["X-CSRF-Token"]
    assert _save(me, [_node("a")]).status_code == 403
    me.cookies.clear()
    assert me.get("/api/dira/map").status_code == 401


def test_save_read_and_change(me: TestClient) -> None:
    assert _map(me)["map"] is None
    nodes = [_node("c", "Platform engineer", "center"), _node("a", "  Go \n lang ", x=1.234, y=-2)]
    r = _save(me, nodes, [{"from": "c", "to": "a"}])
    assert r.status_code == 200, r.text
    first = r.json()["version"]
    assert first > 0
    got = _map(me)["map"]
    assert got["nodes"] == [
        _node("c", "Platform engineer", "center"),
        _node("a", "Go lang", x=1.2, y=-2.0),
    ]
    assert got["edges"] == [{"from": "c", "to": "a"}]
    again = _save(me, [_node("c", "Staff engineer", "center")], version=first)
    assert again.json()["version"] == first + 1
    assert len(_map(me)["map"]["nodes"]) == 1


def test_121_nodes_are_refused_and_120_are_not(me: TestClient, owner_engine: Engine) -> None:
    assert _save(me, [_node(f"n{i}") for i in range(121)]).status_code == 422
    assert _map(me)["map"] is None
    assert _save(me, [_node(f"n{i}") for i in range(120)]).status_code == 200
    # The database refuses it too.
    with pytest.raises(Exception, match="ck_maps_contents_valid"), owner_engine.begin() as c:
        many = json.dumps([_node(f"n{i}") for i in range(121)])
        c.execute(text("UPDATE maps SET nodes = CAST(:n AS jsonb)"), {"n": many})


def test_201_edges_and_32_kb_are_refused(me: TestClient) -> None:
    nodes = [_node(f"n{i}") for i in range(30)]
    pairs = [{"from": f"n{i}", "to": f"n{j}"} for i in range(30) for j in range(i)]
    assert _save(me, nodes, pairs[:201]).status_code == 422
    big = [
        _node(f"n{i}", "Ж" * 80, application_ids=[str(uuid.uuid4()) for _ in range(2)])
        for i in range(120)
    ]
    r = _save(me, big)
    assert r.status_code == 422 and "32 KB" in r.text
    assert _save(me, nodes, pairs[:200]).status_code == 200


@pytest.mark.parametrize(
    ("nodes", "edges"),
    [
        ([_node("a"), _node("a")], []),
        ([_node("a", kind="center"), _node("b", kind="center")], []),
        ([_node("a", kind="mood")], []),
        ([_node("a", label="  ")], []),
        ([_node("a", label="x" * 81)], []),
        ([_node("a b")], []),
        ([_node("a\n")], []),
        ([_node("")], []),
        ([_node("x" * 37)], []),
        ([_node("a", x=1)], []),
        ([_node("a", x=1e9, y=0)], []),
        ([_node("a", x="NaN", y=0)], []),
        ([_node("a", extra=1)], []),
        ([_node("a", application_ids=["nope"])], []),
        ([_node("a", application_ids=[str(uuid.uuid4())] * 21)], []),
        ([_node("a")], [{"from": "a", "to": "a"}]),
        ([_node("a")], [{"from": "a", "to": "b"}]),
        ([_node("a"), _node("b")], [{"from": "a", "to": "b"}, {"from": "b", "to": "a"}]),
        ([_node("a"), _node("b")], [{"from": "a", "to": "b", "label": "x"}]),
        ("x", []),
    ],
)
def test_maps_that_make_no_sense_are_refused(me: TestClient, nodes: Any, edges: Any) -> None:
    assert _save(me, nodes, edges).status_code == 422
    assert _map(me)["map"] is None


@pytest.mark.parametrize("bad", ["a\\u0000b", "a\\ud800b", "\\udc00"])
def test_text_the_database_cannot_hold_is_refused_kindly(me: TestClient, bad: str) -> None:
    # Escapes inside JSON, as a hostile client would send them.
    body = '{"nodes":[{"id":"a","kind":"skill","label":"' + bad + '"}],"edges":[],"version":0}'
    r = me.put("/api/dira/map", content=body, headers={"Content-Type": "application/json"})
    assert r.status_code == 422 and "can't store" in r.text


def test_an_old_copy_never_overwrites_a_newer_one(me: TestClient) -> None:
    first = _save(me, [_node("a")]).json()["version"]
    assert _save(me, [_node("b")]).status_code == 409
    assert _save(me, [_node("b")], version=first).status_code == 200
    assert _save(me, [_node("c")], version=first).status_code == 409
    assert [n["id"] for n in _map(me)["map"]["nodes"]] == ["b"]


def test_a_copy_of_a_deleted_map_never_overwrites_the_next_one(me: TestClient) -> None:
    old = _save(me, [_node("a")]).json()["version"]
    me.delete("/api/dira/map")
    assert _save(me, [_node("a")], version=old).status_code == 409
    assert _save(me, [_node("new")]).status_code == 200
    assert _save(me, [_node("a")], version=old).status_code == 409
    assert [n["id"] for n in _map(me)["map"]["nodes"]] == ["new"]


def test_saves_sent_at_once_keep_one(me: TestClient, owner_engine: Engine) -> None:
    codes: list[int] = []
    ready = threading.Barrier(6)

    def go(i: int) -> None:
        ready.wait()
        codes.append(_save(me, [_node(f"n{i}")]).status_code)

    threads = [threading.Thread(target=go, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(codes) == [200] + [409] * 5
    with owner_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM maps")).scalar_one() == 1


def test_only_their_own_roles_can_be_linked(me: TestClient, owner_engine: Engine) -> None:
    mine = str(make_application(owner_engine, _uid(me), "Mine"))
    theirs = str(make_application(owner_engine, make_user(owner_engine), "Theirs"))
    links = [mine, theirs, str(uuid.uuid4()), mine]
    saved = _save(me, [_node("a", application_ids=links)]).json()
    assert saved["nodes"][0]["application_ids"] == [mine]
    shown = _map(me)
    assert [r["role_title"] for r in shown["roles"]] == ["Mine"]
    # Deleting the role: the link goes the next time the map is saved.
    assert me.delete(f"/api/applications/{mine}").status_code == 204
    assert _map(me)["roles"] == []
    again = _save(me, shown["map"]["nodes"], version=shown["map"]["version"]).json()
    assert "application_ids" not in again["nodes"][0]


def test_linked_roles_are_listed_however_old(
    me: TestClient, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = str(make_application(owner_engine, _uid(me), "Old"))
    _save(me, [_node("a", application_ids=[old])])
    make_application(owner_engine, _uid(me), "New")
    monkeypatch.setattr(maps_router, "ROLES_OFFERED", 1)
    assert [r["role_title"] for r in _map(me)["roles"]] == ["New", "Old"]


def test_deleting_the_map_keeps_the_snapshots(me: TestClient, owner_engine: Engine) -> None:
    _save(me, [_node("a")])
    _checkin(me, owner_engine)
    assert me.delete("/api/dira/map").status_code == 204
    shown = _map(me)
    assert shown["map"] is None and len(shown["snapshots"]) == 1
    assert _save(me, [_node("b")]).status_code == 200


# --- the first draft ----------------------------------------------------------


def test_the_draft_from_the_latest_checkin_and_tags(me: TestClient, owner_engine: Engine) -> None:
    _checkin(me, owner_engine, ideal_role="Old idea")
    _checkin(
        me,
        owner_engine,
        ideal_role="Backend engineer " + "in fintech " * 10,
        energised="- Shipping things\n- Pairing; mentoring,\n\nPairing",
        drained="Standups, " + "x" * 120,
    )
    for tags in (["backend", "go"], ["backend"]):
        body = {"role_title": "R", "company_name": "C", "tags": tags}
        assert me.post("/api/applications", json=body).status_code == 201
    draft = me.get("/api/dira/map/seed").json()
    by_kind: dict[str, list[str]] = {}
    for n in draft["nodes"]:
        by_kind.setdefault(n["kind"], []).append(n["label"])
        assert len(n["label"]) <= 80
    assert by_kind["center"][0].startswith("Backend engineer in fintech")
    assert by_kind["center"][0].endswith("…")
    assert by_kind["energiser"] == ["Shipping things", "Pairing", "mentoring"]
    assert by_kind["drainer"][0] == "Standups" and len(by_kind["drainer"][1]) == 80
    assert by_kind["role_type"] == ["backend", "go"]
    tag = next(n for n in draft["nodes"] if n["label"] == "backend")
    assert len(tag["application_ids"]) == 2
    assert {e["from"] for e in draft["edges"]} == {"center"}
    # Nothing is saved until they save it, and then it goes straight in.
    assert _map(me)["map"] is None
    assert _save(me, draft["nodes"], draft["edges"]).status_code == 200


def test_the_draft_with_nothing_to_go_on(me: TestClient) -> None:
    draft = me.get("/api/dira/map/seed").json()
    assert draft == {"nodes": [_node("center", "My next role", "center")], "edges": []}


def test_the_biggest_draft_can_be_saved(me: TestClient, owner_engine: Engine) -> None:
    for i in range(30):
        body = {"role_title": "R", "company_name": "C",
                "tags": [f"{'t' * 20}-{i}-{j}" for j in range(5)]}  # fmt: skip
        assert me.post("/api/applications", json=body).status_code == 201
    long = "\n".join(f"{i} " + "Ж" * 78 for i in range(12))
    _checkin(me, owner_engine, ideal_role="Ж" * 300, energised=long[:1000], drained=long[:1000])
    draft = me.get("/api/dira/map/seed").json()
    assert len([n for n in draft["nodes"] if n["kind"] == "role_type"]) == maps.SEED_TAGS
    assert _save(me, draft["nodes"], draft["edges"]).status_code == 200


# --- snapshots ----------------------------------------------------------------


def test_a_checkin_takes_a_snapshot_that_never_changes(
    me: TestClient, owner_engine: Engine, app_sessions: sessionmaker[Session]
) -> None:
    _checkin(me, owner_engine)
    assert _map(me)["snapshots"] == []  # no map yet, nothing to copy
    first = _save(me, [_node("a", "First")]).json()["version"]
    _checkin(me, owner_engine)
    changed = _save(me, [_node("a", "Changed"), _node("b")], version=first)
    assert changed.status_code == 200
    [taken] = _map(me)["snapshots"]
    assert taken["nodes"] == 1
    path = f"/api/dira/map/snapshots/{taken['id']}"
    assert me.get(path).json()["nodes"] == [_node("a", "First")]
    assert me.put(path, json={}).status_code == 405
    # Not even the app itself could.
    from app.db import set_session_user

    with app_sessions() as s:
        set_session_user(s, _uid(me))
        with pytest.raises(Exception, match="permission denied"):
            s.execute(text("UPDATE map_snapshots SET nodes = '[]'"))


def test_at_most_24_the_oldest_goes_and_the_person_is_told_first(
    me: TestClient, owner_engine: Engine
) -> None:
    _save(me, [_node("a")])
    for _ in range(23):
        _checkin(me, owner_engine)
    assert me.get("/api/dira/checkin").json()["drops_snapshot_from"] is None
    _checkin(me, owner_engine)
    oldest = _map(me)["snapshots"][-1]
    with owner_engine.begin() as c:  # so that today's check-in is still to come
        for days in (-1000, 999):
            c.execute(text("UPDATE checkins SET on_date = on_date + :d"), {"d": days})
    warned = me.get("/api/dira/checkin").json()["drops_snapshot_from"]
    assert warned == oldest["taken_on"]
    _checkin(me, owner_engine)
    left = _map(me)["snapshots"]
    assert len(left) == maps.MAX_SNAPSHOTS
    assert oldest["id"] not in {s["id"] for s in left}


def test_a_checkin_that_is_refused_takes_no_snapshot(me: TestClient, owner_engine: Engine) -> None:
    _save(me, [_node("a")])
    _checkin(me, owner_engine)
    again = me.post("/api/dira/checkins", json={"ideal_role": "X"})
    assert again.status_code == 409
    assert len(_map(me)["snapshots"]) == 1


def test_no_map_no_warning(me: TestClient, owner_engine: Engine) -> None:
    _save(me, [_node("a")])
    for _ in range(24):
        _checkin(me, owner_engine)
    me.delete("/api/dira/map")
    assert me.get("/api/dira/checkin").json()["drops_snapshot_from"] is None


def test_a_snapshot_outlives_its_checkin_and_can_be_deleted(
    me: TestClient, owner_engine: Engine
) -> None:
    _save(me, [_node("a")])
    _checkin(me, owner_engine)
    checkin = me.get("/api/dira").json()["checkins"][0]["id"]
    assert me.delete(f"/api/dira/checkins/{checkin}").status_code == 204
    [taken] = _map(me)["snapshots"]
    with owner_engine.connect() as c:
        row = c.execute(text("SELECT checkin_id, user_id FROM map_snapshots")).one()
    assert row.checkin_id is None and row.user_id == _uid(me)
    path = f"/api/dira/map/snapshots/{taken['id']}"
    assert me.delete(path).status_code == 204
    assert me.delete(path).status_code == 404 and me.get(path).status_code == 404


# --- suggestions ----------------------------------------------------------------

ONE = {"label": " Public \n speaking ", "kind": "skill", "reason": "You won a talk slot."}


@pytest.fixture
def ai(me: TestClient) -> Caller:
    return Caller(me, Flow(me, scope="compass:write").connect()["access_token"])


def test_suggestions_wait_and_change_nothing(me: TestClient, ai: Caller) -> None:
    first = _save(me, [_node("a")]).json()["version"]
    said = ai.call("suggest_map_nodes", nodes=[ONE, {**ONE, "label": "Go"}])
    assert said["received"] == 2
    shown = _map(me)
    assert shown["map"]["version"] == first and len(shown["map"]["nodes"]) == 1
    assert [s["node"] for s in shown["suggestions"]] == [
        {"label": "Public speaking", "kind": "skill"},
        {"label": "Go", "kind": "skill"},
    ] or {s["node"]["label"] for s in shown["suggestions"]} == {"Public speaking", "Go"}
    assert shown["suggestions"][0]["reason"] == "You won a talk slot."


def test_accepting_happens_with_the_save(me: TestClient, ai: Caller) -> None:
    ai.call("suggest_map_nodes", nodes=[ONE])
    [s] = _map(me)["suggestions"]
    stale = _save(me, [_node("a", "Public speaking")], version=3, accepted=[s["id"]])
    assert stale.status_code == 409 and len(_map(me)["suggestions"]) == 1
    _save(me, [_node("a", "Public speaking")], accepted=[s["id"]])
    assert _map(me)["suggestions"] == []
    status = me.get("/api/account/export").json()["map_suggestions"][0]["status"]
    assert status == "accepted"


def test_dismissing(me: TestClient, ai: Caller) -> None:
    ai.call("suggest_map_nodes", nodes=[ONE])
    [s] = _map(me)["suggestions"]
    path = f"/api/dira/map/suggestions/{s['id']}/dismiss"
    assert me.post(path).status_code == 204
    assert _map(me)["suggestions"] == [] and _map(me)["map"] is None
    assert me.post(path).status_code == 404
    # Accepting it later does nothing to it.
    _save(me, [_node("a")], accepted=[s["id"]])
    status = me.get("/api/account/export").json()["map_suggestions"][0]["status"]
    assert status == "dismissed"


def test_the_same_one_twice_waits_once_and_the_app_is_not_told(me: TestClient, ai: Caller) -> None:
    first = ai.call("suggest_map_nodes", nodes=[ONE, {**ONE, "label": "PUBLIC speaking"}])
    again = ai.call("suggest_map_nodes", nodes=[ONE])
    assert first["received"] == 2 and again["received"] == 1
    assert len(_map(me)["suggestions"]) == 1
    assert set(again) == {"received", "message"}


def test_fifty_can_wait(me: TestClient, ai: Caller) -> None:
    for i in range(5):
        batch = [{**ONE, "label": f"S{i}-{j}"} for j in range(10)]
        ai.call("suggest_map_nodes", nodes=batch)
    assert "at most can wait" in ai.fails("suggest_map_nodes", nodes=[ONE])
    assert len(_map(me)["suggestions"]) == 50


def test_answered_ones_do_not_pile_up(
    me: TestClient, ai: Caller, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(maps_router, "MAX_ANSWERED", 3)
    ai.call("suggest_map_nodes", nodes=[{**ONE, "label": f"S{j}"} for j in range(6)])
    for s in _map(me)["suggestions"]:
        me.post(f"/api/dira/map/suggestions/{s['id']}/dismiss")
    ai.call("suggest_map_nodes", nodes=[ONE])
    with owner_engine.connect() as c:
        rows = c.execute(text("SELECT status, count(*) FROM map_suggestions GROUP BY 1"))
        counts = {status: n for status, n in rows}
    assert counts == {"dismissed": 3, "pending": 1}


def test_ten_calls_an_hour(ai: Caller, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tools, "SUGGESTIONS_PER_USER", Limit("t-suggest", 1, 60))
    ai.call("suggest_map_nodes", nodes=[ONE])
    assert "Too many" in ai.fails("suggest_map_nodes", nodes=[ONE])


@pytest.mark.parametrize(
    "nodes",
    [
        [],
        [ONE] * 11,
        [{**ONE, "kind": "center"}],
        [{**ONE, "label": "x" * 81}],
        [{**ONE, "label": " "}],
        [{**ONE, "reason": ""}],
        [{**ONE, "reason": "x" * 301}],
        [{**ONE, "id": "a"}],
        [{**ONE, "application_ids": []}],
        [{**ONE, "label": "a\x00b"}],
    ],
)
def test_bad_suggestions_are_refused(me: TestClient, ai: Caller, nodes: Any) -> None:
    ai.fails("suggest_map_nodes", nodes=nodes)
    assert _map(me)["suggestions"] == []


def test_the_tool_needs_its_permission_and_dira(me: TestClient) -> None:
    tool = TOOLS["suggest_map_nodes"]
    assert tool.scopes == {"compass:write"} and tool.dira and not tool.read_only
    reader = Caller(me, Flow(me, scope=f"{ALL_SCOPES} compass:read").connect()["access_token"])
    assert reader.raw("suggest_map_nodes", nodes=[ONE]).status_code == 403


# --- other people, logs, deletion --------------------------------------------------


@pytest.fixture
def other(
    me: TestClient, settings: Settings, app_sessions: sessionmaker[Session],
    outbox: list[EmailMessage],
) -> Iterator[TestClient]:  # fmt: skip
    with _start(settings, app_sessions, outbox, dira_on=True) as client:
        yield signed_in(client, outbox, "otieno")


def test_nothing_of_anyone_elses(me: TestClient, other: TestClient, owner_engine: Engine) -> None:
    _save(other, [_node("a", "Theirs")])
    _checkin(other, owner_engine)
    Caller(other, Flow(other, scope="compass:write").connect()["access_token"]).call(
        "suggest_map_nodes", nodes=[ONE]
    )
    theirs = _map(other)
    shown = _map(me)
    assert shown["map"] is None and shown["snapshots"] == shown["suggestions"] == []
    snapshot, suggestion = theirs["snapshots"][0]["id"], theirs["suggestions"][0]["id"]
    assert me.get(f"/api/dira/map/snapshots/{snapshot}").status_code == 404
    assert me.delete(f"/api/dira/map/snapshots/{snapshot}").status_code == 404
    assert me.post(f"/api/dira/map/suggestions/{suggestion}/dismiss").status_code == 404
    _save(me, [_node("b")], accepted=[suggestion])
    me.delete("/api/dira/map")
    after = _map(other)
    assert after["map"]["nodes"] == [_node("a", "Theirs")] and after["suggestions"]


def test_the_filters_alone_would_do(
    me: TestClient, other: TestClient, owner_engine: Engine
) -> None:
    """With a session RLS doesn't bind (the owner's)."""
    _save(other, [_node("a", "Theirs")])
    _checkin(other, owner_engine, energised="Theirs too")
    _save(me, [_node("mine")])
    with Session(owner_engine) as db:
        mine = _uid(me)
        found = maps_router._current(db, mine)
        assert found is not None and found.nodes[0]["id"] == "mine"
        assert "Theirs" not in str(maps.seed(db, uuid.uuid4()).stored())
        maps.take_snapshot(db, uuid.uuid4(), uuid.uuid4())
        assert not db.new
        assert maps.dropped_next(db, mine) is None
        maps_router.suggest(db, mine, [({"label": "L", "kind": "skill"}, "why")])
    with owner_engine.connect() as c:
        owners = c.execute(text("SELECT DISTINCT user_id FROM map_suggestions")).scalars().all()
    assert owners == [mine]


def test_map_text_is_never_logged(
    me: TestClient, ai: Caller, owner_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        v = _save(me, [_node("a", SENTINEL)]).json()["version"]
        _save(me, [_node("a", SENTINEL * 5)], version=v)
        _save(me, [_node("a", SENTINEL + "\x00")], version=v)
        _checkin(me, owner_engine, ideal_role=SENTINEL)
        me.get("/api/dira/map/seed")
        ai.call("suggest_map_nodes", nodes=[{**ONE, "label": SENTINEL, "reason": SENTINEL}])
        ai.fails("suggest_map_nodes", nodes=[{**ONE, "label": SENTINEL, "kind": SENTINEL}])
    ours = "\n".join(
        r.getMessage() + str(r.exc_info or "")
        for r in caplog.records
        if not r.name.startswith(("httpx", "httpcore", "asyncio"))
    )
    assert SENTINEL not in ours


def test_the_export_has_it_all_and_deletion_leaves_nothing(
    me: TestClient, ai: Caller, owner_engine: Engine
) -> None:
    _save(me, [_node("a", SENTINEL)])
    _checkin(me, owner_engine)
    ai.call("suggest_map_nodes", nodes=[ONE])
    data = me.get("/api/account/export").json()
    assert data["map"]["nodes"][0]["label"] == SENTINEL
    assert data["map_snapshots"][0]["nodes"][0]["label"] == SENTINEL
    assert data["map_suggestions"][0]["reason"] == ONE["reason"]
    r = me.request("DELETE", "/api/account", json={"confirm_handle": "wanjiru"})
    assert r.status_code == 204
    with owner_engine.connect() as c:
        for table in ("maps", "map_snapshots", "map_suggestions"):
            assert c.execute(text(f'SELECT count(*) FROM "{table}"')).scalar_one() == 0  # noqa: S608


def test_the_daily_job_counts_a_map_as_used(me: TestClient, owner_engine: Engine) -> None:
    from app.jobs.daily import Counts, purge_unconfirmed_empty_accounts

    _save(me, [_node("a")])
    with owner_engine.begin() as c:
        c.execute(
            text(
                "UPDATE users SET email_verified_at = NULL, created_at = now() - interval '60 days'"
            )
        )
    purge_unconfirmed_empty_accounts(me.app.state.sessionmaker, Counts(), SecretStr("k"))  # type: ignore[attr-defined]
    assert _map(me)["map"] is not None


# --- each layer by itself, and the caps in the database -----------------------------


def test_every_route_filters_by_itself(
    me: TestClient, other: TestClient, owner_engine: Engine
) -> None:
    """The same routes with a session RLS doesn't bind (the owner's)."""
    from app.deps import get_user_db

    role = str(make_application(owner_engine, _uid(other), "Theirs"))
    body = {"role_title": "R", "company_name": "C", "tags": ["their-tag"]}
    assert other.post("/api/applications", json=body).status_code == 201
    first = _save(other, [_node("a", "Theirs")]).json()["version"]
    _checkin(other, owner_engine)
    Caller(other, Flow(other, scope="compass:write").connect()["access_token"]).call(
        "suggest_map_nodes", nodes=[ONE]
    )
    theirs = _map(other)
    snapshot, suggestion = theirs["snapshots"][0]["id"], theirs["suggestions"][0]["id"]

    def unbound() -> Iterator[Session]:
        with Session(owner_engine, expire_on_commit=False) as s:
            yield s

    me.app.dependency_overrides[get_user_db] = unbound  # type: ignore[attr-defined]
    shown = _map(me)
    assert shown["map"] is None
    assert shown["snapshots"] == shown["suggestions"] == shown["roles"] == []
    path = f"/api/dira/map/snapshots/{snapshot}"
    assert me.get(path).status_code == me.delete(path).status_code == 404
    assert me.post(f"/api/dira/map/suggestions/{suggestion}/dismiss").status_code == 404
    assert "their-tag" not in me.get("/api/dira/map/seed").text
    assert me.get("/api/dira/checkin").json()["drops_snapshot_from"] is None
    mine = _save(me, [_node("m", application_ids=[role])], accepted=[suggestion]).json()
    assert "application_ids" not in mine["nodes"][0]
    assert me.delete("/api/dira/map").status_code == 204
    exported = me.get("/api/account/export").json()
    assert exported["map"] is None
    assert exported["map_snapshots"] == exported["map_suggestions"] == []
    after = _map(other)
    assert after["map"]["version"] == first
    assert len(after["snapshots"]) == len(after["suggestions"]) == 1


def test_no_more_than_24_copies_are_stored(me: TestClient, owner_engine: Engine) -> None:
    _save(me, [_node("a")])
    for _ in range(26):
        _checkin(me, owner_engine)
    with owner_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM map_snapshots")).scalar_one() == 24


def test_the_draft_takes_a_few_of_each_and_twenty_roles_a_tag(
    me: TestClient, owner_engine: Engine
) -> None:
    _checkin(me, owner_engine, energised=", ".join(f"thing {i}" for i in range(12)))
    for _ in range(maps.MAX_LINKS + 2):
        body = {"role_title": "R", "company_name": "C", "tags": ["go"]}
        assert me.post("/api/applications", json=body).status_code == 201
    nodes = me.get("/api/dira/map/seed").json()["nodes"]
    assert len([n for n in nodes if n["kind"] == "energiser"]) == maps.SEED_PER_KIND
    [tag] = [n for n in nodes if n["kind"] == "role_type"]
    assert len(tag["application_ids"]) == maps.MAX_LINKS


def test_suggestions_sent_at_once_stop_at_the_cap(
    me: TestClient, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(maps_router, "MAX_PENDING", 3)
    sessions = me.app.state.sessionmaker  # type: ignore[attr-defined]
    uid, ready = _uid(me), threading.Barrier(5)

    def go(i: int) -> None:
        from app.db import set_session_user

        with sessions() as db:
            set_session_user(db, uid)
            ready.wait()
            with contextlib.suppress(HTTPException):
                maps_router.suggest(db, uid, [({"label": f"L{i}", "kind": "skill"}, "why")])

    threads = [threading.Thread(target=go, args=(i,)) for i in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    with owner_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM map_suggestions")).scalar_one() == 3


def test_the_daily_job_counts_a_suggestion_as_used(
    me: TestClient, ai: Caller, owner_engine: Engine
) -> None:
    from app.jobs.daily import Counts, purge_unconfirmed_empty_accounts

    ai.call("suggest_map_nodes", nodes=[ONE])
    with owner_engine.begin() as c:
        c.execute(text("DELETE FROM oauth_grants"))
        c.execute(
            text(
                "UPDATE users SET email_verified_at = NULL, created_at = now() - interval '60 days'"
            )
        )
    purge_unconfirmed_empty_accounts(me.app.state.sessionmaker, Counts(), SecretStr("k"))  # type: ignore[attr-defined]
    assert len(_map(me)["suggestions"]) == 1


def test_deleting_the_map_deletes_what_was_suggested_for_it(
    me: TestClient, other: TestClient, ai: Caller, owner_engine: Engine
) -> None:
    """Answered ones too: nothing else lets a person remove those words."""
    theirs = Caller(other, Flow(other, scope="compass:write").connect()["access_token"])
    theirs.call("suggest_map_nodes", nodes=[ONE])
    ai.call("suggest_map_nodes", nodes=[{**ONE, "label": f"L{i}"} for i in range(3)])
    first, second, _ = _map(me)["suggestions"]
    me.post(f"/api/dira/map/suggestions/{first['id']}/dismiss")
    _save(me, [_node("a")], accepted=[second["id"]])
    assert me.delete("/api/dira/map").status_code == 204
    assert me.get("/api/account/export").json()["map_suggestions"] == []
    assert len(_map(other)["suggestions"]) == 1
