"""One rule for a date, wherever it is sent."""

from collections.abc import Callable
from datetime import date, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import TypeAdapter, ValidationError

from app.fields import Day
from tests.test_board_edit import _edit, _posted
from tests.test_board_edit import admin as admin

ROLE = {"role_title": "Engineer", "company_name": "Acme"}
POST = {"title": "Analyst", "company_name": "Tausi", "job_url": "https://www.tausi.co.ke/j/9"}

# Midnights in seconds and milliseconds since 1970, which a date can be read from.
NO_DATES = [
    *(0, 1893456000, "1893456000", 1893456000000, 1893456000.0, True, "2030-01-01T00:00:00"),
    *("2030-1-1", " 2030-01-01", "2030-02-30", "\uff12\uff10\uff13\uff10-01-01", ""),
]


@pytest.mark.parametrize("value", [*NO_DATES, datetime(2030, 1, 1)])
def test_only_a_date_as_written_is_a_date(value: object) -> None:
    with pytest.raises(ValidationError):
        TypeAdapter(Day).validate_python(value)


def test_a_written_or_a_read_date_is_one() -> None:
    day = TypeAdapter(Day)
    assert day.validate_python("2030-01-31") == date(2030, 1, 31)
    assert day.validate_python(date(2030, 1, 31)) == date(2030, 1, 31)
    # What an AI app or a form is told to send stays the same.
    assert day.json_schema() == {"type": "string", "format": "date"}


@pytest.mark.parametrize("value", NO_DATES)
def test_every_form_with_a_date_refuses_what_is_none(admin: TestClient, value: object) -> None:
    role = _posted(admin)
    app = admin.post("/api/applications", json={**ROLE, "deadline": "2030-01-01"}).json()
    sends: list[tuple[str, Callable[[], Any]]] = [
        ("deadline", lambda: admin.post("/api/applications", json={**ROLE, "deadline": value})),
        ("applied_on", lambda: admin.post("/api/applications", json={**ROLE, "applied_on": value})),
        (
            "deadline",
            lambda: admin.patch(f"/api/applications/{app['id']}", json={"deadline": value}),
        ),
        ("deadline", lambda: admin.post("/api/board", json={**POST, "deadline": value})),
        ("deadline", lambda: _edit(admin, role, deadline=value)),
    ]
    for field, send in sends:
        r = send()
        assert r.status_code == 422, r.text
        assert {e["loc"][-1] for e in r.json()["detail"]} == {field}
    listed = admin.get("/api/applications").json()
    assert [a["deadline"] for a in listed["items"]] == ["2030-01-01"]
