"""Guesses sent all at once get no more tries than guesses sent in turn."""

import threading

import pytest
from fastapi.testclient import TestClient

from app.routers import auth
from app.services.email import EmailMessage
from app.services.ratelimit import LOGIN_PER_IP, Limit
from tests.helpers import PASSWORD, signup

# pragma: allowlist nextline secret
WRONG = {"email": "a@example.com", "password": "not the password"}


def _at_once(client: TestClient, logins: list[dict[str, str]]) -> list[int]:
    codes: list[int] = []
    ready = threading.Barrier(len(logins))

    def go(body: dict[str, str]) -> None:
        ready.wait()
        codes.append(client.post("/api/auth/login", json=body).status_code)

    threads = [threading.Thread(target=go, args=(body,)) for body in logins]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return sorted(codes)


def test_forty_wrong_logins_at_once_are_five_tries(connector: TestClient) -> None:
    codes = _at_once(connector, [WRONG] * 40)
    assert codes == [401] * LOGIN_PER_IP.count + [429] * (40 - LOGIN_PER_IP.count)


def test_people_sharing_an_address_still_sign_in_together(
    connector: TestClient, outbox: list[EmailMessage]
) -> None:
    email = signup(connector, outbox, "wanjiru")
    right = {"email": email, "password": PASSWORD}
    assert _at_once(connector, [right] * 12) == [200] * 12


def test_the_accounts_own_limit_holds_across_addresses(
    connector: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Many addresses, one account: no more than its hourly limit."""
    made = iter(f"203.0.113.{i}" for i in range(40))
    lock = threading.Lock()

    def somewhere(_: object) -> str:
        with lock:
            return next(made)

    monkeypatch.setattr(auth, "client_ip", somewhere)
    monkeypatch.setattr(auth, "LOGIN_FAILS_PER_EMAIL", Limit("t-login-email", 10, 3600))
    assert _at_once(connector, [WRONG] * 40) == [401] * 10 + [429] * 30


def test_one_account_from_one_address_has_its_own_hourly_limit(
    connector: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(auth, "LOGIN_PER_IP", Limit("t-ip", 1000, 60))
    monkeypatch.setattr(auth, "LOGIN_FAILS_PER_EMAIL_IP", Limit("t-email-ip", 2, 60))
    other = {**WRONG, "email": "b@example.com"}
    codes = [connector.post("/api/auth/login", json=b).status_code for b in (WRONG,) * 3 + (other,)]
    assert codes == [401, 401, 429, 401]
