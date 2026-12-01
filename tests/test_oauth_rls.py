"""OAuth grants, codes and tokens: forced RLS, and what the app role can't change."""

import uuid

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.db import set_session_job, set_session_token, set_session_user
from tests.factories import make_user

TABLES = ("oauth_grants", "oauth_codes", "oauth_tokens")


def make_client_row(owner: Engine, name: str = "Assistant") -> uuid.UUID:
    with owner.begin() as c:
        return uuid.UUID(
            str(
                c.execute(
                    text(
                        "INSERT INTO oauth_clients (client_id, client_name, redirect_uris) VALUES "
                        "(:c, :n, '[\"https://app.example/cb\"]') RETURNING id"
                    ),
                    {"c": uuid.uuid4().hex, "n": name},
                ).scalar_one()
            )
        )


def make_connection(owner: Engine, user: uuid.UUID, client: uuid.UUID, tag: str) -> uuid.UUID:
    """A grant with one code (hash c-tag) and one access token (hash t-tag)."""
    with owner.begin() as c:
        grant = c.execute(
            text(
                "INSERT INTO oauth_grants (user_id, client_id, scopes, resource, expires_at) "
                "VALUES (:u, :c, '{tracker:read}', 'http://x/mcp', now() + interval '30 days') "
                "RETURNING id"
            ),
            {"u": user, "c": client},
        ).scalar_one()
        c.execute(
            text(
                "INSERT INTO oauth_codes (user_id, client_id, code_hash, redirect_uri, "
                "code_challenge, scopes, resource, expires_at, grant_id) VALUES (:u, :c, :h, "
                "'https://app.example/cb', 'x', '{tracker:read}', 'http://x/mcp', "
                "now() + interval '1 minute', :g)"
            ),
            {"u": user, "c": client, "h": f"c-{tag}", "g": grant},
        )
        c.execute(
            text(
                "INSERT INTO oauth_tokens (user_id, grant_id, kind, token_hash, expires_at) "
                "VALUES (:u, :g, 'access', :h, now() + interval '1 hour')"
            ),
            {"u": user, "g": grant, "h": f"t-{tag}"},
        )
    return uuid.UUID(str(grant))


def _count(s: Session, table: str) -> int:
    return int(s.execute(text(f'SELECT count(*) FROM "{table}"')).scalar_one())  # noqa: S608


@pytest.fixture
def two(owner_engine: Engine, app_sessions: sessionmaker[Session]) -> tuple[uuid.UUID, uuid.UUID]:
    client = make_client_row(owner_engine)
    a, b = make_user(owner_engine), make_user(owner_engine)
    make_connection(owner_engine, a, client, "a")
    make_connection(owner_engine, b, client, "b")
    return a, b


@pytest.mark.parametrize("table", TABLES)
def test_users_see_and_touch_only_their_own(
    table: str, two: tuple[uuid.UUID, uuid.UUID], app_sessions: sessionmaker[Session]
) -> None:
    a, b = two
    with app_sessions() as s:
        set_session_user(s, a)
        assert _count(s, table) == 1
        q = f'SELECT count(*) FROM "{table}" WHERE user_id = :b'  # noqa: S608
        assert s.execute(text(q), {"b": b}).scalar_one() == 0
        q = f'UPDATE "{table}" SET updated_at = now() WHERE user_id = :b RETURNING id'  # noqa: S608
        assert s.execute(text(q), {"b": b}).all() == []
        q = f'DELETE FROM "{table}" WHERE user_id = :b RETURNING id'  # noqa: S608
        assert s.execute(text(q), {"b": b}).all() == []
    with app_sessions() as s:
        assert _count(s, table) == 0, "no identity, no rows"
    with app_sessions() as s:
        set_session_user(s, b)
        assert _count(s, table) == 1


def test_a_presented_hash_shows_one_row_and_changes_none(
    two: tuple[uuid.UUID, uuid.UUID], app_sessions: sessionmaker[Session]
) -> None:
    a, _ = two
    with app_sessions() as s:
        set_session_token(s, "t-a")
        rows = s.execute(text("SELECT user_id FROM oauth_tokens")).scalars().all()
        assert [uuid.UUID(str(r)) for r in rows] == [a]
        assert _count(s, "oauth_codes") == 0 and _count(s, "oauth_grants") == 0
        assert _count(s, "applications") == 0
        assert s.execute(text("DELETE FROM oauth_tokens RETURNING id")).all() == []
        assert s.execute(text("UPDATE oauth_tokens SET used_at = now() RETURNING id")).all() == []


def test_the_job_may_read_and_purge_but_not_change(
    two: tuple[uuid.UUID, uuid.UUID], app_sessions: sessionmaker[Session]
) -> None:
    with app_sessions() as s:
        set_session_job(s)
        assert _count(s, "oauth_grants") == 2
        sql = text("UPDATE oauth_grants SET last_used_at = now() RETURNING id")
        assert s.execute(sql).all() == []
        assert len(s.execute(text("DELETE FROM oauth_grants RETURNING id")).all()) == 2


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE oauth_clients SET redirect_uris = '[\"https://evil.example\"]'",
        "UPDATE oauth_clients SET client_name = 'Claude'",
        "UPDATE oauth_grants SET scopes = '{board:write}'",
        "UPDATE oauth_grants SET resource = 'https://evil.example/mcp'",
        "UPDATE oauth_grants SET user_id = gen_random_uuid()",
        "UPDATE oauth_codes SET code_challenge = 'mine'",
        "UPDATE oauth_codes SET expires_at = now() + interval '1 year'",
        "UPDATE oauth_tokens SET expires_at = now() + interval '1 year'",
        "UPDATE oauth_tokens SET kind = 'access'",
        "TRUNCATE oauth_tokens",
    ],
)
def test_the_app_role_cannot_rewrite_what_was_agreed(
    sql: str, two: tuple[uuid.UUID, uuid.UUID], app_sessions: sessionmaker[Session]
) -> None:
    with app_sessions() as s:
        set_session_user(s, two[0])
        with pytest.raises(DBAPIError, match="permission denied"):
            s.execute(text(sql))


def test_cannot_insert_for_someone_else_or_hang_a_token_on_their_grant(
    owner_engine: Engine, two: tuple[uuid.UUID, uuid.UUID], app_sessions: sessionmaker[Session]
) -> None:
    a, b = two
    with owner_engine.connect() as c:
        theirs = c.execute(
            text("SELECT id FROM oauth_grants WHERE user_id = :b"), {"b": b}
        ).scalar_one()
    insert = text(
        "INSERT INTO oauth_tokens (user_id, grant_id, kind, token_hash, expires_at) "
        "VALUES (:u, :g, 'access', 'forged', now() + interval '1 hour')"
    )
    with app_sessions() as s:
        set_session_user(s, a)
        with pytest.raises(DBAPIError, match="row-level security"):
            s.execute(insert, {"u": b, "g": theirs})
    with app_sessions() as s:
        set_session_user(s, a)
        with pytest.raises(DBAPIError, match="fk_oauth_tokens_grant_owner"):
            s.execute(insert, {"u": a, "g": theirs})


def test_unknown_scopes_are_refused(
    owner_engine: Engine, two: tuple[uuid.UUID, uuid.UUID], app_sessions: sessionmaker[Session]
) -> None:
    client = make_client_row(owner_engine)
    for scopes in ("{admin}", "{}", "{tracker:read,compass:admin}"):
        with app_sessions() as s:
            set_session_user(s, two[0])
            with pytest.raises(DBAPIError, match="scopes_valid"):
                s.execute(
                    text(
                        "INSERT INTO oauth_grants (user_id, client_id, scopes, resource, "
                        "expires_at) VALUES (:u, :c, :s, 'x', now())"
                    ),
                    {"u": two[0], "c": client, "s": scopes},
                )
