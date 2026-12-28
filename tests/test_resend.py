import logging
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from app.config import Settings
from app.services.email import (
    EmailMessage,
    EmailSendError,
    brevo_transport,
    email_transport,
    resend_transport,
)
from tests.conftest import make_settings

KEY = "re_test_secret_value_123"
MSG = EmailMessage(to="a@example.com", subject="Hi", text="text", html="<p>html</p>", kind="test")


def _settings() -> Settings:
    return make_settings(resend_api_key=KEY, email_from="Kazi <hello@kazi.example>")


def test_sends_the_expected_request(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def fake_post(url: str, **kwargs: Any) -> httpx.Response:
        seen.update(url=url, **kwargs)
        return httpx.Response(200, json={"id": "abc"})

    monkeypatch.setattr(httpx, "post", fake_post)
    resend_transport(_settings())(MSG)
    assert seen["url"] == "https://api.resend.com/emails"
    assert seen["headers"] == {"Authorization": f"Bearer {KEY}"}
    assert seen["timeout"] == 5.0
    assert seen["json"] == {
        "from": "Kazi <hello@kazi.example>",
        "to": ["a@example.com"],
        "subject": "Hi",
        "text": "text",
        "html": "<p>html</p>",
    }


@pytest.mark.parametrize("status", [401, 422, 429, 500])
def test_provider_errors_raise_without_the_key(
    monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    monkeypatch.setattr(httpx, "post", lambda url, **kw: httpx.Response(status, text=f"bad {KEY}"))
    with pytest.raises(EmailSendError) as caught:
        resend_transport(_settings())(MSG)
    assert str(status) in str(caught.value)
    assert KEY not in str(caught.value)


def test_network_errors_raise_without_details(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(url: str, **kwargs: Any) -> httpx.Response:
        raise httpx.ConnectTimeout(f"timed out talking to {url} with {KEY}")

    monkeypatch.setattr(httpx, "post", boom)
    with pytest.raises(EmailSendError) as caught:
        resend_transport(_settings())(MSG)
    assert str(caught.value) == "ConnectTimeout"
    assert caught.value.__cause__ is None and caught.value.__suppress_context__


def test_no_key_logs_instead_of_sending(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(httpx, "post", lambda *a, **k: pytest.fail("sent"))
    with caplog.at_level(logging.INFO):
        resend_transport(make_settings())(MSG)
    assert "DEV EMAIL (kind=test)" in caplog.text

    prod = make_settings(
        environment="production",
        secret_key="x" * 40,
        base_url="https://kazi.example",
        trusted_proxy_hops=1,
    )
    caplog.clear()
    with caplog.at_level(logging.INFO):
        resend_transport(prod)(MSG)
    assert "RESEND_API_KEY or BREVO_API_KEY is not set" in caplog.text
    assert "a@example.com" not in caplog.text


@pytest.mark.parametrize("blank", ["", "   "])
def test_blank_key_counts_as_no_key(blank: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(httpx, "post", lambda *a, **k: pytest.fail("sent"))
    settings = make_settings(resend_api_key=blank)
    assert settings.resend_api_key is None
    resend_transport(settings)(MSG)


# --- Brevo, and choosing the provider ---------------------------------------------

BREVO_KEY = "brevo-test-not-a-real-key-456"


def _brevo(**values: Any) -> Settings:
    return make_settings(
        brevo_api_key=BREVO_KEY, email_from="Kazi Hakika <hello@kazi.example>", **values
    )


def test_brevo_sends_the_expected_request(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def fake_post(url: str, **kwargs: Any) -> httpx.Response:
        seen.update(url=url, **kwargs)
        return httpx.Response(201, json={"messageId": "<abc@relay>"})

    monkeypatch.setattr(httpx, "post", fake_post)
    email_transport(_brevo())(MSG)
    assert seen["url"] == "https://api.brevo.com/v3/smtp/email"
    assert seen["headers"] == {"api-key": BREVO_KEY, "accept": "application/json"}
    assert seen["timeout"] == 5.0
    assert seen["json"] == {
        "sender": {"email": "hello@kazi.example", "name": "Kazi Hakika"},
        "to": [{"email": "a@example.com"}],
        "subject": "Hi",
        "htmlContent": "<p>html</p>",
        "textContent": "text",
    }


def test_brevo_sender_without_a_name(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def fake_post(url: str, **kwargs: Any) -> httpx.Response:
        seen.update(kwargs)
        return httpx.Response(201, json={})

    monkeypatch.setattr(httpx, "post", fake_post)
    brevo_transport(make_settings(brevo_api_key=BREVO_KEY, email_from="hello@kazi.example"))(MSG)
    assert seen["json"]["sender"] == {"email": "hello@kazi.example"}


@pytest.mark.parametrize("status", [400, 401, 402, 403, 429, 500])
def test_brevo_errors_raise_without_the_key(monkeypatch: pytest.MonkeyPatch, status: int) -> None:
    reply = f'{{"code":"unauthorized","message":"bad {BREVO_KEY}"}}'
    monkeypatch.setattr(httpx, "post", lambda url, **kw: httpx.Response(status, text=reply))
    with pytest.raises(EmailSendError) as caught:
        email_transport(_brevo())(MSG)
    said = str(caught.value)
    assert BREVO_KEY not in said and "unauthorized" not in said
    if status == 401:
        assert said.startswith("Brevo refused our key or this server's address (401)")
    else:
        assert said == f"Brevo returned {status}"


def test_brevo_network_errors_raise_without_details(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(url: str, **kwargs: Any) -> httpx.Response:
        raise httpx.ReadTimeout(f"{url} {BREVO_KEY}")

    monkeypatch.setattr(httpx, "post", boom)
    with pytest.raises(EmailSendError) as caught:
        email_transport(_brevo())(MSG)
    assert str(caught.value) == "ReadTimeout"


def test_the_provider_is_the_one_whose_key_is_set(monkeypatch: pytest.MonkeyPatch) -> None:
    urls: list[str] = []

    def fake_post(url: str, **kwargs: Any) -> httpx.Response:
        urls.append(url)
        return httpx.Response(200, json={})

    monkeypatch.setattr(httpx, "post", fake_post)
    email_transport(_settings())(MSG)
    email_transport(_brevo())(MSG)
    email_transport(make_settings(brevo_api_key="  ", resend_api_key=""))(MSG)  # neither: logged
    assert urls == ["https://api.resend.com/emails", "https://api.brevo.com/v3/smtp/email"]
    assert make_settings().email_provider is None
    assert _settings().email_provider == "resend" and _brevo().email_provider == "brevo"


def test_both_keys_stop_the_start() -> None:
    with pytest.raises(ValidationError, match="not both"):
        make_settings(resend_api_key=KEY, brevo_api_key=BREVO_KEY)


def test_the_daily_budget_follows_the_provider() -> None:
    assert make_settings().email_budget == 90
    assert _settings().email_budget == 90
    assert _brevo().email_budget == 270
    assert _brevo(email_daily_limit=300).email_budget == 300
    assert _brevo(email_daily_limit=" ").email_budget == 270  # a blank variable: the default
    assert make_settings(resend_api_key=KEY, email_daily_limit=100).email_budget == 100
    with pytest.raises(ValidationError, match="at most 100"):
        make_settings(resend_api_key=KEY, email_daily_limit=150)
    with pytest.raises(ValidationError, match="at most 100"):
        make_settings(email_daily_limit=101)  # no key yet: the smaller allowance
    with pytest.raises(ValidationError):
        _brevo(email_daily_limit=301)


@pytest.mark.parametrize(("limit", "reserve"), [(30, 30), (10, 30), (" ", 90)])
def test_a_reserve_that_takes_the_whole_budget_stops_the_start(limit: object, reserve: int) -> None:
    """Sign-up and reset emails would never go out."""
    with pytest.raises(ValidationError, match="EMAIL_DIGEST_RESERVE must be below"):
        make_settings(email_daily_limit=limit, email_digest_reserve=reserve)


def test_a_reserve_below_the_budget_or_no_email_at_all_is_fine() -> None:
    assert make_settings(email_daily_limit=31, email_digest_reserve=30).email_budget == 31
    assert make_settings(email_daily_limit=0).email_budget == 0  # sends nothing, on purpose
    assert make_settings(email_digest_reserve=89).email_budget == 90


def test_brevo_needs_an_address_to_send_from() -> None:
    with pytest.raises(ValidationError, match="EMAIL_FROM"):
        make_settings(brevo_api_key=BREVO_KEY, email_from="Kazi Hakika")
    # The default is Resend's test sender, which Brevo can never send from.
    with pytest.raises(ValidationError, match="verified in Brevo"):
        make_settings(brevo_api_key=BREVO_KEY)


def test_brevo_key_is_never_shown() -> None:
    s = _brevo()
    assert BREVO_KEY not in repr(s) and BREVO_KEY not in str(s.model_dump())


def test_meta_names_the_provider_for_the_privacy_notice() -> None:
    from fastapi.testclient import TestClient

    from app.main import create_app

    for settings, name in ((make_settings(), None), (_settings(), "resend"), (_brevo(), "brevo")):
        meta = TestClient(create_app(settings)).get("/api/meta").json()
        assert meta["features"]["email"] == name
