"""/api/assistant/public/mcp: the chat's two tools, for anyone, by address."""

import json
import logging
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from datetime import date
from typing import Any

import pytest
from anyio import CapacityLimiter
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.main import create_app
from app.mcp import assistant, tools
from app.mcp.assistant import MAX_RESULT_BYTES, PUBLIC_PATH, REQUESTS_PER_IP
from app.mcp.server import MAX_CONCURRENT_TOOLS, build_server
from app.routers import board
from app.routers.board import BOARD_READ_PER_IP
from app.routers.checker import CHECKS_PER_IP
from app.services.checking import OUTBOUND_PER_ACTOR
from app.services.ratelimit import Limit
from tests.conftest import make_settings
from tests.factories import confirm_role, make_board_role, make_user
from tests.test_board import GOOD_TEXT, SCAM_TEXT, SENTINEL, fake_fetcher

HEADERS = {
    "Accept": "application/json, text/event-stream",
    "MCP-Protocol-Version": "2025-06-18",
    "Origin": "http://localhost:8000",
}


class Page:
    """The chat in one visitor's browser."""

    def __init__(self, http: TestClient) -> None:
        self.http = http

    def rpc(self, method: str, params: dict[str, Any] | None = None, **headers: str) -> Any:
        body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
        return self.http.post(PUBLIC_PATH, json=body, headers={**HEADERS, **headers})

    def result(self, name: str, **arguments: Any) -> dict[str, Any]:
        r = self.rpc("tools/call", {"name": name, "arguments": arguments})
        assert r.status_code == 200, r.text
        return dict(r.json()["result"])

    def call(self, name: str, **arguments: Any) -> dict[str, Any]:
        result = self.result(name, **arguments)
        assert not result.get("isError"), result
        assert len(result["content"]) == 1
        return dict(json.loads(result["content"][0]["text"]))

    def fails(self, name: str, **arguments: Any) -> str:
        result = self.result(name, **arguments)
        assert result["isError"] is True, result
        return str(result["content"][0]["text"])


@pytest.fixture
def page(settings: Settings, app_sessions: sessionmaker[Session]) -> Iterator[Page]:
    on = settings.model_copy(update={"assistant_enabled": True})
    app = create_app(on)
    app.state.sessionmaker = app_sessions
    app.state.fetcher = fake_fetcher()
    with TestClient(app, base_url="http://localhost:8000") as http:
        yield Page(http)


# --- off, and on by itself ----------------------------------------------------


def test_off_by_default_and_then_nothing_exists(client: TestClient) -> None:
    assert make_settings().assistant_enabled is False
    assert make_settings(assistant_enabled="").assistant_enabled is False
    assert client.get("/api/meta").json()["features"]["assistant"] is False
    assert client.post(PUBLIC_PATH, json={}).status_code in (404, 405)
    assert client.get(PUBLIC_PATH).status_code == 404


@pytest.mark.parametrize(("flag", "loaded"), [("false", False), ("true", True)])
def test_the_mcp_sdk_is_loaded_only_when_on(flag: str, loaded: bool) -> None:
    code = "import sys, app.main; print('mcp' in sys.modules, 'app.mcp.server' in sys.modules)"
    out = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code],
        env={"PATH": "", "ENVIRONMENT": "test", "ASSISTANT_ENABLED": flag},
        capture_output=True,
        text=True,
        check=True,
    )
    assert out.stdout.split() == [str(loaded)] * 2


def test_it_needs_neither_the_connector_nor_dira(page: Page) -> None:
    features = page.http.get("/api/meta").json()["features"]
    assert (features["assistant"], features["connector"], features["dira"]) == (True, False, False)
    # The connector's own addresses still don't exist.
    assert page.http.post("/mcp", json={}).status_code in (404, 405)
    assert page.http.get("/.well-known/oauth-protected-resource/mcp").status_code == 404


def test_both_can_be_on_and_each_keeps_its_own_tools(
    settings: Settings, app_sessions: sessionmaker[Session]
) -> None:
    both = settings.model_copy(update={"assistant_enabled": True, "connector_enabled": True})
    app = create_app(both)
    app.state.sessionmaker = app_sessions
    with TestClient(app, base_url="http://localhost:8000") as http:
        names = {t["name"] for t in Page(http).rpc("tools/list").json()["result"]["tools"]}
        assert names == {"search_board", "check_job"}
        # Nobody gets into the connector without a token because the chat is open.
        assert http.post("/mcp", json={}, headers=HEADERS).status_code == 401


def test_all_endpoints_share_one_limit_on_running_tools(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    limiters: list[CapacityLimiter] = []

    def seen(build: Any) -> Any:
        def built(what: Any, limiter: CapacityLimiter, *more: Any) -> Any:
            limiters.append(limiter)
            return build(what, limiter, *more)

        return built

    monkeypatch.setattr(assistant, "build_chat_server", seen(assistant.build_chat_server))
    monkeypatch.setattr("app.mcp.endpoint.build_server", seen(build_server))
    both = settings.model_copy(update={"assistant_enabled": True, "connector_enabled": True})
    with TestClient(create_app(both), base_url="http://localhost:8000"):
        assert len(limiters) >= 2
        assert all(one is limiters[0] for one in limiters)
        assert limiters[0].total_tokens == MAX_CONCURRENT_TOOLS


def test_the_chat_alone_keeps_the_sdks_log_quiet(settings: Settings) -> None:
    # Its lines can quote what was asked. The level outlasts an app, so another
    # test's connector could have set it.
    sdk = logging.getLogger("mcp")
    before = sdk.level
    sdk.setLevel(logging.NOTSET)
    try:
        create_app(settings.model_copy(update={"assistant_enabled": True}))
        assert not logging.getLogger("mcp.server.streamable_http").isEnabledFor(logging.CRITICAL)
    finally:
        sdk.setLevel(before)


# --- the two tools ------------------------------------------------------------


def test_only_the_two_public_tools_that_change_nothing(page: Page) -> None:
    listed = {t["name"]: t for t in page.rpc("tools/list").json()["result"]["tools"]}
    assert set(listed) == {"search_board", "check_job"}
    for tool in listed.values():
        assert tool["annotations"]["readOnlyHint"] is True
        assert tool["inputSchema"]["additionalProperties"] is False
    for name in ("list_applications", "add_application", "share_role_to_board", "get_direction"):
        assert "error" in page.rpc("tools/call", {"name": name, "arguments": {}}).json()


def test_every_field_is_described_and_bounded(page: Page) -> None:
    for tool in page.rpc("tools/list").json()["result"]["tools"]:
        for name, field in tool["inputSchema"]["properties"].items():
            where = f"{tool['name']}.{name}"
            assert len(field.get("description", "")) > 10, where
            for part in field.get("anyOf", [field]):
                if part.get("type") == "string":
                    assert part["maxLength"] <= 10_000, where
                if part.get("type") == "integer":
                    assert part["maximum"] <= 100_000, where


def test_the_connectors_own_tools_are_untouched() -> None:
    schema = tools.SearchArgs.model_json_schema()["properties"]
    shared = assistant.DESCRIPTIONS.keys() & schema.keys()
    assert shared == {"location", "remote", "due_within_days", "verified_only"}
    assert all("description" not in schema[f] for f in shared)
    assert tools.TOOLS["search_board"].run is tools.search_board
    assert tools.TOOLS["check_job"].run is tools.check_job


def test_answers_are_json_with_the_notice_as_a_field(page: Page, owner_engine: Engine) -> None:
    """Text in front of it, and the browser would refuse every job link."""
    make_board_role(owner_engine, None, url="https://acme.co.ke/jobs/1")
    found = page.call("search_board")
    assert next(iter(found)) == "notice" and found["notice"] == tools.NOTICE
    assert [r["job_url"] for r in found["roles"]] == ["https://acme.co.ke/jobs/1"]
    assert page.call("check_job", text=GOOD_TEXT)["notice"] == tools.NOTICE


def test_a_found_role_holds_what_an_answer_needs_and_no_more(
    page: Page, owner_engine: Engine
) -> None:
    """The visitor's AI reads all of it first."""
    make_board_role(owner_engine, None, url="https://acme.co.ke/jobs/1")
    found = page.call("search_board")
    assert set(found) == {"notice", "today", "roles", "total", "next_offset"}
    kept = {"title", "company_name", "job_url", "location", "remote", "deadline", "status"}
    kept |= {"notes", "confirmed_by_moderator", "checks", "posted_on"}
    assert set(found["roles"][0]) == kept
    # The chat on the tracker still gets all of it.
    assert assistant.PRIVATE_TOOLS["search_board"].run is assistant._search


def test_what_is_new_can_be_answered(page: Page, owner_engine: Engine) -> None:
    """The newest first, each with the day it was posted, in Kenya."""
    for title, at in (("Older", "2026-12-28 20:59"), ("Newer", "2026-12-28 21:00")):
        make_board_role(owner_engine, None, title=title, url=f"https://acme.co.ke/{title}")
        with owner_engine.begin() as c:
            c.execute(
                text("UPDATE board_roles SET created_at = :at WHERE title = :t"),
                {"at": f"{at}+00", "t": title},
            )
    found = page.call("search_board")
    assert [(r["title"], r["posted_on"]) for r in found["roles"]] == [
        ("Newer", "2026-12-29"),
        ("Older", "2026-12-28"),
    ]
    assert "newest first" in assistant.PUBLIC_TOOLS["search_board"].description


def test_every_answer_says_which_day_it_is_in_kenya(
    page: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The model has no calendar, and the board's deadlines are plain dates."""
    monkeypatch.setattr(assistant, "today_eat", lambda: date(2026, 12, 31))
    assert page.call("search_board")["today"] == "2026-12-31"
    assert page.call("check_job", text=GOOD_TEXT)["today"] == "2026-12-31"


def test_only_open_approved_unflagged_roles(page: Page, owner_engine: Engine) -> None:
    make_board_role(owner_engine, None, title="Shown")
    for status in ("flagged", "hidden", "archived"):
        make_board_role(owner_engine, None, title=status, status=status)
    make_board_role(owner_engine, None, title="Waiting", approved=False)
    assert [r["title"] for r in page.call("search_board")["roles"]] == ["Shown"]


def test_an_empty_board_says_so_and_so_does_a_search_with_no_match(
    page: Page, owner_engine: Engine
) -> None:
    assert page.call("search_board")["message"] == "The board has no open roles right now."
    make_board_role(owner_engine, None)
    assert "message" not in page.call("search_board")
    none = page.call("search_board", query="astronaut")
    assert none["message"] == "No open role on the board matches this search."
    assert none["roles"] == [] and none["total"] == 0


@pytest.mark.parametrize(
    "title",
    [
        "https://evil.example/pay",
        " https://evil.example/pay ",
        "https://evil.example/\x1cpay",
        "HTTPS://evil.example",
        "pay@evil.example",
    ],
)
def test_an_address_planted_as_a_title_cannot_become_a_link(title: str) -> None:
    """The browser trusts a result's field that is a whole address and nothing else."""
    role = {"title": title, "job_url": "https://acme.co.ke/1", "checks": [{"detail": title}]}
    shown = assistant.plain({"roles": [role]})["roles"][0]
    assert shown["title"] == shown["checks"][0]["detail"] == f'"{title.strip()}"'
    assert shown["job_url"] == "https://acme.co.ke/1"


def test_a_long_text_full_of_signs_is_read_at_once() -> None:
    """Someone's own notes may hold it, and everyone shares the processor."""
    text_ = "x@" * 100_000 + " x"
    start = time.process_time()
    assert assistant.plain(text_) == text_
    assert time.process_time() - start < 1


def test_ordinary_words_are_left_alone() -> None:
    for words in (
        "Data Analyst",
        "Apply at https://acme.co.ke today",
        "R&D @ Acme",
        "@acme",
        "me@",
        "",
    ):
        assert assistant.plain(words) == words


def test_a_checked_link_never_comes_back_whole(page: Page) -> None:
    """It would become a link in the answer, and it may be a scam's."""
    url = "https://www.acme.co.ke/jobs/7?ref=a"
    result = page.result("check_job", url=url, text=SCAM_TEXT)
    checked = json.loads(result["content"][0]["text"])
    assert checked["verdict"] == "flagged"
    # No "www.": the browser's guard reads that as a link too.
    assert checked["checked_site"] == "acme.co.ke"
    assert "acme.co.ke/jobs" not in json.dumps(result) and "http" not in json.dumps(checked)
    assert page.call("check_job", text=GOOD_TEXT)["checked_site"] is None


def test_the_check_is_the_same_one_as_on_the_site(page: Page) -> None:
    ad = {"url": "https://acme.co.ke/jobs/7", "text": SCAM_TEXT, "company": "Acme"}
    here = page.call("check_job", **ad)
    there = page.http.post("/api/check", json=ad).json()
    assert {k: here[k] for k in there} == there


def test_mistakes_come_back_as_words_without_what_was_sent(page: Page) -> None:
    assert page.fails("check_job") == "Paste the job link, the ad's text, or both."
    for bad in ({"url": f"ftp://{SENTINEL}"}, {"text": "x" * 10_001}, {SENTINEL: 1}):
        words = page.fails("check_job", **bad)
        assert words and (SENTINEL not in words or SENTINEL in bad)
    assert "limit" in page.fails("search_board", limit=51)


def test_a_full_page_is_cut_to_size_and_says_where_the_rest_is(
    page: Page, owner_engine: Engine
) -> None:
    for i in range(30):
        make_board_role(owner_engine, None, url=f"https://acme.co.ke/{i}/" + "x" * 1900)
    seen: list[str] = []
    offset: int | None = 0
    while offset is not None:
        result = page.result("search_board", limit=50, offset=offset)
        payload = result["content"][0]["text"]
        assert len(payload.encode()) <= MAX_RESULT_BYTES
        found = json.loads(payload)
        assert found["roles"] and found["total"] == 30
        seen += [r["job_url"] for r in found["roles"]]
        offset = found["next_offset"]
    assert len(seen) == len(set(seen)) == 30


# --- limits, by address -------------------------------------------------------


def _use_up(page: Page, limit: Limit, key: str = "testclient") -> None:
    limiter = page.http.app.state.limiter  # type: ignore[attr-defined]
    while limiter.hit(limit, key):
        pass


def test_checks_share_the_sites_own_counter(page: Page) -> None:
    for _ in range(CHECKS_PER_IP.count - 1):
        assert page.http.post("/api/check", json={"text": GOOD_TEXT}).status_code == 200
    page.call("check_job", text=GOOD_TEXT)
    assert "Too many requests" in page.fails("check_job", text=GOOD_TEXT)
    assert page.http.post("/api/check", json={"text": GOOD_TEXT}).status_code == 429


def test_searches_share_the_boards_counter(page: Page) -> None:
    _use_up(page, BOARD_READ_PER_IP)
    assert "Too many requests" in page.fails("search_board")
    assert page.http.get("/api/board").status_code == 429


def test_lookups_share_the_sites_hourly_allowance(page: Page) -> None:
    _use_up(page, OUTBOUND_PER_ACTOR, "ip:testclient")
    checked = page.call("check_job", url="https://acme.co.ke/jobs/7")
    assert checked["lookups_paused"] is True and checked["paused_reason"] == "limit"


def test_requests_have_a_limit_with_room_for_a_shared_address(page: Page) -> None:
    # One question: open the connection (2), list the tools, two calls.
    assert REQUESTS_PER_IP.count >= 100 * 5
    _use_up(page, REQUESTS_PER_IP)
    r = page.rpc("tools/list")
    assert r.status_code == 429
    assert 1 <= int(r.headers["retry-after"]) <= 61


def test_only_so_many_tools_run_at_once(page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    running, most = 0, 0
    lock = threading.Lock()

    def slow(ctx: Any, args: Any) -> dict[str, Any]:
        nonlocal running, most
        with lock:
            running += 1
            most = max(most, running)
        time.sleep(0.1)
        with lock:
            running -= 1
        return {}

    tool = assistant._tool("search_board", slow)
    monkeypatch.setitem(assistant.PUBLIC_TOOLS, "search_board", tool)
    threads = [threading.Thread(target=page.call, args=("search_board",)) for _ in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert 1 < most <= MAX_CONCURRENT_TOOLS


# --- transport ----------------------------------------------------------------


@pytest.mark.parametrize("method", ["GET", "DELETE", "PUT", "PATCH", "HEAD", "OPTIONS"])
def test_only_post(page: Page, method: str) -> None:
    r = page.http.request(method, PUBLIC_PATH, headers=HEADERS)
    assert r.status_code == 405 and r.headers["allow"] == "POST"
    assert "access-control-allow-origin" not in r.headers


@pytest.mark.parametrize("origin", ["https://evil.example", "null", "https://claude.ai", ""])
def test_other_sites_pages_are_refused(page: Page, origin: str) -> None:
    r = page.rpc("tools/list", Origin=origin)
    assert r.status_code == 403
    assert "access-control-allow-origin" not in r.headers


def test_it_must_be_one_small_json_message(page: Page) -> None:
    sent = {**HEADERS, "Content-Type": "application/json"}
    for content in (b"{", b"[]", b"null", b"[" * 5000, b"\xff"):
        assert page.http.post(PUBLIC_PATH, content=content, headers=sent).status_code == 400
    as_form = {**HEADERS, "Content-Type": "text/plain"}
    assert page.http.post(PUBLIC_PATH, content=b"{}", headers=as_form).status_code == 415
    assert page.rpc("tools/list", {"x": "y" * 70_000}).status_code == 413
    assert page.rpc("subscriptions/listen").status_code == 404


def test_short_json_answers_without_cookies_sessions_or_caching(page: Page) -> None:
    r = page.rpc("tools/list")
    assert r.headers["content-type"].startswith("application/json")
    assert r.headers["cache-control"] == "no-store"
    assert "set-cookie" not in r.headers and "mcp-session-id" not in r.headers


def test_nothing_asked_or_found_is_logged(
    page: Page, owner_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    make_board_role(owner_engine, None, title=SENTINEL)
    page.call("search_board", query=SENTINEL)
    page.call("check_job", text=SENTINEL, url=f"https://{SENTINEL}.example/x")
    page.fails("check_job", company=SENTINEL)
    page.rpc("tools/call", {"name": SENTINEL, "arguments": {}})
    assert SENTINEL.lower() not in caplog.text.lower()


def test_a_lost_database_is_words_not_a_crash(page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_: Any, **__: Any) -> Any:
        raise RuntimeError(SENTINEL)

    monkeypatch.setattr(board, "search_board", broken)
    assert page.fails("search_board") == "Something went wrong. Please try again."


def test_a_check_is_counted_like_one_on_the_site_and_the_chat_is_not(
    settings: Settings, app_sessions: sessionmaker[Session], owner_engine: Engine
) -> None:
    on = settings.model_copy(update={"assistant_enabled": True, "daily_counts_enabled": True})
    app = create_app(on)
    app.state.sessionmaker = app_sessions
    with TestClient(app, base_url="http://localhost:8000") as http:
        Page(http).call("check_job", text=GOOD_TEXT)
        Page(http).call("search_board")
    with owner_engine.connect() as conn:
        rows = conn.execute(text("SELECT * FROM daily_counts")).mappings().all()
    assert len(rows) == 1 and "check" in str(dict(rows[0]))


# --- what a page may connect to -------------------------------------------------


def test_pages_may_reach_the_ai_services_only_while_on(page: Page, client: TestClient) -> None:
    for path in ("/", "/board", "/ask", "/api/meta"):
        off = client.get(path).headers["content-security-policy"]
        on = page.http.get(path).headers["content-security-policy"]
        assert "connect-src 'self';" in off
        allowed = on.split("connect-src ")[1].split(";")[0].split()
        assert allowed[:3] == ["'self'", "https://openrouter.ai", "https://plan.tensorpass.app"]
        assert allowed[3:] == [f"ws://127.0.0.1:{p}" for p in range(47760, 47770)]
        # Nothing else is loosened: no script, style or frame from elsewhere.
        assert on.replace(" ".join(allowed), "'self'") == off


def test_a_moderators_confirmation_is_told_without_who(page: Page, owner_engine: Engine) -> None:
    moderator = make_user(owner_engine, admin=True, verified=True)
    role = make_board_role(owner_engine, None, status="unverified")
    confirm_role(owner_engine, role, moderator, "I called their HR office.")
    found = page.call("search_board")
    assert found["notice"]
    assert found["roles"][0]["status"] == "verified"
    assert found["roles"][0]["confirmed_by_moderator"] == {"reason": "I called their HR office."}
    assert str(moderator) not in json.dumps(found)
    with owner_engine.begin() as c:
        c.execute(
            text(
                'UPDATE board_roles SET checks = \'[{"id": "no_fees", "label": "x", '
                '"result": "flag", "detail": "y"}]\''
            )
        )
    assert page.call("search_board")["roles"][0]["status"] == "unverified"
    assert page.call("search_board", verified_only=True)["roles"] == []
