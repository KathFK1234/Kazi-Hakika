"""Drive the OAuth flow the way an AI app and a person's browser do."""

import base64
import hashlib
import secrets
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient

REDIRECT = "https://assistant.example/callback"
RESOURCE = "http://localhost:8000/mcp"
ISSUER = "http://localhost:8000"
ALL_SCOPES = "tracker:read tracker:write board:write"


def bare(client: TestClient) -> TestClient:
    """The AI app's own HTTP client: no cookies, no CSRF token. It runs on the
    started app's event loop, as a real server has only one."""
    other = TestClient(client.app, base_url="http://localhost:8000")
    other.portal = client.portal
    return other


def pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode()).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def register(app: TestClient, name: str = "Assistant", uris: list[str] | None = None) -> str:
    r = app.post("/oauth/register", json={"client_name": name, "redirect_uris": uris or [REDIRECT]})
    assert r.status_code == 201, r.text
    return str(r.json()["client_id"])


@dataclass
class Flow:
    """One app connecting one signed-in person."""

    me: TestClient
    client_id: str = ""
    scope: str = ALL_SCOPES
    redirect: str = REDIRECT
    verifier: str = ""
    params: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.app = bare(self.me)
        self.client_id = self.client_id or register(self.app, uris=[self.redirect])
        self.verifier, challenge = pkce()
        self.params = {
            "client_id": self.client_id,
            "redirect_uri": self.redirect,
            "response_type": "code",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "scope": self.scope,
            "resource": RESOURCE,
            "state": "st4te",
            **self.params,
        }

    def decide(self, approve: bool = True, scopes: list[str] | None = None) -> Any:
        ticked = self.scope.split() if scopes is None else scopes
        return self.me.post(
            "/api/oauth/decision", json={**self.params, "approve": approve, "scopes": ticked}
        )

    def code(self, scopes: list[str] | None = None) -> str:
        r = self.decide(scopes=scopes)
        assert r.status_code == 200, r.text
        query = parse_qs(urlsplit(r.json()["return_to"]).query)
        return str(query["code"][0])

    def token(self, **changes: str) -> Any:
        form = {
            "grant_type": "authorization_code",
            "client_id": self.client_id,
            "redirect_uri": self.redirect,
            "code_verifier": self.verifier,
            "resource": RESOURCE,
            **changes,
        }
        return self.app.post("/oauth/token", data={k: v for k, v in form.items() if v != "-"})

    def connect(self, scopes: list[str] | None = None) -> dict[str, Any]:
        r = self.token(code=self.code(scopes))
        assert r.status_code == 200, r.text
        return dict(r.json())

    def refresh(self, refresh_token: str, **changes: str) -> Any:
        form = {
            "grant_type": "refresh_token",
            "client_id": self.client_id,
            "refresh_token": refresh_token,
            "resource": RESOURCE,
            **changes,
        }
        return self.app.post("/oauth/token", data={k: v for k, v in form.items() if v != "-"})
