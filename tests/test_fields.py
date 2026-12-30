"""One rule for a date and one for a link, wherever they are sent."""

from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import TypeAdapter, ValidationError
from sqlalchemy import Engine

from app.fields import Day, whole_link
from app.services.digest import today_eat
from app.services.verify import parse_link
from tests.test_board_edit import _edit, _posted
from tests.test_board_edit import admin as admin

ROLE = {"role_title": "Engineer", "company_name": "Acme"}
POST = {"title": "Analyst", "company_name": "Tausi", "job_url": "https://www.tausi.co.ke/j/9"}
LINK = "https://jobs.acme.example/roles/1"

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


GAPS = {
    "space": "https://jobs.acme.example/roles/1 Apply now",
    "in the name": "https://jobs.acme .example/1",
    "line break": "https://jobs.acme.example/\n1",
    "tab": "https://jobs.acme\t.example/1",
    "no-break space": "https://jobs.acme.example/a\u00a0b",
    "wide space": "https://jobs.acme.example/a\u3000b",
    "zero width": "https://jobs.acme.example/a\u200bb",
    "turns the reading order": "https://jobs.acme.example/\u202egpj.exe",
    "nothing (NUL)": "https://jobs.acme.example/a\x00",
}
gaps = pytest.mark.parametrize("url", GAPS.values(), ids=GAPS.keys())


@gaps
def test_a_link_with_a_gap_is_none(url: str) -> None:
    assert parse_link(url) is None
    with pytest.raises(ValueError, match="Paste only the link"):
        whole_link(url)


@pytest.mark.parametrize(
    "url",
    [LINK, "https://jobs.acme.example/My%20Job?q=a+b", "https://jobs.acme.example/kazi/mhasibu-ā"],
)
def test_an_ordinary_link_is_kept_as_it_is(url: str) -> None:
    assert whole_link(f" {url}\n") == url
    assert parse_link(f" {url}\n") == parse_link(url) is not None


def _refused(r: Any, field: str, says: str) -> None:
    assert r.status_code == 422, r.text
    assert [(e["loc"][-1], says in e["msg"]) for e in r.json()["detail"]] == [(field, True)]


@gaps
def test_every_form_with_a_link_refuses_it(
    admin: TestClient, owner_engine: Engine, url: str
) -> None:
    says = "Paste only the link"
    role = _posted(admin)
    app = admin.post("/api/applications", json={**ROLE, "job_url": LINK}).json()
    _refused(admin.post("/api/applications", json={**ROLE, "job_url": url}), "job_url", says)
    _refused(admin.patch(f"/api/applications/{app['id']}", json={"job_url": url}), "job_url", says)
    _refused(admin.post("/api/board", json={**POST, "job_url": url}), "job_url", says)
    _refused(_edit(admin, role, job_url=url), "job_url", says)
    _refused(admin.post("/api/check", json={"url": url}), "url", says)
    assert admin.get("/api/applications").json()["items"][0]["job_url"] == LINK


@pytest.mark.parametrize("url", ["https://[", "https://@", "https://:443/x", "jobs.acme.example/1"])
def test_what_has_no_site_in_it_is_refused_in_words(admin: TestClient, url: str) -> None:
    r = admin.post("/api/applications", json={**ROLE, "job_url": url})
    _refused(r, "job_url", "Use a full link starting with https://")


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


def test_the_applied_date_is_never_ahead(admin: TestClient) -> None:
    today = today_eat()
    ahead, says = (today + timedelta(days=1)).isoformat(), f"today is {today.isoformat()} in Kenya"
    body = {**ROLE, "stage": "applied", "applied_on": ahead}
    _refused(admin.post("/api/applications", json=body), "applied_on", says)
    app = admin.post("/api/applications", json={**body, "applied_on": today.isoformat()}).json()
    assert app["applied_on"] == today.isoformat()
    change = {"applied_on": ahead, "notes": "x"}
    _refused(admin.patch(f"/api/applications/{app['id']}", json=change), "applied_on", says)
    assert admin.get(f"/api/applications/{app['id']}").json() == app


def test_a_date_ahead_from_before_the_rule_stops_no_other_change(
    admin: TestClient, owner_engine: Engine
) -> None:
    app = admin.post("/api/applications", json=ROLE).json()
    with owner_engine.begin() as c:
        c.exec_driver_sql("UPDATE applications SET applied_on = '2099-01-01'")
    r = admin.patch(f"/api/applications/{app['id']}", json={"notes": "Called"})
    assert (r.status_code, r.json()["applied_on"]) == (200, "2099-01-01")
