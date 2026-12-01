"""End to end: the official MCP client against a real server on a real port.

The client discovers the server, registers, sends a person to the consent
page, gets its tokens, calls every tool, renews its access and loses it.
"""

import json
import socket
import threading
import time
from collections.abc import Iterator
from typing import Any
from urllib.parse import parse_qs, parse_qsl, urlsplit

import anyio
import httpx2
import pytest
import uvicorn
from fastapi.testclient import TestClient
from mcp import Client
from mcp.client.auth import OAuthClientProvider
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import (
    AuthorizationCodeResult,
    OAuthClientInformationFull,
    OAuthClientMetadata,
    OAuthToken,
)
from pydantic import AnyUrl
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.main import create_app
from app.mcp.rules import coaching_rules
from app.mcp.tools import TOOLS
from app.services.email import EmailMessage, Mailer
from tests.conftest import make_settings
from tests.factories import make_application, make_board_role, make_user
from tests.helpers import signed_in
from tests.test_board import GOOD_TEXT, fake_fetcher

MODERN = "2026-07-28"
REDIRECT = "http://localhost:3118/callback"


class Live:
    def __init__(self, base: str, me: TestClient) -> None:
        self.base = base
        self.me = me


@pytest.fixture
def live(
    settings: Settings, app_sessions: sessionmaker[Session], outbox: list[EmailMessage]
) -> Iterator[Live]:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    on = make_settings(database_url=settings.database_url, connector_enabled=True, base_url=base)
    app = create_app(on)
    app.state.sessionmaker = app_sessions
    app.state.mailer = Mailer(app_sessions, on, outbox.append)
    app.state.fetcher = fake_fetcher()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    # The person's browser (same app; only its HTTP client is in-process).
    me = signed_in(TestClient(app, base_url=base), outbox, "wanjiru")
    try:
        yield Live(base, me)
    finally:
        server.should_exit = True
        thread.join(10)
        assert not thread.is_alive(), "the server must stop: nothing may be held open"


class Storage:
    tokens: OAuthToken | None = None
    client: OAuthClientInformationFull | None = None

    async def get_tokens(self) -> OAuthToken | None:
        return self.tokens

    async def set_tokens(self, tokens: OAuthToken) -> None:
        self.tokens = tokens

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        return self.client

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        self.client = client_info


class Person:
    """Opens the address the app asks for and answers the consent page."""

    def __init__(self, me: TestClient, tick: list[str] | None = None) -> None:
        self.me = me
        self.tick = tick
        self.asked = 0
        self.url = ""
        self.back = ""

    async def open(self, url: str) -> None:
        self.asked += 1
        self.url = url

    async def answer(self) -> AuthorizationCodeResult:
        parts = urlsplit(self.url)
        assert parts.path == "/oauth/authorize"
        params = dict(parse_qsl(parts.query))
        params = {k: v for k, v in params.items() if k != "prompt"}
        shown = await anyio.to_thread.run_sync(
            lambda: self.me.post("/api/oauth/request", json=params)
        )
        assert shown.status_code == 200, shown.text
        assert shown.json()["client_name"] == "SDK test app"
        assert shown.json()["loopback"] is True
        scopes = self.tick if self.tick is not None else shown.json()["scopes"]
        done = await anyio.to_thread.run_sync(
            lambda: self.me.post(
                "/api/oauth/decision", json={**params, "approve": True, "scopes": scopes}
            )
        )
        assert done.status_code == 200, done.text
        self.back = done.json()["return_to"]
        assert self.back.startswith(REDIRECT + "?")
        query = {k: v[0] for k, v in parse_qs(urlsplit(self.back).query).items()}
        return AuthorizationCodeResult(
            code=query["code"], state=query["state"], iss=query.get("iss")
        )


def _provider(live: Live, storage: Storage, person: Person) -> OAuthClientProvider:
    return OAuthClientProvider(
        server_url=f"{live.base}/mcp",
        client_metadata=OAuthClientMetadata(
            client_name="SDK test app", redirect_uris=[AnyUrl(REDIRECT)]
        ),
        storage=storage,
        redirect_handler=person.open,
        callback_handler=person.answer,
    )


async def _use(live: Live, storage: Storage, person: Person, work: Any, mode: str) -> Any:
    auth = _provider(live, storage, person)
    async with httpx2.AsyncClient(auth=auth, timeout=20) as http:
        transport = streamable_http_client(f"{live.base}/mcp", http_client=http)
        async with Client(transport, mode=mode) as client:
            return await work(client)


async def _call(client: Client, name: str, **arguments: Any) -> dict[str, Any]:
    result = await client.call_tool(name, arguments)
    payload = result.content[0].text  # type: ignore[union-attr]
    assert not result.is_error, payload
    return dict(json.loads(payload.split("\n", 1)[1]))


@pytest.mark.parametrize("mode", ["legacy", "auto", MODERN])
def test_register_authorise_call_every_tool_revoke(
    live: Live, owner_engine: Engine, mode: str
) -> None:
    storage, person = Storage(), Person(live.me)
    make_board_role(owner_engine, make_user(owner_engine), title="Board role")
    stranger = make_application(owner_engine, make_user(owner_engine), "Not yours")

    async def everything(client: Client) -> set[str]:
        if mode != MODERN:  # pinning a version skips the step that fetches them
            assert (client.instructions or "").startswith(coaching_rules(False))
        listed = await client.list_tools()
        assert {t.name for t in listed.tools} == {n for n, t in TOOLS.items() if not t.dira}
        prompt = await client.get_prompt("coaching_rules")
        assert prompt.messages[0].content.text == coaching_rules(False)  # type: ignore[union-attr]

        used = set()

        async def call(name: str, **arguments: Any) -> dict[str, Any]:
            used.add(name)
            return await _call(client, name, **arguments)

        added = await call("add_application", role_title="SRE", company_name="Tausi")
        app_id = added["application"]["id"]
        changed = await call("update_application", application_id=app_id, stage="interview")
        assert changed["application"]["stage"] == "interview"
        assert (await call("list_applications"))["total"] == 1
        got = await call("get_application", application_id=app_id)
        assert len(got["application"]["events"]) == 2
        assert (await call("upcoming_deadlines", days=7))["total"] == 0
        assert (await call("search_board"))["roles"][0]["title"] == "Board role"
        assert (await call("check_job", text="Pay a registration fee of KSh 500"))[
            "verdict"
        ] == "flagged"
        shared = await call(
            "share_role_to_board",
            title="Analyst",
            company_name="Tausi Analytics",
            job_url="https://www.tausi.co.ke/careers/9",
            ad_text=GOOD_TEXT,
        )
        assert shared["role"]["status"] == "verified"
        # Another person's role: not through any tool.
        theirs = {"application_id": str(stranger)}
        assert (await client.call_tool("get_application", theirs)).is_error
        refused = await client.call_tool("update_application", {**theirs, "stage": "offer"})
        assert refused.is_error
        return used

    assert anyio.run(_use, live, storage, person, everything, mode) == {
        n for n, t in TOOLS.items() if not t.dira
    }
    assert person.asked == 1
    assert storage.client is not None and storage.client.client_secret is None
    assert storage.tokens is not None and storage.tokens.access_token.startswith("kha_")
    assert storage.tokens.expires_in == 3600

    # The same tokens work again without asking the person.
    async def count(client: Client) -> int:
        return int((await _call(client, "list_applications"))["total"])

    assert anyio.run(_use, live, storage, person, count, mode) == 1
    assert person.asked == 1

    # Expired access is renewed quietly, and the refresh token is a new one.
    old = storage.tokens.refresh_token
    with owner_engine.begin() as c:
        c.execute(text("UPDATE oauth_tokens SET expires_at = now() WHERE kind = 'access'"))
    anyio.run(_renew, live, storage)
    assert storage.tokens.refresh_token != old
    assert anyio.run(_use, live, storage, person, count, mode) == 1
    assert person.asked == 1

    # Disconnected in Settings: the next call is refused.
    apps = live.me.get("/api/connections").json()
    assert [a["client_name"] for a in apps] == ["SDK test app"]
    assert live.me.delete(f"/api/connections/{apps[0]['id']}").status_code == 204
    r = httpx2.post(
        f"{live.base}/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers={"Authorization": f"Bearer {storage.tokens.access_token}"},
    )
    assert r.status_code == 401


async def _renew(live: Live, storage: Storage) -> None:
    assert storage.tokens is not None and storage.client is not None
    async with httpx2.AsyncClient() as http:
        r = await http.post(
            f"{live.base}/oauth/token",
            data={
                "grant_type": "refresh_token",
                "refresh_token": storage.tokens.refresh_token or "",
                "client_id": storage.client.client_id or "",
                "resource": f"{live.base}/mcp",
            },
        )
    assert r.status_code == 200, r.text
    storage.tokens = OAuthToken.model_validate(r.json())


def test_a_permission_the_person_unticked_stays_refused(live: Live, owner_engine: Engine) -> None:
    storage, person = Storage(), Person(live.me, tick=["tracker:read"])

    async def try_to_write(client: Client) -> None:
        assert (await _call(client, "list_applications"))["total"] == 0
        with pytest.raises(Exception):  # noqa: B017 (403, then the app gives up)
            result = await client.call_tool(
                "add_application", {"role_title": "X", "company_name": "Y"}
            )
            assert not result.is_error

    anyio.run(_use, live, storage, person, try_to_write, "auto")
    with owner_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM applications")).scalar_one() == 0
