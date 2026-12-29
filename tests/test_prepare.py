"""One process gets the database ready before the server starts."""

import logging
import os
import subprocess
import sys
import uuid
from pathlib import Path

import psycopg
import pytest
from sqlalchemy import make_url

from app import admins, app_role, prepare, relink, wait_db
from tests.conftest import APP_ROLE_PASSWORD

ROOT = Path(__file__).parent.parent
STEPS = ["wait", "migrate", "role", "admins", "relink"]


def _record(monkeypatch: pytest.MonkeyPatch, fails: str = "") -> list[str]:
    ran: list[str] = []

    def step(name: str) -> int:
        ran.append(name)
        return int(name == fails)

    monkeypatch.setattr(wait_db, "main", lambda: step("wait"))
    monkeypatch.setattr(prepare, "migrate", lambda: step("migrate"))
    monkeypatch.setattr(app_role, "main", lambda: step("role"))
    monkeypatch.setattr(admins, "main", lambda: step("admins"))
    monkeypatch.setattr(relink, "main", lambda: ran.append("relink"))
    return ran


def test_runs_every_step_in_order(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MIGRATIONS_DATABASE_URL", "postgresql://unused@127.0.0.1:1/x")
    ran = _record(monkeypatch)
    assert prepare.main() == 0
    assert ran == STEPS


@pytest.mark.parametrize("fails", ["wait", "role", "admins"])
def test_a_failed_step_stops_the_start(monkeypatch: pytest.MonkeyPatch, fails: str) -> None:
    monkeypatch.setenv("MIGRATIONS_DATABASE_URL", "postgresql://unused@127.0.0.1:1/x")
    ran = _record(monkeypatch, fails)
    assert prepare.main() == 1
    assert ran == STEPS[: STEPS.index(fails) + 1]


def test_only_waits_without_the_owner_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MIGRATIONS_DATABASE_URL", raising=False)
    ran = _record(monkeypatch)
    assert prepare.main() == 0
    assert ran == ["wait"]


def _prepare(url: str, **extra: str) -> subprocess.CompletedProcess[str]:
    env = os.environ | {"ENVIRONMENT": "test", "MIGRATIONS_DATABASE_URL": url} | extra
    return subprocess.run(
        [sys.executable, "-m", "app.prepare"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def test_readies_an_empty_database_and_then_a_ready_one(database_urls: tuple[str, str]) -> None:
    """For real, as the start script runs it: every step says what it did (the
    migrations' logging must not silence the ones after), all on stdout
    (Railway shows stderr as errors), and nothing secret."""
    owner = make_url(database_urls[0])
    name = f"kazi_prepare_{uuid.uuid4().hex[:8]}"
    admin = owner.set(drivername="postgresql").render_as_string(hide_password=False)
    url = owner.set(database=name).render_as_string(hide_password=False)
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute(f'CREATE DATABASE "{name}"')
        try:
            for upgrades in (True, False):
                done = _prepare(url, KAZI_APP_DB_PASSWORD="y" * 40, ADMIN_EMAILS="")
                assert done.returncode == 0, done.stderr
                assert "wait for database: answered" in done.stdout
                assert ("Running upgrade" in done.stdout) == upgrades
                assert "app role: login password set" in done.stdout
                assert "admins: 0 listed, 0 granted, 0 revoked" in done.stdout
                assert done.stderr == ""
                assert "y" * 40 not in done.stdout and url not in done.stdout
        finally:
            c.execute(f"ALTER ROLE kazi_app PASSWORD '{APP_ROLE_PASSWORD}'")
            c.execute(f'DROP DATABASE "{name}" WITH (FORCE)')


def test_a_failed_migration_fails_the_start(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    ran = _record(monkeypatch)

    def broken() -> None:
        raise RuntimeError("migration failed")

    monkeypatch.setattr(prepare, "migrate", broken)
    monkeypatch.setenv("MIGRATIONS_DATABASE_URL", "postgresql://unused@127.0.0.1:1/x")
    with caplog.at_level(logging.INFO), pytest.raises(RuntimeError):
        prepare.main()
    assert ran == ["wait"]


def test_the_start_script_prepares_then_drops_the_owner_url() -> None:
    start = (ROOT / "scripts/start-web.sh").read_text(encoding="utf-8")
    assert "set -eu" in start
    order = ["python -m app.prepare", "unset MIGRATIONS_DATABASE_URL", "exec uvicorn"]
    assert sorted(order, key=start.index) == order
