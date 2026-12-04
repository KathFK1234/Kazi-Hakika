"""A database asleep on Railway (Serverless) is waited for, not failed on."""

import logging
from typing import Any

import psycopg
import pytest
from sqlalchemy import text

from app import wait_db
from app.db import make_engine
from tests.conftest import make_settings


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def _refusing(times: int) -> tuple[list[str], Any]:
    tries: list[str] = []

    class _Conn:
        def close(self) -> None:
            pass

    def connect(url: str, **_: object) -> Any:
        tries.append(url)
        if len(tries) <= times:
            raise psycopg.OperationalError("the database system is starting up")
        return _Conn()

    return tries, connect


def test_waits_until_the_database_answers() -> None:
    clock = _Clock()
    tries, connect = _refusing(3)
    url = "postgresql+psycopg://u:p@db:5432/x"
    assert wait_db.wait_for(url, connect=connect, sleep=clock.sleep, clock=clock)
    assert len(tries) == 4
    # libpq's form of the URL, not SQLAlchemy's.
    assert tries[0] == "postgresql://u:p@db:5432/x"
    assert clock.now == 3 * wait_db.PAUSE_SECONDS


def test_gives_up_after_its_time() -> None:
    clock = _Clock()
    tries, connect = _refusing(10_000)
    assert not wait_db.wait_for(
        "postgresql://x",
        seconds=10,
        connect=connect,
        sleep=clock.sleep,
        clock=clock,
    )
    assert clock.now <= 10
    # At 0, 2, 4, 6, 8 and 10 seconds: the last one at the deadline.
    assert len(tries) == 6


def test_main_says_how_long_and_never_the_url(
    database_urls: tuple[str, str],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("MIGRATIONS_DATABASE_URL", database_urls[0])
    with caplog.at_level(logging.INFO):
        assert wait_db.main() == 0
    assert "answered after" in caplog.text
    assert database_urls[0] not in caplog.text


def test_main_skips_without_a_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MIGRATIONS_DATABASE_URL", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert wait_db.main() == 0


def test_main_fails_when_nothing_answers(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("MIGRATIONS_DATABASE_URL", "postgresql://kazi:s3cret@127.0.0.1:1/x")
    monkeypatch.setattr(wait_db, "WAIT_SECONDS", 0.0)
    assert wait_db.main() == 1
    assert "s3cret" not in caplog.text


def test_new_connections_retry_while_the_database_wakes(
    database_urls: tuple[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from app import db

    real = psycopg.connect
    refused: list[int] = []

    def waking(*args: object, **kwargs: object) -> psycopg.Connection:
        if len(refused) < 2:
            refused.append(1)
            raise psycopg.OperationalError("the database system is starting up")
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(psycopg, "connect", waking)
    monkeypatch.setattr(db, "WAKE_PAUSE_SECONDS", 0.01)
    engine = make_engine(make_settings(database_url=database_urls[1], db_wake_seconds=5))
    try:
        with engine.connect() as c:
            assert c.execute(text("SELECT 1")).scalar() == 1
    finally:
        engine.dispose()
    assert len(refused) == 2


def test_a_database_that_stays_down_still_fails(database_urls: tuple[str, str]) -> None:
    from sqlalchemy.exc import OperationalError

    engine = make_engine(
        make_settings(
            database_url="postgresql+psycopg://kazi_app:x@127.0.0.1:1/x", db_wake_seconds=0
        )
    )
    with pytest.raises(OperationalError):
        engine.connect()
