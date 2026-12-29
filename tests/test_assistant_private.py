"""/api/assistant/mcp: the chat on the tracker, for the person signed in."""

import json
import threading
import uuid
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db import set_session_user
from app.jobs import daily
from app.main import create_app
from app.mcp import assistant
from app.mcp.assistant import KEY_META, MAX_RESULT_BYTES, PRIVATE_PATH
from app.mcp.endpoint import REQUESTS_PER_USER
from app.mcp.tools import CALLS_PER_USER
from app.services.digest import today_eat
from app.services.email import EmailMessage, Mailer
from app.services.ratelimit import Limit
from tests.conftest import make_settings
from tests.factories import make_board_role
from tests.helpers import signed_in
from tests.test_assistant import HEADERS
from tests.test_board import SCAM_TEXT, fake_fetcher

TOOLS = {
    "list_applications", "get_application", "upcoming_deadlines", "add_application",
    "update_application", "search_board", "check_job",
}  # fmt: skip
JOB = {"role_title": "Data Analyst", "company_name": "Acme"}


class Tab:
    """The tracker open in one person's browser."""

    def __init__(self, http: TestClient) -> None:
        self.http = http

    def post(self, body: Any, **headers: str) -> Any:
        return self.http.post(PRIVATE_PATH, json=body, headers={**HEADERS, **headers})

    def rpc(self, method: str, params: dict[str, Any] | None = None, **headers: str) -> Any:
        body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
        return self.post(body, **headers)

    def result(self, name: str, key: str | None = None, **arguments: Any) -> dict[str, Any]:
        meta = {"_meta": {KEY_META: key}} if key is not None else {}
        r = self.rpc("tools/call", {"name": name, "arguments": arguments, **meta})
        assert r.status_code == 200, r.text
        return dict(r.json()["result"])

    def call(self, name: str, key: str | None = None, **arguments: Any) -> dict[str, Any]:
        result = self.result(name, key, **arguments)
        assert not result.get("isError"), result
        assert len(result["content"][0]["text"].encode()) <= MAX_RESULT_BYTES
        return dict(json.loads(result["content"][0]["text"]))

    def fails(self, name: str, key: str | None = None, **arguments: Any) -> str:
        result = self.result(name, key, **arguments)
        assert result["isError"] is True, result
        return str(result["content"][0]["text"])

    def add(self, **more: Any) -> dict[str, Any]:
        return dict(
            self.call("add_application", uuid.uuid4().hex, **{**JOB, **more})["application"]
        )

    def tracked(self) -> list[dict[str, Any]]:
        return list(self.http.get("/api/applications").json()["items"])


@pytest.fixture
def site(
    settings: Settings, app_sessions: sessionmaker[Session], outbox: list[EmailMessage]
) -> Any:
    on = settings.model_copy(update={"assistant_enabled": True, "assistant_tracker_enabled": True})
    app = create_app(on)
    app.state.mailer = Mailer(app_sessions, on, outbox.append)
    app.state.sessionmaker = app_sessions
    app.state.fetcher = fake_fetcher()
    return app


@pytest.fixture
def anon(site: Any) -> Iterator[TestClient]:
    with TestClient(site, base_url="http://localhost:8000") as http:
        yield http


@pytest.fixture
def tab(anon: TestClient, outbox: list[EmailMessage]) -> Tab:
    return Tab(signed_in(anon, outbox, "asha"))


@pytest.fixture
def other(site: Any, anon: TestClient, outbox: list[EmailMessage]) -> Tab:
    http = TestClient(site, base_url="http://localhost:8000")
    return Tab(signed_in(http, outbox, "brian"))


# --- who gets in --------------------------------------------------------------


def test_it_does_not_exist_while_the_chat_is_off(
    client: TestClient, outbox: list[EmailMessage]
) -> None:
    signed_in(client, outbox, "asha")
    assert client.post(PRIVATE_PATH, json={}).status_code in (404, 405)


@pytest.mark.parametrize(("chat", "tracker"), [(True, False), (True, ""), (False, True)])
def test_it_has_a_switch_of_its_own(settings: Settings, chat: bool, tracker: bool | str) -> None:
    assert make_settings().assistant_tracker_enabled is False
    given = make_settings(assistant_enabled=chat, assistant_tracker_enabled=tracker)
    with TestClient(create_app(given), base_url="http://localhost:8000") as http:
        features = http.get("/api/meta").json()["features"]
        assert (features["assistant"], features["assistant_tracker"]) == (chat, False)
        assert http.post(PRIVATE_PATH, json={}).status_code in (404, 405)


def test_only_someone_signed_in(anon: TestClient) -> None:
    r = anon.post(PRIVATE_PATH, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert (r.status_code, r.json()["error"]["message"]) == (401, "Please sign in.")
    # Not the connector's way in, and nothing that starts an OAuth sign-in.
    assert "www-authenticate" not in r.headers


@pytest.mark.parametrize("token", ["", "wrong"])
def test_only_with_the_csrf_token(tab: Tab, token: str) -> None:
    r = tab.rpc("tools/list", None, **{"X-CSRF-Token": token})
    assert (r.status_code, r.json()["error"]["message"]) == (403, "CSRF check failed.")


def test_not_from_another_site(tab: Tab) -> None:
    assert tab.rpc("tools/list", Origin="https://evil.example").status_code == 403


def test_signing_out_ends_it(tab: Tab) -> None:
    assert tab.rpc("tools/list").status_code == 200
    assert tab.http.post("/api/auth/logout").status_code == 204
    assert tab.rpc("tools/list").status_code == 401


def test_get_and_delete_are_refused(tab: Tab) -> None:
    assert tab.http.get(PRIVATE_PATH).status_code == 405
    assert tab.http.delete(PRIVATE_PATH).status_code == 405


# --- the tools ----------------------------------------------------------------


def test_the_seven_tools_and_which_of_them_change_something(tab: Tab) -> None:
    listed = {t["name"]: t for t in tab.rpc("tools/list").json()["result"]["tools"]}
    assert set(listed) == TOOLS
    writes = {n for n, t in listed.items() if not t["annotations"]["readOnlyHint"]}
    assert writes == {"add_application", "update_application"}
    for tool in listed.values():
        for name, field in tool["inputSchema"]["properties"].items():
            assert len(field.get("description", "")) > 5, f"{tool['name']}.{name}"
    for name in ("share_role_to_board", "get_direction", "add_entry", "suggest_map_nodes"):
        assert "error" in tab.rpc("tools/call", {"name": name, "arguments": {}}).json()


def test_reading_the_tracker(tab: Tab) -> None:
    due = (today_eat() + timedelta(days=3)).isoformat()
    app = tab.add(deadline=due, job_url="https://jobs.acme.example/roles/1", notes="Ask Wanjiru")
    listed = tab.call("list_applications")
    assert "notice" in listed
    assert [a["id"] for a in listed["applications"]] == [app["id"]]
    assert "notes" not in listed["applications"][0]
    assert tab.call("get_application", application_id=app["id"])["application"] == app
    assert app["notes"] == "Ask Wanjiru"
    assert tab.call("upcoming_deadlines")["total"] == 1
    assert tab.call("upcoming_deadlines", days=2)["total"] == 0


def test_nothing_found_is_said_in_words(tab: Tab) -> None:
    assert tab.call("list_applications")["message"] == "The tracker is empty."
    assert "deadline" in tab.call("upcoming_deadlines")["message"]
    tab.add()
    assert "message" not in tab.call("list_applications")
    for none in ({"stage": ["offer"]}, {"due_within_days": 3}):
        found = tab.call("list_applications", **none)
        assert found["message"] == "No role in the tracker matches this."
        assert found["applications"] == [] and found["total"] == 0


def test_only_the_job_link_can_become_a_link(tab: Tab) -> None:
    app = tab.add(
        role_title="https://evil.example/pay",
        notes="https://evil.example/notes",
        job_url="https://jobs.acme.example/roles/1",
    )
    assert app["role_title"] == '"https://evil.example/pay"'
    assert app["notes"] == '"https://evil.example/notes"'
    assert app["job_url"] == "https://jobs.acme.example/roles/1"
    # What is stored is what was sent.
    assert tab.tracked()[0]["role_title"] == "https://evil.example/pay"


def test_a_long_list_stops_where_the_answer_is_full(tab: Tab) -> None:
    due = today_eat().isoformat()
    for i in range(12):
        tab.add(role_title=f"Role {i}", job_url="https://a.example/" + "x" * 2000, deadline=due)
    seen: list[str] = []
    offset: int | None = 0
    while offset is not None:
        page = tab.call("list_applications", offset=offset)
        assert page["applications"]
        seen += [a["id"] for a in page["applications"]]
        offset = page["next_offset"]
    assert len(seen) == len(set(seen)) == 12
    soon = tab.call("upcoming_deadlines")
    assert len(soon["applications"]) < soon["total"] == 12
    assert "list_applications" in soon["message"]


def test_the_longest_notes_and_history_still_fit(tab: Tab) -> None:
    app = tab.add(notes="n" * 5000, job_url="https://a.example/" + "x" * 2000)
    for i in range(60):
        stage = ("applied", "saved")[i % 2]
        tab.http.patch(f"/api/applications/{app['id']}", json={"stage": stage})
    shown = tab.call("get_application", application_id=app["id"])["application"]
    assert shown["notes"] == "n" * 5000
    assert len(shown["events"]) == 20
    assert shown["events"][-1]["to_stage"] == "saved"


def test_the_board_and_the_checks_are_there_too(tab: Tab, owner_engine: Engine) -> None:
    make_board_role(owner_engine, None, title="Data Analyst")
    assert tab.call("search_board")["total"] == 1
    checked = tab.call("check_job", url="https://pay.example/apply", text=SCAM_TEXT)
    assert (checked["verdict"], checked["checked_site"]) == ("flagged", "pay.example")


# --- one person's rows --------------------------------------------------------


def test_nobody_reads_or_changes_anyone_elses_rows(tab: Tab, other: Tab) -> None:
    mine = tab.add(notes="private")
    assert other.call("list_applications")["applications"] == []
    assert other.call("upcoming_deadlines", days=365)["applications"] == []
    assert other.fails("get_application", application_id=mine["id"]) == "Application not found."
    key = uuid.uuid4().hex
    said = other.fails("update_application", key, application_id=mine["id"], notes="mine now")
    assert said == "Application not found."
    assert tab.call("get_application", application_id=mine["id"])["application"] == mine


def test_the_same_key_from_two_people_is_two_calls(tab: Tab, other: Tab) -> None:
    key = uuid.uuid4().hex
    a = tab.call("add_application", key, **JOB)["application"]
    b = other.call("add_application", key, **JOB)["application"]
    assert a["id"] != b["id"]
    assert (len(tab.tracked()), len(other.tracked())) == (1, 1)


def test_the_database_itself_keeps_the_records_apart(
    tab: Tab, other: Tab, app_sessions: sessionmaker[Session], owner_engine: Engine
) -> None:
    tab.add()
    with owner_engine.connect() as c:
        ids: dict[str, uuid.UUID] = dict(c.execute(text("SELECT handle, id FROM users")).all())
    count = text("SELECT count(*) FROM assistant_writes")
    for who, sees in ((ids["asha"], 1), (ids["brian"], 0), (None, 0)):
        with app_sessions() as db:
            set_session_user(db, who)
            assert db.scalar(count) == sees


# --- one approved call, one change ---------------------------------------------


@pytest.mark.parametrize("name", ["add_application", "update_application"])
def test_a_change_without_its_key_is_refused(tab: Tab, name: str) -> None:
    app = tab.add()
    arguments = JOB if name == "add_application" else {"application_id": app["id"], "notes": "x"}
    assert tab.fails(name, **arguments).startswith("Nothing was changed")
    assert tab.fails(name, "", **arguments).startswith("Nothing was changed")
    assert len(tab.tracked()) == 1


def test_a_repeated_add_returns_the_first_one(tab: Tab) -> None:
    key = uuid.uuid4().hex
    first = tab.call("add_application", key, **JOB)
    assert tab.call("add_application", key, **JOB) == first
    assert len(tab.tracked()) == 1


def test_a_repeated_update_does_not_undo_what_came_after(tab: Tab) -> None:
    app = tab.add()
    key = uuid.uuid4().hex
    change = {"application_id": app["id"], "stage": "applied"}
    assert tab.call("update_application", key, **change)["application"]["stage"] == "applied"
    later = {"application_id": app["id"], "stage": "interview"}
    tab.call("update_application", uuid.uuid4().hex, **later)
    assert tab.call("update_application", key, **change)["application"]["stage"] == "interview"
    events = tab.call("get_application", application_id=app["id"])["application"]["events"]
    assert [e["to_stage"] for e in events] == ["saved", "applied", "interview"]


def test_a_key_is_good_for_one_change_only(tab: Tab) -> None:
    key = uuid.uuid4().hex
    app = tab.call("add_application", key, **JOB)["application"]
    assert "another change" in tab.fails("add_application", key, **{**JOB, "stage": "applied"})
    change = {"application_id": app["id"], "stage": "applied"}
    assert "another change" in tab.fails("update_application", key, **change)
    assert [a["stage"] for a in tab.tracked()] == ["saved"]


def test_a_failed_change_leaves_its_key_free(tab: Tab, monkeypatch: pytest.MonkeyPatch) -> None:
    key = uuid.uuid4().hex
    with monkeypatch.context() as m:
        m.setattr("app.routers.applications.MAX_APPLICATIONS_PER_USER", 0)
        assert "You can track up to" in tab.fails("add_application", key, **JOB)
    tab.call("add_application", key, **JOB)
    assert len(tab.tracked()) == 1


def test_a_repeat_after_the_role_was_deleted_brings_nothing_back(tab: Tab) -> None:
    key = uuid.uuid4().hex
    app = tab.call("add_application", key, **JOB)["application"]
    tab.http.delete(f"/api/applications/{app['id']}")
    assert "deleted since" in tab.fails("add_application", key, **JOB)
    assert tab.tracked() == []


@pytest.mark.parametrize("name", ["add_application", "update_application"])
def test_copies_that_arrive_together_make_one_change(
    tab: Tab, name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = tab.add()
    key = uuid.uuid4().hex
    arguments = (
        JOB if name == "add_application" else {"application_id": app["id"], "stage": "offer"}
    )
    # Every copy is inside the server before the first one writes.
    together = threading.Barrier(4, timeout=10)
    real = assistant._once

    def at_once(*args: Any) -> Any:
        together.wait()
        return real(*args)

    monkeypatch.setattr(assistant, "_once", at_once)
    answers: list[dict[str, Any]] = []
    copies = [
        threading.Thread(target=lambda: answers.append(tab.call(name, key, **arguments)))
        for _ in range(4)
    ]
    for copy in copies:
        copy.start()
    for copy in copies:
        copy.join()
    assert len(answers) == 4
    assert all(a == answers[0] for a in answers)
    assert len(tab.tracked()) == (2 if name == "add_application" else 1)
    if name == "update_application":
        assert [e["to_stage"] for e in answers[0]["application"]["events"]] == ["saved", "offer"]


# --- what is kept -------------------------------------------------------------


def test_the_record_holds_no_words_and_goes_after_a_day(
    tab: Tab, owner_engine: Engine, app_sessions: sessionmaker[Session]
) -> None:
    key = uuid.uuid4().hex
    tab.call("add_application", key, **{**JOB, "notes": "SECRET-WORDS"})
    with owner_engine.connect() as c:
        row = c.execute(text("SELECT * FROM assistant_writes")).mappings().one()
    assert key not in str(dict(row))
    assert "SECRET" not in str(dict(row))

    counts = daily.Counts()
    daily.purge_assistant(app_sessions, counts)
    assert counts.assistant_writes_purged == 0
    with owner_engine.begin() as c:
        c.execute(text("UPDATE assistant_writes SET created_at = now() - interval '25 hours'"))
    daily.purge_assistant(app_sessions, counts)
    assert counts.assistant_writes_purged == 1
    assert len(tab.tracked()) == 1


def test_it_goes_with_the_account(tab: Tab, owner_engine: Engine) -> None:
    tab.add()
    r = tab.http.request("DELETE", "/api/account", json={"confirm_handle": "asha"})
    assert r.status_code == 204, r.text
    with owner_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM assistant_writes")).scalar_one() == 0


def test_nothing_asked_or_found_is_logged(tab: Tab, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("DEBUG")
    app = tab.add(notes="SECRET-WORDS")
    tab.call("get_application", application_id=app["id"])
    tab.fails("get_application", application_id="SECRET-WORDS")
    assert "SECRET-WORDS" not in "".join(
        r.getMessage() for r in caplog.records if r.name.startswith(("app", "mcp"))
    )


# --- limits -------------------------------------------------------------------


def test_requests_and_calls_are_limited_per_person(
    tab: Tab, other: Tab, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(assistant, "REQUESTS_PER_USER", Limit(REQUESTS_PER_USER.name, 2, 60))
    assert tab.rpc("tools/list").status_code == 200
    assert tab.rpc("tools/list").status_code == 200
    r = tab.rpc("tools/list")
    assert r.status_code == 429
    assert int(r.headers["retry-after"]) >= 1
    assert other.rpc("tools/list").status_code == 200


def test_the_chat_and_the_connector_share_one_allowance() -> None:
    assert CALLS_PER_USER in assistant.PrivateAssistant.LIMITS
