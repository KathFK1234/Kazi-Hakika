"""The applied date and the link, in add_application and update_application."""

import uuid
from datetime import UTC, date, datetime, timedelta, tzinfo
from typing import Any, Self

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from app.mcp.server import run_tool
from app.mcp.tools import TOOLS, ToolContext
from app.services import digest
from app.services.digest import today_eat
from app.services.email import EmailMessage
from app.services.oauth import Access
from tests.factories import make_application
from tests.test_assistant_private import JOB, Tab
from tests.test_assistant_private import anon as anon
from tests.test_assistant_private import other as other
from tests.test_assistant_private import site as site
from tests.test_assistant_private import tab as tab
from tests.test_board import fake_fetcher
from tests.test_mcp import Caller, _someone_else, _uid
from tests.test_mcp import ai as ai
from tests.test_mcp import me as me

PAST = "2026-01-05"
LINK = "https://jobs.acme.example/roles/1"


def _today() -> str:
    return today_eat().isoformat()


def _tomorrow() -> str:
    return (today_eat() + timedelta(days=1)).isoformat()


def _add(ai: Caller, **more: Any) -> dict[str, Any]:
    return dict(ai.call("add_application", **{**JOB, **more})["application"])


def _change(ai: Caller, app: dict[str, Any], **changes: Any) -> dict[str, Any]:
    r = ai.call("update_application", application_id=app["id"], **changes)
    return dict(r["application"])


def _stored(me: TestClient, app: dict[str, Any]) -> dict[str, Any]:
    return dict(me.get(f"/api/applications/{app['id']}").json())


# --- adding -------------------------------------------------------------------


@pytest.mark.parametrize("stage", ["saved", "applied", "interview"])
def test_a_date_that_is_sent_wins(ai: Caller, me: TestClient, stage: str) -> None:
    app = _add(ai, stage=stage, applied_on=PAST)
    assert app["applied_on"] == _stored(me, app)["applied_on"] == PAST


@pytest.mark.parametrize("none", [{}, {"applied_on": None}])
def test_added_as_applied_without_a_date_gets_today(ai: Caller, none: dict[str, None]) -> None:
    assert _add(ai, stage="applied", **none)["applied_on"] == _today()


def test_added_as_saved_without_a_date_has_none(ai: Caller) -> None:
    assert _add(ai)["applied_on"] is None


def test_today_itself_is_fine(ai: Caller) -> None:
    app = _add(ai, stage="applied", applied_on=_today())
    assert app["applied_on"] == _today()
    assert _change(ai, _add(ai), applied_on=_today())["applied_on"] == _today()


def test_a_future_date_adds_nothing(ai: Caller) -> None:
    said = ai.fails("add_application", **JOB, stage="applied", applied_on=_tomorrow())
    assert said.startswith("Check these and try again.")
    assert f"can't be in the future: today is {_today()} in Kenya" in said
    assert ai.call("list_applications")["total"] == 0


@pytest.mark.parametrize(
    "bad",
    [
        "yesterday", "", "29/12/2026", "2026-02-30", "1800-01-01", "2026-01-05T00:00:00",
        # Midnights in seconds since 1970, which a date can be read from.
        0, 1735430400, "1735430400", 1735430400000, True,
    ],
)  # fmt: skip
def test_what_is_no_date_is_refused_by_both(ai: Caller, bad: object) -> None:
    assert "applied_on" in ai.fails("add_application", **JOB, applied_on=bad)
    app = _add(ai, applied_on=PAST)
    said = ai.fails("update_application", application_id=app["id"], applied_on=bad, notes="x")
    assert "applied_on" in said
    listed = ai.call("list_applications")
    assert [a["applied_on"] for a in listed["applications"]] == [PAST]


def test_it_is_kenyas_day_also_just_after_midnight_there(
    ai: Caller, monkeypatch: pytest.MonkeyPatch
) -> None:
    """22:30 in UTC is 01:30 the next day in Kenya: the default and the check agree."""

    class Night(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> Self:
            return cls(2026, 12, 29, 22, 30, tzinfo=UTC).astimezone(tz)

    monkeypatch.setattr(digest, "datetime", Night)
    assert today_eat() == date(2026, 12, 30)
    assert _add(ai, stage="applied")["applied_on"] == "2026-12-30"
    assert _add(ai, stage="applied", applied_on="2026-12-30")["applied_on"] == "2026-12-30"
    assert "2026-12-30" in ai.fails("add_application", **JOB, applied_on="2026-12-31")


@pytest.mark.parametrize("bad", ["2027-01-31T00:00:00", 0, 1893456000, "1893456000", True])
def test_the_deadline_too_is_a_date_as_written(ai: Caller, me: TestClient, bad: object) -> None:
    assert "deadline" in ai.fails("add_application", **JOB, deadline=bad)
    app = _add(ai, deadline="2030-01-01")
    said = ai.fails("update_application", application_id=app["id"], deadline=bad)
    assert "deadline: Use a date like" in said
    assert _stored(me, app)["deadline"] == "2030-01-01"


# --- updating -----------------------------------------------------------------


def test_the_date_is_changed_and_cleared(ai: Caller, me: TestClient) -> None:
    app = _add(ai, stage="applied")
    assert _change(ai, app, applied_on=PAST)["applied_on"] == PAST
    assert _change(ai, app, applied_on=None)["applied_on"] is None
    assert _stored(me, app)["applied_on"] is None


def test_the_link_is_changed_and_cleared(ai: Caller, me: TestClient) -> None:
    app = _add(ai)
    assert _change(ai, app, job_url=f"  {LINK} ")["job_url"] == LINK
    assert _change(ai, app, job_url=None)["job_url"] is None
    assert _stored(me, app)["job_url"] is None


@pytest.mark.parametrize(
    "bad",
    [
        {"applied_on": "TOMORROW"},
        {"job_url": "javascript:alert(1)"},
        {"job_url": "jobs.acme.example/1"},
        {"job_url": "data:text/html,SECRET"},
        {"job_url": "https://jobs.acme.example/1 SECRET"},
        {"job_url": "https://a.example/" + "x" * 2048},
    ],
)
def test_what_is_refused_changes_nothing_sent_with_it(
    ai: Caller, me: TestClient, bad: dict[str, str]
) -> None:
    app = _add(ai, applied_on=PAST, job_url=LINK, notes="Ask Wanjiru")
    before = _stored(me, app)
    sent = {k: _tomorrow() if v == "TOMORROW" else v for k, v in bad.items()}
    said = ai.fails(
        "update_application", application_id=app["id"], stage="offer", notes="gone", **sent
    )
    assert bad.get("job_url", "SECRET") not in said
    assert _stored(me, app) == before  # its stage history too
    if "job_url" in bad:
        # As on the site's own form.
        r = me.patch(f"/api/applications/{app['id']}", json=bad)
        assert r.status_code == 422
        ai.fails("add_application", **JOB, **bad)
        assert ai.call("list_applications")["total"] == 1


def test_an_empty_link_clears_it_as_on_the_form(ai: Caller, me: TestClient) -> None:
    app = _add(ai, job_url=LINK)
    assert _change(ai, app, job_url="")["job_url"] is None
    _change(ai, app, job_url=LINK)
    assert (
        me.patch(f"/api/applications/{app['id']}", json={"job_url": ""}).json()["job_url"] is None
    )


def test_nothing_sent_names_the_new_fields(ai: Caller) -> None:
    said = ai.fails("update_application", application_id=_add(ai)["id"])
    assert "applied_on" in said and "job_url" in said


def test_left_out_both_stay(ai: Caller) -> None:
    app = _add(ai, applied_on=PAST, job_url=LINK)
    changed = _change(ai, app, notes="Called them")
    assert (changed["applied_on"], changed["job_url"]) == (PAST, LINK)


@pytest.mark.parametrize(
    ("had", "sent", "has"),
    [
        (None, {}, "TODAY"),
        (None, {"applied_on": PAST}, PAST),
        (PAST, {}, PAST),
        (PAST, {"applied_on": "2026-02-02"}, "2026-02-02"),
        # As on the site's own form: cleared on purpose, it stays empty.
        (None, {"applied_on": None}, None),
    ],
)
def test_moving_to_applied(
    ai: Caller, had: str | None, sent: dict[str, Any], has: str | None
) -> None:
    app = _add(ai, applied_on=had)
    moved = _change(ai, app, stage="applied", **sent)
    assert moved["applied_on"] == (_today() if has == "TODAY" else has)


# --- whose, and with what permission --------------------------------------------


NEW: list[dict[str, Any]] = [{"applied_on": PAST}, {"job_url": LINK}, {"job_url": None}]


@pytest.mark.parametrize("change", NEW)
def test_not_on_someone_elses_role(
    connector: TestClient,
    ai: Caller,
    outbox: list[EmailMessage],
    owner_engine: Engine,
    change: dict[str, Any],
) -> None:
    person = _someone_else(connector, outbox)
    theirs = str(make_application(owner_engine, _uid(person), "Secret role", today_eat()))
    before = person.get(f"/api/applications/{theirs}").json()
    assert "not found" in ai.fails("update_application", application_id=theirs, **change)
    assert person.get(f"/api/applications/{theirs}").json() == before


def test_not_with_permission_only_to_read(me: TestClient, ai: Caller) -> None:
    app = _add(ai)
    uid = _uid(me)
    state = me.app.state  # type: ignore[attr-defined]
    ctx = ToolContext(state.sessionmaker, fake_fetcher(), state.limiter, uid)
    read = Access(uid, uuid.uuid4(), frozenset({"tracker:read"}))
    for name, args in (
        ("add_application", {**JOB, "applied_on": PAST}),
        ("update_application", {"application_id": app["id"], "applied_on": PAST, "job_url": LINK}),
    ):
        assert run_tool(TOOLS[name], ctx, read, args).is_error
    assert ai.call("list_applications")["total"] == 1
    assert (_stored(me, app)["applied_on"], _stored(me, app)["job_url"]) == (None, None)


# --- the chat on the tracker: the same tools, once per approved call ---------------


def test_in_the_chat_a_repeated_call_changes_it_once(tab: Tab) -> None:
    key = uuid.uuid4().hex
    add = {**JOB, "stage": "applied", "applied_on": PAST}
    first = tab.call("add_application", key, **add)
    assert first["application"]["applied_on"] == PAST
    assert tab.call("add_application", key, **add) == first
    assert len(tab.tracked()) == 1
    # Another date, or another link, under the same key is another change.
    assert "another change" in tab.fails("add_application", key, **{**add, "applied_on": None})

    app, key = first["application"], uuid.uuid4().hex
    change = {"application_id": app["id"], "applied_on": "2026-02-02", "job_url": LINK}
    changed = tab.call("update_application", key, **change)["application"]
    assert (changed["applied_on"], changed["job_url"]) == ("2026-02-02", LINK)
    tab.call("update_application", uuid.uuid4().hex, application_id=app["id"], applied_on=None)
    assert tab.call("update_application", key, **change)["application"]["applied_on"] is None
    other_link = {**change, "job_url": LINK + "2"}
    assert "another change" in tab.fails("update_application", key, **other_link)


def test_in_the_chat_a_future_date_leaves_the_key_free(tab: Tab) -> None:
    key = uuid.uuid4().hex
    assert "future" in tab.fails("add_application", key, **JOB, applied_on=_tomorrow())
    assert tab.tracked() == []
    tab.call("add_application", key, **JOB, applied_on=_today())
    app = tab.tracked()[0]
    key = uuid.uuid4().hex
    change = {"application_id": app["id"], "notes": "x"}
    assert "future" in tab.fails("update_application", key, **change, applied_on=_tomorrow())
    assert tab.tracked()[0] == app


def test_in_the_chat_not_on_someone_elses_role(tab: Tab, other: Tab) -> None:
    mine = tab.add(applied_on=PAST, job_url=LINK)
    for change in NEW:
        key = uuid.uuid4().hex
        said = other.fails("update_application", key, application_id=mine["id"], **change)
        assert said == "Application not found."
    assert tab.call("get_application", application_id=mine["id"])["application"] == mine
