"""Roles already on the board get today's list of hiring platforms on a start."""

import json
import uuid
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import Engine, make_url, text
from sqlalchemy.orm import Session, sessionmaker

from app import relink
from app.services.verify import Ad, Lookups, evaluate
from tests.factories import make_board_role, make_user

WORKABLE = "https://apply.workable.com/acme/j/D68B07C457"


def _before(url: str, ad_text: str) -> list[dict[str, str]]:
    """As stored when the platform was an unknown website."""
    ad = Ad("https://somewhere.example/x", ad_text, "Acme")
    seen = Lookups(registered_on=date(2010, 1, 1), link_ok=True)
    return [c.as_dict() for c in evaluate(ad, seen, date(2026, 12, 1), frozenset({"x"}))]


def _role(owner: Engine, status: str, url: str, ad_text: str = "Apply here.") -> uuid.UUID:
    role = make_board_role(owner, make_user(owner), status=status, url=url)
    with owner.begin() as c:
        c.execute(
            text("UPDATE board_roles SET checks = CAST(:c AS jsonb) WHERE id = :r"),
            {"c": json.dumps(_before(url, ad_text)), "r": role},
        )
    return role


def test_older_roles_are_read_again_once(
    owner_engine: Engine, app_sessions: sessionmaker[Session], database_urls: tuple[str, str]
) -> None:
    owner = owner_engine
    named = _role(owner, "unverified", WORKABLE)
    scam = _role(owner, "flagged", f"{WORKABLE}2", "Pay a registration fee of KSh 1,000")
    hidden = _role(owner, "hidden", f"{WORKABLE}3")
    other = _role(owner, "unverified", "https://somewhere.example/x")
    gone = _role(owner, "archived", f"{WORKABLE}4")
    with owner.begin() as c:
        c.execute(
            text("UPDATE board_roles SET archived_at = :t WHERE id = :r"),
            {"t": datetime.now(UTC), "r": gone},
        )

    assert relink.apply(database_urls[0]) == 3
    with owner.connect() as c:
        rows = {r.id: r for r in c.execute(text("SELECT id, status, checks FROM board_roles"))}
    assert rows[named].status == "verified"
    after = {c["id"]: c for c in rows[named].checks}
    before = {c["id"]: c for c in _before(WORKABLE, "Apply here.")}
    assert {i for i in after if after[i] != before[i]} == {
        "link_host", "domain_match", "domain_age",
    }  # fmt: skip
    assert rows[scam].status == "flagged" and rows[hidden].status == "hidden"
    assert rows[gone].checks == _before(WORKABLE, "Apply here.")
    assert rows[other].status == "unverified"
    # Every later start finds nothing to do.
    assert relink.apply(database_urls[0]) == 0


def test_a_failure_never_stops_the_start(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    url = make_url("postgresql://owner@127.0.0.1:1/x?connect_timeout=2")
    monkeypatch.setenv("MIGRATIONS_DATABASE_URL", url.render_as_string(hide_password=False))
    relink.main()
    assert "left as they were" in caplog.text


def test_an_odd_row_never_stops_the_start(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def odd(_url: str) -> int:
        raise KeyError("https://private.example/role")

    monkeypatch.setenv("MIGRATIONS_DATABASE_URL", "postgresql://unused")
    monkeypatch.setattr(relink, "apply", odd)
    relink.main()
    assert "KeyError" in caplog.text and "private.example" not in caplog.text
