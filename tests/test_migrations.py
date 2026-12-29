"""Every migration can be applied, rolled back and applied again."""

import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, make_url, text

from app.config import Settings


@pytest.fixture
def scratch_db() -> Iterator[str]:
    admin = os.environ.get("TEST_ADMIN_DATABASE_URL")
    if not admin:
        pytest.skip("TEST_ADMIN_DATABASE_URL not set")
    url = Settings._use_psycopg_driver(admin)
    assert url
    name = f"kazi_mig_{uuid.uuid4().hex[:8]}"
    plain = make_url(url).set(drivername="postgresql").render_as_string(hide_password=False)
    with psycopg.connect(plain, autocommit=True) as c:
        c.execute(f'CREATE DATABASE "{name}"')
    try:
        yield make_url(url).set(database=name).render_as_string(hide_password=False)
    finally:
        with psycopg.connect(plain, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def test_upgrade_downgrade_upgrade(scratch_db: str) -> None:
    cfg = Config("alembic.ini")
    cfg.attributes["url"] = scratch_db
    engine = create_engine(scratch_db)
    try:
        command.upgrade(cfg, "head")
        tables = set(inspect(engine).get_table_names())
        assert {"users", "applications", "stage_events", "sessions", "auth_tokens"} <= tables

        command.downgrade(cfg, "base")
        assert set(inspect(engine).get_table_names()) <= {"alembic_version"}
        with engine.connect() as c:
            policies = c.execute(text("SELECT count(*) FROM pg_policies")).scalar_one()
        assert policies == 0

        command.upgrade(cfg, "head")
        with engine.connect() as c:
            forced = (
                c.execute(
                    text("SELECT relname FROM pg_class WHERE relforcerowsecurity ORDER BY relname")
                )
                .scalars()
                .all()
            )
        assert forced == [
            "applications",
            "assistant_writes",
            "board_confirmations",
            "board_edits",
            "checkins",
            "company_reports",
            "entries",
            "handle_blocks",
            "invites",
            "map_snapshots",
            "map_suggestions",
            "maps",
            "nea_agencies",
            "oauth_codes",
            "oauth_grants",
            "oauth_tokens",
            "reports",
            "stage_events",
        ]
        # The README's privacy model names every table RLS protects.
        with engine.connect() as c:
            protected = c.execute(
                text("SELECT relname FROM pg_class WHERE relrowsecurity ORDER BY relname")
            ).scalars()
            readme = (Path(__file__).parent.parent / "README.md").read_text(encoding="utf-8")
            assert [t for t in protected if f"`{t}`" not in readme] == []
    finally:
        engine.dispose()


def test_roles_already_hidden_say_who_hid_them(scratch_db: str) -> None:
    """0013: a role hidden with fewer than three reports was a moderator's doing."""
    cfg = Config("alembic.ini")
    cfg.attributes["url"] = scratch_db
    engine = create_engine(scratch_db)
    try:
        command.upgrade(cfg, "0012")
        with engine.begin() as c:
            for title, status, reports in (
                ("a", "hidden", 0),
                ("b", "hidden", 3),
                ("c", "verified", 0),
            ):
                c.execute(
                    text(
                        "INSERT INTO board_roles (title, company_name, job_url, company_domain, "
                        "status, report_count) VALUES (:t, 'C', :u, "
                        "'x.example', :s, :r)"
                    ),
                    {"t": title, "u": f"https://x.example/{title}", "s": status, "r": reports},
                )
        command.upgrade(cfg, "0013")
        with engine.connect() as c:
            told = c.execute(
                text("SELECT title FROM board_roles WHERE withdrawn_at IS NOT NULL")
            ).scalars()
            assert list(told) == ["a"]
        command.downgrade(cfg, "0012")
    finally:
        engine.dispose()


def test_going_back_before_compass_drops_only_what_it_cannot_hold(scratch_db: str) -> None:
    """0008: the old schema has no compass scopes."""
    cfg = Config("alembic.ini")
    cfg.attributes["url"] = scratch_db
    engine = create_engine(scratch_db)
    try:
        command.upgrade(cfg, "0008")
        with engine.begin() as c:
            c.execute(
                text("INSERT INTO users (email, password_hash, handle) VALUES ('a@x.y','x','abc')")
            )
            for name, scopes in (
                ("plain", "{tracker:read}"),
                ("dira", "{tracker:read,compass:read}"),
            ):
                c.execute(
                    text(
                        "WITH k AS (INSERT INTO oauth_clients (client_id, client_name, "
                        "redirect_uris) VALUES (:n, :n, '[\"https://x.example\"]') RETURNING id) "
                        "INSERT INTO oauth_grants (user_id, client_id, scopes, resource, "
                        "expires_at) SELECT u.id, k.id, :s, 'r', now() FROM users u, k"
                    ),
                    {"n": name, "s": scopes},
                )
        command.downgrade(cfg, "0007")
        with engine.connect() as c:
            kept = c.execute(text("SELECT scopes FROM oauth_grants")).scalars().all()
            forced = c.execute(
                text("SELECT relforcerowsecurity FROM pg_class WHERE relname = 'oauth_grants'")
            ).scalar_one()
        assert kept == [["tracker:read"]] and forced
        command.upgrade(cfg, "head")
    finally:
        engine.dispose()
