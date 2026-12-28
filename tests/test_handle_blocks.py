"""A deleted account's handle, kept from others for 12 months if it was seen."""

import threading
import time
import uuid
from collections.abc import Callable
from datetime import date

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.jobs.daily import Counts, purge_handle_blocks, purge_unconfirmed_empty_accounts
from app.models import BoardRole
from app.services.email import EmailMessage
from app.services.handle_blocks import _code, remove_account
from tests.factories import make_board_role, make_user
from tests.helpers import PASSWORD, login, signed_in, token_from

TAKEN = {"detail": "That handle is taken."}


def _browser(client: TestClient) -> TestClient:
    """Another browser on the same site."""
    return TestClient(client.app, base_url=str(client.base_url), headers=dict(client.headers))


def _uid(owner: Engine, handle: str) -> uuid.UUID:
    with owner.connect() as c:
        return uuid.UUID(
            str(
                c.execute(
                    text("SELECT id FROM users WHERE handle = :h"), {"h": handle}
                ).scalar_one()
            )
        )


def _blocks(owner: Engine) -> list[tuple[str, date]]:
    with owner.connect() as c:
        return [(r[0], r[1]) for r in c.execute(text("SELECT * FROM handle_blocks"))]


def _delete(me: TestClient, handle: str, *, posts: bool = False) -> None:
    body = {"confirm_handle": handle, "remove_posts": posts}
    r = me.request("DELETE", "/api/account", json=body)
    assert r.status_code == 204, r.text


def _newcomer(client: TestClient, outbox: list[EmailMessage], name: str) -> TestClient:
    """Signed in and confirmed, with no handle chosen yet."""
    email = f"{name}@example.com"
    client.headers.pop("X-CSRF-Token", None)
    client.post("/api/auth/signup", json={"email": email, "password": PASSWORD})
    client.post("/api/auth/verify-email", json={"token": token_from(outbox[-1])})
    login(client, email)
    return client


def _choose(client: TestClient, handle: str) -> tuple[int, object]:
    r = client.put("/api/account/handle", json={"handle": handle})
    return r.status_code, r.json() if r.status_code != 200 else None


def test_a_handle_seen_on_the_board_is_blocked_for_12_months(
    client: TestClient,
    outbox: list[EmailMessage],
    owner_engine: Engine,
    app_sessions: sessionmaker[Session],
) -> None:
    me = signed_in(client, outbox, "wambui")
    make_board_role(owner_engine, _uid(owner_engine, "wambui"))
    account = me.get("/api/account/export").json()["account"]
    assert account["handle_shown_on_board"] is True
    _delete(me, "wambui")

    [(code, until)] = _blocks(owner_engine)
    assert "wambui" not in code and len(code) == 64
    with owner_engine.connect() as c:
        ends = c.execute(text("SELECT (current_date + interval '12 months')::date")).scalar_one()
    assert until == ends

    other = _newcomer(client, outbox, "second")
    # In any spelling the handle would be kept as, and just like a taken one.
    assert _choose(other, "wambui") == (409, TAKEN)
    assert _choose(other, " WamBui ") == (409, TAKEN)
    make_user(owner_engine, "someone")
    assert _choose(other, "someone") == (409, TAKEN)
    # Nor does someone who has a handle already hear a difference.
    third = signed_in(_browser(client), outbox, "third")
    assert _choose(third, "wambui") == _choose(third, "someone")
    # The refusal kept nothing: another one can still be chosen later.
    assert other.get("/api/auth/me").json()["handle_chosen"] is False

    purge_handle_blocks(app_sessions, Counts())
    assert len(_blocks(owner_engine)) == 1
    with owner_engine.begin() as c:
        c.execute(text("UPDATE handle_blocks SET until = current_date + 1"))
    assert _choose(other, "wambui") == (409, TAKEN)
    with owner_engine.begin() as c:
        c.execute(text("UPDATE handle_blocks SET until = current_date"))
    # Free on the day it ends, whether or not the daily job has been.
    assert _choose(other, "wambui") == (200, None)
    counts = Counts()
    purge_handle_blocks(app_sessions, counts)
    assert counts.handle_blocks_purged == 1 and _blocks(owner_engine) == []


@pytest.mark.parametrize("status,approved", [("flagged", False), ("verified", False)])
def test_a_handle_never_shown_is_free_at_once(
    client: TestClient,
    outbox: list[EmailMessage],
    owner_engine: Engine,
    status: str,
    approved: bool,
) -> None:
    me = signed_in(client, outbox, "otieno")
    # Sent, but never up: refused by the checks, or still waiting for a look.
    make_board_role(owner_engine, _uid(owner_engine, "otieno"), status=status, approved=approved)
    assert me.get("/api/account/export").json()["account"]["handle_shown_on_board"] is False
    _delete(me, "otieno")
    assert _blocks(owner_engine) == []
    assert _choose(_newcomer(client, outbox, "second"), "otieno") == (200, None)


@pytest.mark.parametrize("with_account", [True, False])
def test_posts_already_gone_still_count(
    client: TestClient, outbox: list[EmailMessage], owner_engine: Engine, with_account: bool
) -> None:
    me = signed_in(client, outbox, "njeri")
    role = make_board_role(owner_engine, _uid(owner_engine, "njeri"), approved=False)
    with owner_engine.begin() as c:  # approved later, as a moderator does
        c.execute(text("UPDATE board_roles SET approved_at = now() WHERE id = :r"), {"r": role})
    if not with_account:
        assert me.delete(f"/api/board/{role}").status_code == 204
    _delete(me, "njeri", posts=with_account)
    with owner_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM board_roles")).scalar_one() == 0
    assert _choose(_newcomer(client, outbox, "second"), "njeri") == (409, TAKEN)


def test_the_daily_clean_up_blocks_too(
    owner_engine: Engine, app_sessions: sessionmaker[Session]
) -> None:
    """Whatever deletes an account goes the same way."""
    seen, unseen = make_user(owner_engine, "seen"), make_user(owner_engine, "unseen")
    with owner_engine.begin() as c:
        c.execute(text("UPDATE users SET created_at = now() - interval '31 days'"))
        c.execute(text("UPDATE users SET handle_shown = true WHERE id = :u"), {"u": seen})
    key = SecretStr("k")
    counts = Counts()
    purge_unconfirmed_empty_accounts(app_sessions, counts, key)
    assert counts.unconfirmed_accounts_deleted == 2, unseen
    assert [code for code, _ in _blocks(owner_engine)] == [_code("seen", key)]


def test_a_block_that_ran_out_starts_again(
    client: TestClient, outbox: list[EmailMessage], owner_engine: Engine, settings: Settings
) -> None:
    code = _code("akinyi", settings.secret_key)
    with owner_engine.begin() as c:
        c.execute(text("INSERT INTO handle_blocks VALUES (:c, current_date)"), {"c": code})
    me = signed_in(client, outbox, "akinyi")
    make_board_role(owner_engine, _uid(owner_engine, "akinyi"))
    _delete(me, "akinyi")
    [(kept, until)] = _blocks(owner_engine)
    assert kept == code and until > date.today()


def test_two_people_choosing_at_once(
    client: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    """While the account goes: neither gets the handle. When it is free: one does."""
    me = signed_in(_browser(client), outbox, "kamau")
    make_board_role(owner_engine, _uid(owner_engine, "kamau"))
    people = [_newcomer(_browser(client), outbox, name) for name in ("first", "second")]

    def together(handle: str, *also: Callable[[], None]) -> list[tuple[int, object]]:
        answers: list[tuple[int, object]] = []
        start = threading.Barrier(len(people) + len(also))

        def choose(who: TestClient) -> None:
            start.wait()
            answers.append(_choose(who, handle))

        def run(what: Callable[[], None]) -> None:
            start.wait()
            what()

        threads = [threading.Thread(target=choose, args=(p,)) for p in people]
        threads += [threading.Thread(target=run, args=(a,)) for a in also]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        return answers

    assert together("kamau", lambda: _delete(me, "kamau")) == [(409, TAKEN)] * 2
    assert len(_blocks(owner_engine)) == 1
    assert sorted(code for code, _ in together("mumbi")) == [200, 409]


def test_choosing_waits_for_a_deletion_in_progress(
    client: TestClient,
    outbox: list[EmailMessage],
    owner_engine: Engine,
    settings: Settings,
) -> None:
    signed_in(_browser(client), outbox, "chege")
    other = _newcomer(_browser(client), outbox, "second")
    answers: list[tuple[int, object]] = []
    thread = threading.Thread(target=lambda: answers.append(_choose(other, "chege")))
    with owner_engine.begin() as c:
        c.execute(text("DELETE FROM users WHERE handle = 'chege'"))
        c.execute(
            text("INSERT INTO handle_blocks VALUES (:c, current_date + 30)"),
            {"c": _code("chege", settings.secret_key)},
        )
        thread.start()
        thread.join(0.7)
        assert answers == []  # held until the deletion is done
    thread.join()
    assert answers == [(409, TAKEN)]


def test_a_first_approval_while_the_poster_leaves(
    client: TestClient,
    outbox: list[EmailMessage],
    owner_engine: Engine,
    app_sessions: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both need the post and its poster; neither may stop the other."""
    from app.routers import admin

    moderator = signed_in(client, outbox, "wairimu")
    with owner_engine.begin() as c:
        c.execute(text("UPDATE users SET is_admin = true"))
    poster = make_user(owner_engine, "poster")
    role = make_board_role(owner_engine, poster, approved=False)
    locked, deleting = threading.Event(), threading.Event()
    original = admin._role

    def slow(db: Session, role_id: uuid.UUID) -> BoardRole:
        found = original(db, role_id)
        locked.set()
        deleting.wait(5)
        time.sleep(0.5)  # by now the deletion waits for one of the two rows
        return found

    monkeypatch.setattr(admin, "_role", slow)
    answers: list[int] = []
    approving = threading.Thread(
        target=lambda: answers.append(
            moderator.post(f"/api/admin/board/{role}/approve").status_code
        )
    )
    approving.start()
    assert locked.wait(5)
    with app_sessions() as db, db.begin():
        deleting.set()
        assert remove_account(db, poster, SecretStr("k"))
    approving.join()
    assert answers == [200]
    # It went up just before the account did: the handle counts as seen.
    assert len(_blocks(owner_engine)) == 1


def test_the_app_role_sees_one_block_and_cannot_lift_it(
    owner_engine: Engine, app_sessions: sessionmaker[Session]
) -> None:
    a, b = "a" * 64, "b" * 64
    with owner_engine.begin() as c:
        c.execute(
            text("INSERT INTO handle_blocks VALUES (:a, current_date + 9), (:b, current_date + 9)"),
            {"a": a, "b": b},
        )
    present = text("SELECT set_config('app.handle_code', :a, true)")
    with app_sessions() as db:
        assert db.execute(text("SELECT count(*) FROM handle_blocks")).scalar_one() == 0
        db.execute(present, {"a": a})
        assert db.execute(text("SELECT code FROM handle_blocks")).scalars().all() == [a]
        gone = db.execute(text("DELETE FROM handle_blocks RETURNING code")).all()
        assert gone == []
    for refused in (
        "UPDATE handle_blocks SET until = current_date",
        "INSERT INTO handle_blocks VALUES (repeat('c', 64), current_date + 9)",
        "UPDATE users SET handle_shown = false",
    ):
        with app_sessions() as db, pytest.raises(DBAPIError):
            db.execute(text(refused))


def test_two_choices_at_once_do_not_tell_blocked_from_taken(
    client: TestClient,
    outbox: list[EmailMessage],
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The one that lost already has a handle, like anyone who asks later."""
    from app.routers import account

    me = signed_in(client, outbox, "wambui")
    make_board_role(owner_engine, _uid(owner_engine, "wambui"))
    _delete(me, "wambui")
    other = _newcomer(client, outbox, "second")

    def meanwhile(handle: str) -> bool:
        with owner_engine.begin() as c:
            c.execute(text("UPDATE users SET handle = 'first' WHERE handle = :h"), {"h": handle})
        return True

    monkeypatch.setattr(account, "is_placeholder", meanwhile)
    assert _choose(other, "wambui") == (409, {"detail": "Your handle is already chosen."})


def test_the_code_stays_the_same_from_one_release_to_the_next() -> None:
    """Made in another way, it would free every handle blocked before."""
    assert _code("wambui", SecretStr("a-test-key")).startswith("d8569d0510")


def test_the_code_needs_the_key_and_its_purpose() -> None:
    assert _code("wambui", SecretStr("one")) != _code("wambui", SecretStr("two"))
    assert _code("Wambui", SecretStr("one")) == _code("wambui", SecretStr("one"))
