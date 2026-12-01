"""Maps, snapshots and suggestions: forced RLS and column grants (3c.1)."""

import uuid

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.db import set_session_user
from tests.factories import make_user
from tests.test_dira_rls import _as, make_checkin

ADD = {
    "maps": "INSERT INTO maps (user_id, nodes, edges) VALUES (:u, '[]', '[]') RETURNING id",
    "map_snapshots": (
        "INSERT INTO map_snapshots (user_id, nodes, edges) VALUES (:u, '[]', '[]') RETURNING id"
    ),
    "map_suggestions": (
        "INSERT INTO map_suggestions (user_id, node, reason) VALUES (:u, '{}', 'x') RETURNING id"
    ),
}
CHANGE = {
    "maps": "UPDATE maps SET version = 9 WHERE id = :t RETURNING id",
    "map_suggestions": "UPDATE map_suggestions SET status = 'accepted' WHERE id = :t RETURNING id",
}


@pytest.mark.parametrize("table", list(ADD))
def test_users_never_touch_each_others_rows(
    table: str, owner_engine: Engine, app_sessions: sessionmaker[Session]
) -> None:
    a, b = make_user(owner_engine), make_user(owner_engine)
    _as(app_sessions, a, ADD[table], u=a)
    theirs = _as(app_sessions, b, ADD[table], u=b)
    count = f'SELECT count(*) FROM "{table}"'  # noqa: S608
    assert _as(app_sessions, a, count) == 1
    assert _as(app_sessions, None, count) == 0
    assert _as(app_sessions, a, f"{count} WHERE user_id = :u", u=b) == 0
    if table in CHANGE:
        assert _as(app_sessions, a, CHANGE[table], t=theirs) is None
    remove = f'DELETE FROM "{table}" WHERE id = :t RETURNING id'  # noqa: S608
    assert _as(app_sessions, a, remove, t=theirs) is None
    assert _as(app_sessions, b, remove, t=theirs) == theirs
    with app_sessions() as s:
        set_session_user(s, a)
        with pytest.raises(DBAPIError, match="row-level security"):
            s.execute(text(ADD[table]), {"u": b})
    # The daily job has no business here either.
    with app_sessions() as s:
        s.execute(text("SELECT set_config('app.job', 'daily', true)"))
        assert s.execute(text(count)).scalar_one() == 0


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE map_snapshots SET nodes = '[]'",
        "UPDATE map_snapshots SET checkin_id = NULL",
        "UPDATE map_snapshots SET created_at = now()",
        "UPDATE maps SET user_id = :u",
        "UPDATE maps SET created_at = now()",
        "UPDATE map_suggestions SET node = '{}'",
        "UPDATE map_suggestions SET reason = 'x'",
        "UPDATE map_suggestions SET user_id = :u",
    ],
)
def test_what_the_app_can_never_change(
    sql: str, owner_engine: Engine, app_sessions: sessionmaker[Session]
) -> None:
    a = make_user(owner_engine)
    with app_sessions() as s:
        set_session_user(s, a)
        with pytest.raises(DBAPIError, match="permission denied"):
            s.execute(text(sql), {"u": uuid.uuid4()} if ":u" in sql else {})


def test_a_snapshot_cannot_point_at_someone_elses_checkin(
    owner_engine: Engine, app_sessions: sessionmaker[Session]
) -> None:
    a, b = make_user(owner_engine), make_user(owner_engine)
    theirs = make_checkin(owner_engine, b)
    with app_sessions() as s:
        set_session_user(s, a)
        with pytest.raises(DBAPIError, match="fk_map_snapshots_checkin_owner"):
            s.execute(
                text(
                    "INSERT INTO map_snapshots (user_id, checkin_id, nodes, edges) "
                    "VALUES (:a, :c, '[]', '[]')"
                ),
                {"a": a, "c": theirs},
            )


@pytest.mark.parametrize(
    ("table", "column", "value"),
    [
        ("maps", "nodes", "{}"),
        ("maps", "nodes", "null"),
        ("maps", "edges", '"x"'),
        ("maps", "nodes", '["' + "x" * 70_000 + '"]'),
        ("map_snapshots", "nodes", "{}"),
        ("map_suggestions", "node", "[]"),
        ("map_suggestions", "node", '{"label": "' + "x" * 3000 + '"}'),
    ],
)
def test_the_database_refuses_other_shapes(
    table: str, column: str, value: str, owner_engine: Engine
) -> None:
    a = make_user(owner_engine)
    with owner_engine.begin() as c:
        c.execute(text(ADD[table]), {"u": a})
    with pytest.raises(DBAPIError, match="_valid"), owner_engine.begin() as c:
        c.execute(text(f'UPDATE "{table}" SET "{column}" = CAST(:v AS jsonb)'), {"v": value})  # noqa: S608


def test_one_map_each_and_known_statuses(owner_engine: Engine) -> None:
    a = make_user(owner_engine)
    with owner_engine.begin() as c:
        c.execute(text(ADD["maps"]), {"u": a})
        c.execute(text(ADD["map_suggestions"]), {"u": a})
    with pytest.raises(DBAPIError, match="uq_maps_user_id"), owner_engine.begin() as c:
        c.execute(text(ADD["maps"]), {"u": a})
    with pytest.raises(DBAPIError, match="status_valid"), owner_engine.begin() as c:
        c.execute(text("UPDATE map_suggestions SET status = 'maybe'"))
