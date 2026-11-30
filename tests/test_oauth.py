"""The OAuth 2.1 server: registration, consent, codes, tokens, revocation."""

import logging
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.jobs.daily import Counts, purge_connector
from app.main import create_app
from app.services import oauth
from app.services.email import EmailMessage
from app.services.oauth import check_access, clean_client_name, valid_redirect_uri
from app.services.ratelimit import Limit
from tests.conftest import make_settings
from tests.helpers import PASSWORD, signed_in, token_from
from tests.oauth_helpers import ALL_SCOPES, ISSUER, REDIRECT, RESOURCE, Flow, bare, register


@pytest.fixture
def me(connector: TestClient, outbox: list[EmailMessage]) -> TestClient:
    return signed_in(connector, outbox, "wanjiru")


def _sessions(me: TestClient) -> sessionmaker[Session]:
    factory: sessionmaker[Session] = me.app.state.sessionmaker  # type: ignore[attr-defined]
    return factory


def _works(me: TestClient, access_token: str) -> bool:
    return check_access(_sessions(me), RESOURCE, access_token) is not None


def _run(owner: Engine, sql: str, **params: object) -> None:
    with owner.begin() as c:
        c.execute(text(sql), params)


def _count(owner: Engine, table: str) -> int:
    with owner.connect() as c:
        return int(c.execute(text(f'SELECT count(*) FROM "{table}"')).scalar_one())  # noqa: S608


# --- the flag ---------------------------------------------------------------


def test_nothing_exists_while_the_connector_is_off(
    client: TestClient, outbox: list[EmailMessage]
) -> None:
    me = signed_in(client, outbox, "akinyi")
    for path in (
        "/.well-known/oauth-protected-resource",
        "/.well-known/oauth-protected-resource/mcp",
        "/.well-known/oauth-authorization-server",
        "/mcp",
        "/oauth/token",
        "/oauth/register",
    ):
        assert me.get(path).status_code == 404, path
    for path in ("/oauth/register", "/oauth/token", "/oauth/revoke", "/mcp"):
        assert me.post(path, json={}).status_code in (404, 405), path
    for path in ("/api/oauth/request", "/api/oauth/decision"):
        assert me.post(path, json={}).status_code in (404, 405), path
    assert me.get("/api/meta").json()["features"]["connector"] is False
    # Access can still be seen and ended.
    assert me.get("/api/connections").json() == []


def test_the_flag_is_off_by_default() -> None:
    assert Settings(_env_file=None, environment="test").connector_enabled is False


# --- discovery --------------------------------------------------------------


def test_discovery_documents(connector: TestClient) -> None:
    for path in (
        "/.well-known/oauth-protected-resource",
        "/.well-known/oauth-protected-resource/mcp",
    ):
        resource = connector.get(path).json()
        assert resource["resource"] == RESOURCE
        assert resource["authorization_servers"] == [ISSUER]
    server = connector.get("/.well-known/oauth-authorization-server").json()
    assert server["issuer"] == ISSUER
    assert server["code_challenge_methods_supported"] == ["S256"]
    assert server["token_endpoint_auth_methods_supported"] == ["none"]
    assert server["grant_types_supported"] == ["authorization_code", "refresh_token"]
    assert server["authorization_response_iss_parameter_supported"] is True
    assert connector.get("/.well-known/nope").status_code == 404


# --- registration -----------------------------------------------------------


@pytest.mark.parametrize(
    "uri",
    [
        "https://claude.ai/api/mcp/auth_callback",
        "https://chatgpt.com/connector_platform_oauth_redirect",
        "https://app.example:8443/cb?x=1",
        "http://localhost:3118/callback",
        "http://127.0.0.1/cb",
        "http://[::1]:9/cb",
    ],
)
def test_good_redirect_uris(uri: str) -> None:
    assert valid_redirect_uri(uri)


@pytest.mark.parametrize(
    "uri",
    [
        "",
        None,
        7,
        "javascript:alert(1)",
        "data:text/html,x",
        "cursor://callback",
        "//evil.example/cb",
        "https:evil.example",
        "http://evil.example/cb",
        "http://localhost.evil.example/cb",
        "https://user:pw@app.example/cb",  # pragma: allowlist secret
        "https://good.example@evil.example/cb",
        "https://app.example/cb#frag",
        "https://app.example/c b",
        "https://app.example/\r\nSet-Cookie: x=1",
        "https://app.example\\@evil.example/",
        "https://\u0430pple.example/cb",
        "https://APP.example/cb",
        "HTTPS://app.example/cb",
        "https://10.0.0.1/cb",
        "https://[::1]/cb",
        "https://app/cb",
        "https://app.example:/cb",
        "https://app.example:0/cb",
        "https://app.example:99999/cb",
        "https://-bad.example/cb",
        "https://*.example.com/cb",
        "https://app.example/" + "a" * 600,
    ],
)
def test_bad_redirect_uris(uri: object, connector: TestClient) -> None:
    assert not valid_redirect_uri(uri)
    r = connector.post("/oauth/register", json={"client_name": "x", "redirect_uris": [uri]})
    assert r.status_code == 400
    assert r.json()["error"] == "invalid_redirect_uri"


@pytest.mark.parametrize("uris", [None, [], "https://app.example/cb", {}, [REDIRECT] * 11])
def test_redirect_uris_must_be_a_short_list(uris: object, connector: TestClient) -> None:
    r = connector.post("/oauth/register", json={"redirect_uris": uris})
    assert r.status_code == 400 and r.json()["error"] == "invalid_redirect_uri"


@pytest.mark.parametrize(
    ("raw", "shown"),
    [
        ("Claude", "Claude"),
        ("  Two\n lines\t", "Two lines"),
        ("evil‮gnp.exe", "evilgnp.exe"),
        ("zero​width⁦x⁩", "zerowidthx"),
        ("nul\x00l\x1b[31m", "null[31m"),
        ("<b>bold</b>", "<b>bold</b>"),
        ("", "Unnamed app"),
        ("​‮", "Unnamed app"),
        (None, "Unnamed app"),
        (["x"], "Unnamed app"),
        ("x" * 500, "x" * 60),
        ("\ud800bad", "bad"),
    ],
)
def test_client_names_are_made_safe_to_show(raw: object, shown: str) -> None:
    assert clean_client_name(raw) == shown


def test_registration_answers_as_a_public_client_and_keeps_only_what_it_uses(
    connector: TestClient, owner_engine: Engine
) -> None:
    r = connector.post(
        "/oauth/register",
        json={
            "client_name": "Assistant",
            "redirect_uris": [REDIRECT, REDIRECT],
            "token_endpoint_auth_method": "client_secret_post",
            "logo_uri": "https://evil.example/track.png",
            "client_uri": "https://evil.example",
            "jwks_uri": "http://169.254.169.254/",
            "contacts": ["someone@example.com"],
        },
    )
    assert r.status_code == 201
    body = r.json()
    assert body["token_endpoint_auth_method"] == "none"
    assert "client_secret" not in body
    assert body["redirect_uris"] == [REDIRECT]
    assert r.headers["cache-control"] == "no-store"
    with owner_engine.connect() as c:
        row = c.execute(text("SELECT c::text FROM oauth_clients c")).scalar_one()
    assert "evil" not in row and "169.254" not in row and "someone@" not in row


@pytest.mark.parametrize(
    "extra", [{"grant_types": ["client_credentials"]}, {"response_types": ["token"]}]
)
def test_other_grants_are_refused(extra: dict[str, object], connector: TestClient) -> None:
    r = connector.post("/oauth/register", json={"redirect_uris": [REDIRECT], **extra})
    assert r.status_code == 400 and r.json()["error"] == "invalid_client_metadata"


@pytest.mark.parametrize("content", [b"[1]", b"", b"{", b"\xff", b"null", b"[" * 20000])
def test_a_registration_that_is_no_json_object_gets_the_oauth_error(
    connector: TestClient, content: bytes
) -> None:
    headers = {"content-type": "application/json"}
    r = connector.post("/oauth/register", content=content, headers=headers)
    assert r.status_code == 400 and r.json()["error"] == "invalid_client_metadata"
    r = connector.post("/oauth/register", content=b"{}", headers={"content-type": "text/plain"})
    assert r.status_code == 400 and r.json()["error"] == "invalid_client_metadata"


def test_registration_is_rate_limited(connector: TestClient) -> None:
    codes = [
        connector.post("/oauth/register", json={"redirect_uris": [REDIRECT]}).status_code
        for _ in range(31)
    ]
    assert codes[:30] == [201] * 30 and codes[30] == 429


def test_a_full_table_drops_old_unused_clients_and_never_used_ones_people_approved(
    connector: TestClient, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(oauth, "MAX_CLIENTS", 3)
    ids = [register(connector, f"c{i}") for i in range(3)]
    r = connector.post("/oauth/register", json={"redirect_uris": [REDIRECT]})
    assert r.status_code == 503 and r.json()["error"] == "temporarily_unavailable"
    _run(
        owner_engine,
        "UPDATE oauth_clients SET created_at = now() - interval '2 hours', "
        "last_used_at = CASE WHEN client_id = :a THEN now() END",
        a=ids[0],
    )
    register(connector, "newcomer")
    with owner_engine.connect() as c:
        left = set(c.execute(text("SELECT client_name FROM oauth_clients")).scalars())
    assert left == {"c0", "newcomer"}


# --- the consent page's API -------------------------------------------------


def _ask(me: TestClient, flow: Flow, **changes: object) -> tuple[int, dict[str, object]]:
    body = {k: v for k, v in {**flow.params, **changes}.items() if v is not None}
    r = me.post("/api/oauth/request", json=body)
    detail = r.json()
    return r.status_code, detail


def test_consent_shows_who_asks_and_where_the_answer_goes(me: TestClient) -> None:
    status, body = _ask(me, Flow(me))
    assert status == 200
    assert body == {
        "client_name": "Assistant",
        "redirect_host": "assistant.example",
        "loopback": False,
        "scopes": ["tracker:read", "tracker:write", "board:write"],
    }
    local = Flow(me, redirect="http://localhost:3118/callback")
    assert _ask(me, local)[1]["loopback"] is True


def test_consent_needs_a_session_csrf_and_our_own_page(me: TestClient) -> None:
    flow = Flow(me)
    body = {**flow.params, "approve": True, "scopes": ["tracker:read"]}
    anon = bare(me)
    assert anon.post("/api/oauth/decision", json=body).status_code == 401
    assert anon.post("/api/oauth/request", json=flow.params).status_code == 401
    csrf = me.headers.pop("X-CSRF-Token")
    assert me.post("/api/oauth/decision", json=body).status_code == 403
    me.headers["X-CSRF-Token"] = "wrong"
    assert me.post("/api/oauth/decision", json=body).status_code == 403
    me.headers["X-CSRF-Token"] = csrf
    evil = {"Origin": "https://evil.example"}
    assert me.post("/api/oauth/decision", json=body, headers=evil).status_code == 403
    r = me.post("/api/oauth/decision", data={"approve": "true"})
    assert r.status_code == 415


def test_the_consent_page_cannot_be_framed_and_may_be_a_popup(
    connector: TestClient,
) -> None:
    h = connector.get("/oauth/authorize?client_id=x&state=secret").headers
    assert h["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in h["content-security-policy"]
    assert h["cross-origin-opener-policy"] == "unsafe-none"
    assert h["referrer-policy"] == "no-referrer"
    other = connector.get("/settings").headers
    assert other["cross-origin-opener-policy"] == "same-origin"


@pytest.mark.parametrize(
    "uri",
    [
        "https://evil.example/cb",
        REDIRECT + "/",
        REDIRECT + "?x=1",
        REDIRECT + "/../evil",
        REDIRECT.upper(),
        "https://assistant.example/CALLBACK",
        "https://assistant.example:443/callback",
        "https://assistant.example.evil.example/callback",
        "",
    ],
)
def test_redirect_uris_match_exactly_or_nothing_is_sent_anywhere(me: TestClient, uri: str) -> None:
    flow = Flow(me)
    status, body = _ask(me, flow, redirect_uri=uri)
    assert status == 400
    assert body["detail"]["return_to"] is None  # type: ignore[index]
    flow.params["redirect_uri"] = uri
    assert flow.decide().status_code == 400
    assert flow.decide(approve=False).status_code == 400


def test_loopback_ports_match_exactly_too(me: TestClient) -> None:
    flow = Flow(me, redirect="http://127.0.0.1:3118/cb")
    assert _ask(me, flow, redirect_uri="http://127.0.0.1:3119/cb")[0] == 400


def test_an_unknown_client_goes_nowhere(me: TestClient) -> None:
    for client_id in ("nope", "", "a\x00b", "é"):
        status, body = _ask(me, Flow(me), client_id=client_id)
        assert status == 400 and body["detail"]["return_to"] is None, client_id  # type: ignore[index]


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({"response_type": "token"}, "unsupported_response_type"),
        ({"response_type": None}, "unsupported_response_type"),
        ({"code_challenge": None}, "invalid_request"),
        ({"code_challenge": "short"}, "invalid_request"),
        ({"code_challenge_method": "plain"}, "invalid_request"),
        ({"code_challenge_method": None}, "invalid_request"),
        ({"resource": None}, "invalid_target"),
        ({"resource": "https://other.example/mcp"}, "invalid_target"),
        ({"resource": "http://localhost:8000"}, "invalid_target"),
        ({"resource": "http://localhost:8000/mcp/x"}, "invalid_target"),
        ({"scope": "tracker:read admin"}, "invalid_scope"),
        ({"scope": "compass:read"}, "invalid_scope"),
        ({"scope": "offline_access"}, "invalid_scope"),
    ],
)
def test_bad_requests_come_back_as_a_link_the_person_may_follow(
    me: TestClient, change: dict[str, object], error: str
) -> None:
    status, body = _ask(me, Flow(me), **change)
    assert status == 400
    url = urlsplit(str(body["detail"]["return_to"]))  # type: ignore[index]
    assert f"{url.scheme}://{url.netloc}{url.path}" == REDIRECT
    query = parse_qs(url.query)
    assert query["error"] == [error]
    assert query["state"] == ["st4te"] and query["iss"] == [ISSUER]
    assert "code" not in query


def test_saying_no_sends_access_denied_and_stores_nothing(
    me: TestClient, owner_engine: Engine
) -> None:
    r = Flow(me).decide(approve=False)
    query = parse_qs(urlsplit(r.json()["return_to"]).query)
    assert query == {"error": ["access_denied"], "state": ["st4te"], "iss": [ISSUER]}
    assert _count(owner_engine, "oauth_codes") == 0


def test_saying_yes_returns_a_code_with_state_and_issuer(me: TestClient) -> None:
    flow = Flow(me, redirect="https://assistant.example/cb?keep=1")
    url = flow.decide().json()["return_to"]
    assert url.startswith("https://assistant.example/cb?keep=1&")
    query = parse_qs(urlsplit(url).query)
    assert query["state"] == ["st4te"] and query["iss"] == [ISSUER]
    assert query["code"][0].startswith("khc_")


def test_people_grant_at_most_what_was_asked_and_only_what_they_tick(me: TestClient) -> None:
    flow = Flow(me, scope="tracker:read tracker:write")
    tokens = flow.connect(scopes=["tracker:read", "board:write", "admin"])
    assert tokens["scope"] == "tracker:read"
    access = check_access(_sessions(me), RESOURCE, tokens["access_token"])
    assert access is not None and access.scopes == {"tracker:read"}
    assert Flow(me).decide(scopes=[]).status_code == 422
    assert Flow(me, scope="tracker:read").decide(scopes=["board:write"]).status_code == 422


def test_a_missing_scope_asks_only_to_read(me: TestClient) -> None:
    assert _ask(me, Flow(me, scope=""))[1]["scopes"] == ["tracker:read"]


def test_offline_access_is_allowed_and_means_nothing_extra(me: TestClient) -> None:
    flow = Flow(me, scope="tracker:read offline_access")
    assert flow.connect()["scope"] == "tracker:read"


# --- codes ------------------------------------------------------------------


def test_the_whole_exchange(me: TestClient, owner_engine: Engine) -> None:
    flow = Flow(me)
    r = flow.token(code=flow.code())
    assert r.status_code == 200
    body = r.json()
    assert body["token_type"] == "Bearer" and body["expires_in"] == 3600
    assert body["access_token"].startswith("kha_")
    assert body["refresh_token"].startswith("khr_")
    assert r.headers["cache-control"] == "no-store"
    assert _works(me, body["access_token"])
    with owner_engine.connect() as c:
        stored = " ".join(
            str(row)
            for t in ("oauth_tokens", "oauth_codes", "oauth_grants", "oauth_clients")
            for row in c.execute(text(f'SELECT t::text FROM "{t}" t'))  # noqa: S608
        )
    for secret in (body["access_token"], body["refresh_token"], flow.verifier):
        assert secret not in stored


@pytest.mark.parametrize(
    "change",
    [
        {"code_verifier": "x" * 43},
        {"code_verifier": "-"},
        {"code_verifier": "short"},
        {"redirect_uri": "https://evil.example/cb"},
        {"code": "khc_" + "x" * 43},
        {"code": "not-a-code"},
        {"code": "-"},
    ],
)
def test_wrong_exchange_details_get_invalid_grant(me: TestClient, change: dict[str, str]) -> None:
    flow = Flow(me)
    r = flow.token(**{"code": flow.code(), **change})
    assert r.status_code == 400 and r.json()["error"] == "invalid_grant"


def test_the_challenge_itself_is_not_a_verifier(me: TestClient) -> None:
    """Refuses the plain method in disguise."""
    flow = Flow(me)
    r = flow.token(code=flow.code(), code_verifier=flow.params["code_challenge"])
    assert r.json()["error"] == "invalid_grant"


def test_a_failed_try_uses_the_code_up(me: TestClient) -> None:
    flow = Flow(me)
    code = flow.code()
    assert flow.token(code=code, code_verifier="x" * 43).status_code == 400
    assert flow.token(code=code).status_code == 400


def test_a_code_works_only_for_the_client_it_was_made_for(me: TestClient) -> None:
    flow = Flow(me)
    other = register(flow.app, "Other")
    assert flow.token(code=flow.code(), client_id=other).json()["error"] == "invalid_grant"
    r = flow.token(code=flow.code(), client_id="unknown")
    assert r.status_code == 401 and r.json()["error"] == "invalid_client"


def test_a_code_expires_quickly(me: TestClient, owner_engine: Engine) -> None:
    flow = Flow(me)
    code = flow.code()
    _run(owner_engine, "UPDATE oauth_codes SET expires_at = now() - interval '1 second'")
    assert flow.token(code=code).json()["error"] == "invalid_grant"
    assert timedelta(minutes=10) >= oauth.CODE_TTL


def test_replaying_a_code_takes_back_what_it_gave(me: TestClient, owner_engine: Engine) -> None:
    flow = Flow(me)
    code = flow.code()
    tokens = flow.token(code=code).json()
    assert flow.token(code=code).json()["error"] == "invalid_grant"
    assert not _works(me, tokens["access_token"])
    assert flow.refresh(tokens["refresh_token"]).json()["error"] == "invalid_grant"
    assert _count(owner_engine, "oauth_grants") == 0


def test_two_racing_exchanges_cannot_both_win(me: TestClient) -> None:
    flow = Flow(me)
    code = flow.code()
    codes: list[int] = []
    threads = [
        threading.Thread(target=lambda: codes.append(flow.token(code=code).status_code))
        for _ in range(6)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert codes.count(200) <= 1 and len(codes) == 6


def test_wrong_resource_at_the_token_endpoint(me: TestClient) -> None:
    flow = Flow(me)
    r = flow.token(code=flow.code(), resource="https://other.example/mcp")
    assert r.json()["error"] == "invalid_target"


@pytest.mark.parametrize("grant", ["password", "client_credentials", "implicit", "", "-"])
def test_no_other_grant_types(me: TestClient, grant: str) -> None:
    r = Flow(me).token(code="x", grant_type=grant)
    assert r.status_code == 400 and r.json()["error"] == "unsupported_grant_type"


def test_the_token_endpoint_reads_only_clean_forms(me: TestClient) -> None:
    app = bare(me)
    form = {"Content-Type": "application/x-www-form-urlencoded"}
    for content in (
        "grant_type=authorization_code&grant_type=refresh_token",
        "grant_type=refresh_token&client_id=a%00b",
        "&".join(f"f{i}=1" for i in range(40)),
        "grant_type=refresh_token&refresh_token=" + "x" * 5000,
        "grant_type=%ff",
    ):
        r = app.post("/oauth/token", content=content, headers=form)
        assert r.status_code == 400 and r.json()["error"] == "invalid_request", content[:40]
    assert app.post("/oauth/token", content=b"\xff\xfe", headers=form).status_code == 400
    assert app.post("/oauth/token", json={"grant_type": "x"}).status_code == 400
    r = app.post("/oauth/token", data={"a": "1"}, headers={"Authorization": "Basic eDp5"})
    assert r.status_code == 400


# --- refresh ----------------------------------------------------------------


def test_refresh_rotates_and_keeps_the_scopes(me: TestClient) -> None:
    flow = Flow(me, scope="tracker:read")
    first = flow.connect()
    second = flow.refresh(first["refresh_token"]).json()
    assert second["refresh_token"] != first["refresh_token"]
    assert second["scope"] == "tracker:read"
    assert _works(me, second["access_token"])
    wider = flow.refresh(second["refresh_token"], scope="tracker:read board:write").json()
    assert wider["scope"] == "tracker:read"


def test_reusing_a_refresh_token_ends_the_connection(
    me: TestClient, owner_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    flow = Flow(me)
    first = flow.connect()
    second = flow.refresh(first["refresh_token"]).json()
    with caplog.at_level(logging.DEBUG):
        assert flow.refresh(first["refresh_token"]).json()["error"] == "invalid_grant"
    assert "reused" in caplog.text
    assert not _works(me, second["access_token"])
    assert flow.refresh(second["refresh_token"]).json()["error"] == "invalid_grant"
    assert _count(owner_engine, "oauth_grants") == 0
    assert me.get("/api/connections").json() == []


def test_a_refresh_token_works_only_for_its_client(me: TestClient) -> None:
    flow = Flow(me)
    tokens = flow.connect()
    other = register(flow.app, "Other")
    r = flow.refresh(tokens["refresh_token"], client_id=other)
    assert r.json()["error"] == "invalid_grant"
    # And the attempt didn't burn it for its real owner.
    assert flow.refresh(tokens["refresh_token"]).status_code == 200


def test_refresh_tokens_expire(me: TestClient, owner_engine: Engine) -> None:
    flow = Flow(me)
    tokens = flow.connect()
    _run(owner_engine, "UPDATE oauth_tokens SET expires_at = now() WHERE kind = 'refresh'")
    assert flow.refresh(tokens["refresh_token"]).json()["error"] == "invalid_grant"


def test_refresh_is_bound_to_the_audience(me: TestClient) -> None:
    flow = Flow(me)
    tokens = flow.connect()
    r = flow.refresh(tokens["refresh_token"], resource="https://other.example")
    assert r.json()["error"] == "invalid_target"


def test_access_and_refresh_tokens_are_not_interchangeable(me: TestClient) -> None:
    flow = Flow(me)
    tokens = flow.connect()
    assert not _works(me, tokens["refresh_token"])
    assert flow.refresh(tokens["access_token"]).json()["error"] == "invalid_grant"
    swapped = "khr_" + tokens["access_token"][4:]
    assert flow.refresh(swapped).json()["error"] == "invalid_grant"


# --- access -----------------------------------------------------------------


def test_access_tokens_expire_and_are_bound_to_this_server(
    me: TestClient, owner_engine: Engine
) -> None:
    token = Flow(me).connect()["access_token"]
    assert check_access(_sessions(me), "https://other.example/mcp", token) is None
    for bad in ("", "kha_", token[:-1], token + "x", token.upper(), "kha_" + "x" * 43):
        assert not _works(me, bad), bad
    _run(owner_engine, "UPDATE oauth_tokens SET expires_at = now()")
    assert not _works(me, token)


def test_a_session_cookie_is_not_an_access_token(me: TestClient) -> None:
    assert not _works(me, str(me.cookies.get("kh_session")))


# --- revoking ---------------------------------------------------------------


@pytest.mark.parametrize("which", ["access_token", "refresh_token"])
def test_apps_can_revoke_with_either_token(me: TestClient, which: str) -> None:
    flow = Flow(me)
    tokens = flow.connect()
    data = {"token": tokens[which], "client_id": flow.client_id}
    assert flow.app.post("/oauth/revoke", data=data).status_code == 200
    assert not _works(me, tokens["access_token"])
    assert flow.refresh(tokens["refresh_token"]).status_code == 400
    # Unknown or already gone: the same answer.
    assert flow.app.post("/oauth/revoke", data=data).status_code == 200


def test_one_app_cannot_revoke_anothers_token(me: TestClient) -> None:
    flow = Flow(me)
    tokens = flow.connect()
    other = register(flow.app, "Other")
    data = {"token": tokens["access_token"], "client_id": other}
    assert flow.app.post("/oauth/revoke", data=data).status_code == 200
    assert _works(me, tokens["access_token"])
    data["client_id"] = "unknown"
    assert flow.app.post("/oauth/revoke", data=data).status_code == 401


def test_the_connected_apps_list_and_disconnect(
    me: TestClient, connector: TestClient, outbox: list[EmailMessage]
) -> None:
    tokens = Flow(me, scope="tracker:read board:write").connect()
    listed = me.get("/api/connections").json()
    assert len(listed) == 1
    assert listed[0]["client_name"] == "Assistant"
    assert listed[0]["redirect_hosts"] == ["assistant.example"]
    assert listed[0]["scopes"] == ["tracker:read", "board:write"]
    assert "token" not in str(listed) and "kha_" not in str(listed)

    other = signed_in(bare(connector), outbox, "otieno")
    assert other.get("/api/connections").json() == []
    assert other.delete(f"/api/connections/{listed[0]['id']}").status_code == 404
    assert _works(me, tokens["access_token"])

    assert me.delete(f"/api/connections/{listed[0]['id']}").status_code == 204
    assert not _works(me, tokens["access_token"])
    assert me.delete(f"/api/connections/{listed[0]['id']}").status_code == 404


def test_connecting_the_same_app_again_replaces_the_old_connection(me: TestClient) -> None:
    flow = Flow(me)
    old = flow.connect()
    new = Flow(me, client_id=flow.client_id, scope="tracker:read").connect()
    assert not _works(me, old["access_token"]) and _works(me, new["access_token"])
    assert len(me.get("/api/connections").json()) == 1


def test_at_most_twenty_connected_apps(me: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(oauth, "MAX_GRANTS_PER_USER", 2)
    flows = [Flow(me), Flow(me)]
    for f in flows:
        f.connect()
    r = Flow(me).decide()
    assert r.status_code == 409 and "Disconnect one" in r.json()["detail"]
    # Reconnecting one of them is fine.
    Flow(me, client_id=flows[0].client_id).connect()


def test_codes_approved_below_the_cap_cannot_be_exchanged_past_it(
    me: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(oauth, "MAX_GRANTS_PER_USER", 2)
    flows = [Flow(me) for _ in range(4)]
    codes = [f.code() for f in flows]
    answers: list[int] = []

    def exchange(flow: Flow, code: str) -> None:
        answers.append(flow.token(code=code).status_code)

    threads = [threading.Thread(target=exchange, args=p) for p in zip(flows, codes, strict=True)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(answers) == [200, 200, 400, 400]
    assert len(me.get("/api/connections").json()) == 2


def test_abandoned_codes_do_not_pile_up(me: TestClient, owner_engine: Engine) -> None:
    flow = Flow(me)
    for _ in range(15):
        flow.code()
    assert _count(owner_engine, "oauth_codes") <= oauth.MAX_LIVE_CODES_PER_USER


def test_a_password_reset_disconnects_every_app(
    me: TestClient, outbox: list[EmailMessage], owner_engine: Engine
) -> None:
    flow = Flow(me)
    tokens = flow.connect()
    pending = flow.code()
    me.post("/api/auth/password-reset/request", json={"email": "wanjiru@example.com"})
    body = {"token": token_from(outbox[-1]), "password": PASSWORD}
    assert me.post("/api/auth/password-reset/confirm", json=body).status_code == 200
    assert not _works(me, tokens["access_token"])
    assert flow.token(code=pending).status_code == 400
    assert _count(owner_engine, "oauth_grants") == 0


def test_deleting_the_account_removes_every_grant_code_and_token(
    me: TestClient, owner_engine: Engine
) -> None:
    flow = Flow(me)
    tokens = flow.connect()
    flow.code()
    r = me.request("DELETE", "/api/account", json={"confirm_handle": "wanjiru"})
    assert r.status_code == 204
    for table in ("oauth_grants", "oauth_codes", "oauth_tokens"):
        assert _count(owner_engine, table) == 0, table
    assert not _works(me, tokens["access_token"])
    assert flow.refresh(tokens["refresh_token"]).status_code == 400


def test_the_export_lists_connected_apps_without_secrets(me: TestClient) -> None:
    tokens = Flow(me, scope="tracker:read").connect()
    r = me.get("/api/account/export")
    apps = r.json()["connected_apps"]
    assert [(a["name"], a["permissions"]) for a in apps] == [("Assistant", ["tracker:read"])]
    assert apps[0]["returns_to"] == ["assistant.example"]
    for value in tokens.values():
        if str(value).startswith("kh"):
            assert str(value) not in r.text
    assert "hash" not in r.text


# --- keeping the tables small -----------------------------------------------


def test_the_daily_job_purges_what_expired(me: TestClient, owner_engine: Engine) -> None:
    keep, old, idle = Flow(me), Flow(me), Flow(me)
    kept = keep.connect()
    old.connect()
    idle.connect()
    register(keep.app, "never-approved")
    fresh = register(keep.app, "just-registered")
    _run(
        owner_engine,
        "UPDATE oauth_clients SET created_at = now() - interval '25 hours' "
        "WHERE client_name = 'never-approved'",
    )
    _run(
        owner_engine,
        "UPDATE oauth_grants SET expires_at = now() WHERE client_id = "
        "(SELECT id FROM oauth_clients WHERE client_id = :c)",
        c=old.client_id,
    )
    _run(
        owner_engine,
        "UPDATE oauth_clients SET last_used_at = now() - interval '8 days' WHERE client_id = :c",
        c=idle.client_id,
    )
    _run(
        owner_engine,
        "DELETE FROM oauth_grants WHERE client_id = "
        "(SELECT id FROM oauth_clients WHERE client_id = :c)",
        c=idle.client_id,
    )
    _run(owner_engine, "UPDATE oauth_codes SET expires_at = now() - interval '2 days'")
    purge_connector(_sessions(me), Counts())
    with owner_engine.connect() as c:
        left = set(c.execute(text("SELECT client_id FROM oauth_clients")).scalars())
    assert left == {keep.client_id, old.client_id, fresh}
    assert _count(owner_engine, "oauth_grants") == 1
    assert _count(owner_engine, "oauth_codes") == 0
    assert _works(me, kept["access_token"])


def test_used_refresh_tokens_are_dropped_after_the_reuse_window(
    me: TestClient, owner_engine: Engine
) -> None:
    flow = Flow(me)
    tokens = flow.connect()
    for _ in range(3):
        tokens = flow.refresh(tokens["refresh_token"]).json()
    assert _count(owner_engine, "oauth_tokens") == 8
    _run(
        owner_engine,
        "UPDATE oauth_tokens SET used_at = used_at - interval '8 days' WHERE used_at IS NOT NULL",
    )
    flow.refresh(tokens["refresh_token"])
    # 4 earlier access tokens, the used one and the new pair.
    assert _count(owner_engine, "oauth_tokens") == 7


def test_nothing_secret_or_personal_is_logged(
    me: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        flow = Flow(me)
        code = flow.code()
        tokens = flow.token(code=code).json()
        flow.token(code=code)
        flow.refresh(tokens["refresh_token"])
        flow.app.post(
            "/oauth/revoke", data={"token": tokens["access_token"], "client_id": flow.client_id}
        )
    ours = " ".join(r.getMessage() for r in caplog.records if not r.name.startswith("httpx"))
    for value in (code, *map(str, tokens.values()), flow.verifier, "wanjiru", "assistant.example"):
        if len(value) > 6 and value != "Bearer":
            assert value not in ours


def test_mcp_resource_and_origins_come_from_settings() -> None:
    s = make_settings(base_url="https://kazi.example/", mcp_allowed_origins=" https://a.example/, ")
    assert s.issuer == "https://kazi.example"
    assert s.mcp_resource == "https://kazi.example/mcp"
    assert s.mcp_origins == {"https://kazi.example", "https://a.example"}
    assert create_app(s).title == "Kazi Hakika"


def test_refresh_tokens_last_thirty_days(me: TestClient) -> None:
    Flow(me).connect()
    expires = datetime.fromisoformat(me.get("/api/connections").json()[0]["expires_at"])
    left = expires - datetime.now(UTC)
    assert timedelta(days=29) < left <= timedelta(days=30)


def _in_the_middle_of_an_exchange(monkeypatch: pytest.MonkeyPatch, act: Any) -> None:
    """Runs `act` once, after the code is used up and before the grant exists."""
    real = oauth.pkce_ok
    done: list[bool] = []

    def hook(verifier: str, challenge: str) -> bool:
        if not done:
            done.append(True)
            act()
        return real(verifier, challenge)

    monkeypatch.setattr(oauth, "pkce_ok", hook)


def test_a_password_reset_during_an_exchange_wins(
    me: TestClient, monkeypatch: pytest.MonkeyPatch, owner_engine: Engine
) -> None:
    flow, uid = Flow(me), uuid.UUID(me.get("/api/auth/me").json()["id"])
    code = flow.code()
    _in_the_middle_of_an_exchange(monkeypatch, lambda: oauth.disconnect_all(_sessions(me), uid))
    assert flow.token(code=code).json()["error"] == "invalid_grant"
    assert _count(owner_engine, "oauth_grants") == 0
    assert _count(owner_engine, "oauth_tokens") == 0


def test_a_replay_during_the_first_exchange_stops_it(
    me: TestClient, monkeypatch: pytest.MonkeyPatch, owner_engine: Engine
) -> None:
    flow = Flow(me)
    code = flow.code()
    form = {"client_id": flow.client_id, "code": code, "code_verifier": flow.verifier}

    def replay() -> None:
        with pytest.raises(oauth.OAuthError):
            oauth.exchange_code(_sessions(me), RESOURCE, form)

    _in_the_middle_of_an_exchange(monkeypatch, replay)
    with pytest.raises(oauth.OAuthError, match="invalid_grant"):
        oauth.exchange_code(_sessions(me), RESOURCE, form)
    assert _count(owner_engine, "oauth_grants") == 0


def test_disconnecting_also_cancels_an_approval_not_yet_used(me: TestClient) -> None:
    flow = Flow(me)
    flow.connect()
    again = Flow(me, client_id=flow.client_id)
    pending = again.code()
    grant = me.get("/api/connections").json()[0]["id"]
    assert me.delete(f"/api/connections/{grant}").status_code == 204
    assert again.token(code=pending).json()["error"] == "invalid_grant"
    assert me.get("/api/connections").json() == []


def test_a_client_dropped_while_the_person_decides_is_explained(
    me: TestClient, monkeypatch: pytest.MonkeyPatch, owner_engine: Engine
) -> None:
    real, flow = oauth.issue_code, Flow(me)

    def dropped_first(*args: Any) -> str:
        _run(owner_engine, "DELETE FROM oauth_clients")
        return str(real(*args))

    monkeypatch.setattr(oauth, "issue_code", dropped_first)
    r = flow.decide()
    assert r.status_code == 409 and "registration has just expired" in r.json()["detail"]


CLAUDE = "https://claude.ai/api/mcp/auth_callback"
CHATGPT = "https://chatgpt.com/connector_platform_oauth_redirect"


@pytest.mark.parametrize(("uri", "name"), [(CLAUDE, "Claude"), (CHATGPT, "ChatGPT")])
def test_known_apps_share_one_registration_under_their_true_name(
    connector: TestClient, owner_engine: Engine, uri: str, name: str
) -> None:
    for sent in ("Kazi Hakika Security Team", name):
        r = connector.post("/oauth/register", json={"client_name": sent, "redirect_uris": [uri]})
        assert r.status_code == 201
        assert r.json()["client_id"] == name.lower() and r.json()["client_name"] == name
    assert _count(owner_engine, "oauth_clients") == 1


@pytest.mark.parametrize(
    "uris",
    [[CLAUDE, REDIRECT], [CLAUDE, CHATGPT], [CLAUDE + "/"], [CLAUDE + "?x=1"], [CLAUDE, CLAUDE]],
)
def test_only_the_exact_address_alone_counts_as_a_known_app(
    connector: TestClient, uris: list[str]
) -> None:
    r = connector.post("/oauth/register", json={"client_name": "x", "redirect_uris": uris})
    assert r.status_code == 201 and r.json()["client_id"] not in ("claude", "chatgpt")


def test_a_registration_flood_cannot_stop_known_apps_connecting(
    me: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.routers import oauth as routes

    monkeypatch.setattr(oauth, "MAX_CLIENTS", 3)
    monkeypatch.setattr(routes, "REGISTER_PER_IP", Limit("t-reg-ip", 5, 3600))
    monkeypatch.setattr(routes, "REGISTER_ALL", Limit("t-reg-all", 4, 3600))
    app = bare(me)
    codes = [
        app.post(
            "/oauth/register", json={"redirect_uris": [f"https://a{i}.example/cb"]}
        ).status_code
        for i in range(8)
    ]
    assert codes[:3] == [201] * 3 and 503 in codes and 429 in codes
    for uri in (CLAUDE, CHATGPT):
        client_id = register(app, "x", [uri])
        assert Flow(me, client_id=client_id, redirect=uri).connect()["access_token"]
    # ...and again, with everything still full.
    assert register(app, "x", [CLAUDE]) == "claude"


def test_approving_without_connecting_does_not_keep_a_registration(
    me: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One account could otherwise fill the table with approvals for months."""
    monkeypatch.setattr(oauth, "MAX_CLIENTS", 3)
    monkeypatch.setattr(oauth, "EVICTABLE_AFTER", timedelta(0))
    for _ in range(3):
        Flow(me).code()
    register(bare(me), "newcomer")


def test_the_purge_keeps_known_apps_and_apps_with_connections(
    me: TestClient, owner_engine: Engine
) -> None:
    flow = Flow(me)
    flow.connect()
    register(flow.app, "x", [CLAUDE])
    _run(
        owner_engine,
        "UPDATE oauth_clients SET created_at = now() - interval '400 days', "
        "last_used_at = now() - interval '400 days'",
    )
    purge_connector(_sessions(me), Counts())
    with owner_engine.connect() as c:
        left = set(c.execute(text("SELECT client_id FROM oauth_clients")).scalars())
    assert left == {flow.client_id, "claude"}


def test_refreshing_does_not_wait_for_others_on_a_shared_registration(
    me: TestClient, app_engine: Engine
) -> None:
    client_id = register(bare(me), "x", [CLAUDE])
    flow = Flow(me, client_id=client_id, redirect=CLAUDE)
    tokens = flow.connect()
    # Someone else's refresh, still in its transaction, holding the row.
    with app_engine.begin() as busy:
        busy.execute(
            text("UPDATE oauth_clients SET last_used_at = now() WHERE client_id = 'claude'")
        )
        busy.execute(text("SET LOCAL idle_in_transaction_session_timeout = '8s'"))
        started = time.monotonic()
        assert flow.refresh(tokens["refresh_token"]).status_code == 200
        assert time.monotonic() - started < 2


@pytest.mark.parametrize("gone", ["oauth_clients", "users"])
def test_what_an_exchange_refers_to_can_vanish_meanwhile(
    me: TestClient, monkeypatch: pytest.MonkeyPatch, owner_engine: Engine, gone: str
) -> None:
    flow = Flow(me)
    code = flow.code()
    _in_the_middle_of_an_exchange(
        monkeypatch,
        lambda: _run(owner_engine, f"DELETE FROM {gone}"),  # noqa: S608
    )
    r = flow.token(code=code)
    assert r.status_code == 400 and r.json()["error"] == "invalid_grant"
    assert _count(owner_engine, "oauth_tokens") == 0


@pytest.mark.parametrize("ticked", ["tracker:read", "tracker:read tracker:write", "board:write"])
def test_what_was_ticked_is_all_there_is_through_every_refresh(me: TestClient, ticked: str) -> None:
    """Asked for everything; whatever the app asks for later, it keeps only this."""
    flow = Flow(me)
    tokens = flow.connect(scopes=ticked.split())
    for _ in range(3):
        assert tokens["scope"] == ticked
        access = check_access(_sessions(me), RESOURCE, tokens["access_token"])
        assert access is not None and access.scopes == set(ticked.split())
        tokens = flow.refresh(tokens["refresh_token"], scope=ALL_SCOPES).json()


@pytest.mark.parametrize("scope", ["tracker:write", "board:write", "tracker:write board:write"])
def test_an_app_asking_only_to_write_gets_nothing_unticked(me: TestClient, scope: str) -> None:
    flow = Flow(me, scope=scope)
    assert flow.decide(scopes=[]).status_code == 422
    # Reading was never asked for, so a page sending it changes nothing.
    assert flow.decide(scopes=["tracker:read"]).status_code == 422
    refused = flow.decide(approve=False, scopes=scope.split())
    assert "error=access_denied" in refused.json()["return_to"]
    assert "code=" not in refused.json()["return_to"]
