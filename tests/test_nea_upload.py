"""The NEA list is replaced whole or not at all, however many parts it comes in."""

import threading
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.routers import admin as admin_router
from app.services.email import EmailMessage
from tests.helpers import signed_in
from tests.test_board import _make_admin


@pytest.fixture
def admin(
    client: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> Iterator[TestClient]:
    admin_router._uploads.clear()
    me = signed_in(client, outbox, "kazimod")
    _make_admin(owner_engine, "kazimod")
    yield me
    admin_router._uploads.clear()


def _send(me: TestClient, csv: str, upload: str = "a", part: int = 0, parts: int = 1) -> Any:
    body = {"csv": csv, "upload": upload, "part": part, "parts": parts}
    return me.post("/api/admin/nea", json=body)


def _names(owner: Engine) -> set[str]:
    with owner.connect() as c:
        return set(c.execute(text("SELECT name FROM nea_agencies")).scalars())


def test_nothing_changes_until_the_last_part(admin: TestClient, owner_engine: Engine) -> None:
    assert _send(admin, "Name\nOld Agency\n").status_code == 200
    r = _send(admin, "Name\nNew One\n", "b", 0, 3)
    assert r.status_code == 200 and r.json()["total"] == 1
    assert _send(admin, "Name\nNew Two\n", "b", 1, 3).status_code == 200
    assert _names(owner_engine) == {"Old Agency"}
    assert _send(admin, "Name\nNew Three\n", "b", 2, 3).json()["total"] == 3
    assert _names(owner_engine) == {"New One", "New Two", "New Three"}


@pytest.mark.parametrize(
    ("upload", "part", "parts"), [("b", 2, 3), ("b", 1, 4), ("c", 1, 3), ("b", 3, 3)]
)
def test_a_part_out_of_place_is_refused_and_the_old_list_stands(
    admin: TestClient, owner_engine: Engine, upload: str, part: int, parts: int
) -> None:
    _send(admin, "Name\nOld Agency\n")
    _send(admin, "Name\nNew One\n", "b", 0, 3)
    r = _send(admin, "Name\nNew Two\n", upload, part, parts)
    assert r.status_code == 409 and "unchanged" in r.json()["detail"]
    assert _names(owner_engine) == {"Old Agency"}


def test_after_a_restart_the_rest_is_refused(admin: TestClient, owner_engine: Engine) -> None:
    _send(admin, "Name\nOld Agency\n")
    _send(admin, "Name\nNew One\n", "b", 0, 2)
    admin_router._uploads.clear()
    assert _send(admin, "Name\nNew Two\n", "b", 1, 2).status_code == 409
    assert _names(owner_engine) == {"Old Agency"}


def test_a_new_upload_replaces_an_unfinished_one(admin: TestClient, owner_engine: Engine) -> None:
    _send(admin, "Name\nGiven Up\n", "a", 0, 2)
    _send(admin, "Name\nKept\n", "b", 0, 1)
    assert _names(owner_engine) == {"Kept"}
    assert _send(admin, "Name\nLate\n", "a", 1, 2).status_code == 409


def test_a_bad_part_changes_nothing_and_can_be_sent_again(
    admin: TestClient, owner_engine: Engine
) -> None:
    _send(admin, "Name\nOld Agency\n")
    _send(admin, "Name\nNew One\n", "b", 0, 2)
    assert _send(admin, "Company\nX\n", "b", 1, 2).status_code == 422
    assert _names(owner_engine) == {"Old Agency"}
    assert _send(admin, "Name\nNew Two\n", "b", 1, 2).status_code == 200
    assert _names(owner_engine) == {"New One", "New Two"}


@pytest.mark.parametrize("csv", ["Name\n", "Name\n   \n", "Name\n!!!\n"])
def test_an_empty_file_does_not_wipe_the_list(
    admin: TestClient, owner_engine: Engine, csv: str
) -> None:
    _send(admin, "Name\nOld Agency\n")
    assert _send(admin, csv).status_code == 422
    assert _names(owner_engine) == {"Old Agency"}


def test_too_many_agencies_change_nothing(
    admin: TestClient, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _send(admin, "Name\nOld Agency\n")
    monkeypatch.setattr(admin_router, "NEA_MAX_ROWS", 2)
    _send(admin, "Name\nA one\nB two\n", "b", 0, 2)
    assert _send(admin, "Name\nC three\n", "b", 1, 2).status_code == 422
    assert _names(owner_engine) == {"Old Agency"}


def test_text_the_database_cannot_hold_changes_nothing(
    admin: TestClient, owner_engine: Engine
) -> None:
    _send(admin, "Name\nOld Agency\n")
    assert _send(admin, "Name\nNul\x00Agency\n").status_code >= 400
    assert _names(owner_engine) == {"Old Agency"}


def test_two_replacements_at_once_leave_one_list(admin: TestClient, owner_engine: Engine) -> None:
    ready = threading.Barrier(4)

    def replace(n: int) -> None:
        rows = "".join(f"Agency {n}x{i}\n" for i in range(200))
        ready.wait()
        _send(admin, f"Name\n{rows}", f"u{n}")

    threads = [threading.Thread(target=replace, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len({name.split("x")[0] for name in _names(owner_engine)}) == 1


def test_a_full_size_list_goes_in(admin: TestClient) -> None:
    for part in range(5):
        rows = "".join(f"Agency {part} {i}\n" for i in range(1000))
        r = _send(admin, f"Name\n{rows}", "big", part, 5)
        assert r.status_code == 200, r.text
    assert r.json()["total"] == 5000


def test_unfinished_uploads_do_not_pile_up() -> None:
    admin_router._uploads.clear()
    body = admin_router.NeaUpload(csv="Name", upload="x", part=0, parts=2)
    for _ in range(50):
        admin_router._add_part(uuid.uuid4(), body, [("Some Agency", "licensed")])
    assert len(admin_router._uploads) <= 20
    admin_router._uploads.clear()
